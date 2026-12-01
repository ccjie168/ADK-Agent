"""SLICE-353: connector OAuth declarations and token bundles."""

from __future__ import annotations

import asyncio
import base64
import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from adk_agent import cli
from adk_agent.core import ConnectorSpec, OAuthTokenBundle
from adk_agent.registry import FileConnectorStore, FileCredentialStore, OAuthTokenStore
from adk_agent.registry.oauth_tokens import OAuthTokenError
from adk_agent.secretstore import LocalKeyBackend

OAUTH = {
    "token_url": "https://auth.example.com/token",
    "client_id_ref": "secret://acme/client-id",
    "client_secret_ref": "secret://acme/client-secret",  # pragma: allowlist secret
    "grant": "client_credentials",
}


def _spec(**overrides):
    payload = {
        "connector_id": "crm",
        "tenant": "acme",
        "kind": "http",
        "base_url": "https://crm.example.com",
        "methods": ["GET"],
        "path_prefixes": ["/"],
    }
    payload.update(overrides)
    return payload


def _backend() -> LocalKeyBackend:
    return LocalKeyBackend({"k1": os.urandom(32)}, "k1")


def _bundle(**overrides) -> OAuthTokenBundle:
    payload = {
        "access_token": "access-1",
        "refresh_token": "refresh-1",
        "scope": ["read"],
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=1),
    }
    payload.update(overrides)
    return OAuthTokenBundle(**payload)


def test_oauth_block_requires_tenant_and_excludes_auth_ref():
    spec = ConnectorSpec.model_validate(_spec(oauth=OAUTH))

    assert spec.oauth is not None
    assert spec.oauth.grant == "client_credentials"
    with pytest.raises(ValidationError):
        ConnectorSpec.model_validate(_spec(tenant=None, oauth=OAUTH))
    with pytest.raises(ValidationError):
        ConnectorSpec.model_validate(_spec(oauth=OAUTH, auth_ref="secret://acme/token"))


def test_oauth_token_url_and_scopes_are_validated():
    loopback = {**OAUTH, "token_url": "http://127.0.0.1:9999/token"}
    assert ConnectorSpec.model_validate(_spec(oauth=loopback)).oauth is not None

    with pytest.raises(ValidationError):
        ConnectorSpec.model_validate(
            _spec(oauth={**OAUTH, "token_url": "http://evil.example/token"})
        )
    with pytest.raises(ValidationError):
        ConnectorSpec.model_validate(_spec(oauth={**OAUTH, "scopes": ["s"] * 21}))
    with pytest.raises(ValidationError):
        ConnectorSpec.model_validate(_spec(oauth={**OAUTH, "scopes": ["s" * 201]}))


def test_mcp_connectors_cannot_declare_oauth():
    with pytest.raises(ValidationError):
        ConnectorSpec.model_validate(
            _spec(
                kind="mcp",
                base_url="https://mcp.example.com",
                mcp_transport="http",
                methods=[],
                oauth=OAUTH,
            )
        )


def test_oauth_token_bundle_round_trips_through_the_credential_store(tmp_path):
    async def scenario():
        credentials = FileCredentialStore(tmp_path / "credentials")
        store = OAuthTokenStore(credentials, _backend())
        bundle = _bundle()

        await store.save("acme", "crm", bundle, created_by="test")
        binding = await credentials.get("acme", "oauth.crm")

        assert await store.load("acme", "crm") == bundle
        assert await store.load("other", "crm") is None
        assert binding is not None
        assert binding.secret_ref == "secret://acme/oauth.crm"  # pragma: allowlist secret
        assert "access-1" not in binding.model_dump_json()  # pragma: allowlist secret

    asyncio.run(scenario())


def test_oauth_token_store_replaces_a_bundle(tmp_path):
    async def scenario():
        credentials = FileCredentialStore(tmp_path / "credentials")
        store = OAuthTokenStore(credentials, _backend())

        await store.save("acme", "crm", _bundle(), created_by="test")
        await store.save("acme", "crm", _bundle(access_token="access-2"), created_by="test")

        loaded = await store.load("acme", "crm")
        assert loaded is not None
        assert loaded.access_token == "access-2"

    asyncio.run(scenario())


def test_oauth_token_store_rejects_a_foreign_aad(tmp_path):
    async def scenario():
        credentials = FileCredentialStore(tmp_path / "credentials")
        backend = _backend()
        store = OAuthTokenStore(credentials, backend)
        await store.save("acme", "crm", _bundle(), created_by="test")

        original = await credentials.get("acme", "oauth.crm")
        assert original is not None and original.wrapped_secret is not None
        from adk_agent.core.credentials import CredentialBinding

        await credentials.add(
            CredentialBinding(
                credential_id="oauth.other",
                tenant="acme",
                secret_ref="secret://acme/oauth.other",  # pragma: allowlist secret
                created_by="test",
                created_at=datetime.now(timezone.utc),
                wrapped_secret=original.wrapped_secret,
                secret_key_id=original.secret_key_id,
            )
        )
        with pytest.raises(OAuthTokenError):
            await store.load("acme", "other")

    asyncio.run(scenario())


def test_oauth_token_bundle_treats_missing_expiry_as_expired():
    bundle = _bundle(expires_at=None)

    assert bundle.expired(datetime.now(timezone.utc)) is True
    assert _bundle().expired(datetime.now(timezone.utc)) is False


def _seed_args(tmp_path) -> list[str]:
    return [
        "connectors",
        "oauth",
        "seed",
        "--connectors-dir",
        str(tmp_path / "connectors"),
        "--credentials-dir",
        str(tmp_path / "credentials"),
        "--connector",
        "crm",
        "--bundle-file",
        str(tmp_path / "bundle.json"),
    ]


def _write_connector(tmp_path) -> None:
    store = FileConnectorStore(tmp_path / "connectors")
    asyncio.run(store.add(ConnectorSpec.model_validate(_spec(oauth=OAUTH))))


def _set_keyring(monkeypatch) -> None:
    keyring = json.dumps(
        {"active": "k1", "keys": {"k1": base64.b64encode(os.urandom(32)).decode()}}
    )
    monkeypatch.setenv("ADK_SECRET_KEKS", keyring)
    monkeypatch.delenv("ADK_SECRET_KEKS_FILE", raising=False)
    monkeypatch.delenv("ADK_SECRET_BACKEND", raising=False)
    monkeypatch.delenv("CREDENTIAL_DATABASE_URL", raising=False)


def test_oauth_seed_cli_stores_a_bundle(tmp_path, monkeypatch, capsys):
    _set_keyring(monkeypatch)
    _write_connector(tmp_path)
    bundle = _bundle()
    (tmp_path / "bundle.json").write_text(bundle.model_dump_json(), encoding="utf-8")

    cli.main(_seed_args(tmp_path))

    output = json.loads(capsys.readouterr().out)
    assert output["connector"] == "crm"
    assert output["tenant"] == "acme"

    async def load():
        from adk_agent.secretstore import load_key_backend

        store = OAuthTokenStore(FileCredentialStore(tmp_path / "credentials"), load_key_backend())
        return await store.load("acme", "crm")

    assert asyncio.run(load()) == bundle


def test_oauth_seed_cli_rejects_an_invalid_bundle(tmp_path, monkeypatch, capsys):
    _set_keyring(monkeypatch)
    _write_connector(tmp_path)
    (tmp_path / "bundle.json").write_text("{}", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        cli.main(_seed_args(tmp_path))

    assert exc.value.code == 1
    assert "bundle" in capsys.readouterr().err
