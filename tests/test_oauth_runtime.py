"""SLICE-354: OAuth token refresh at runtime."""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, timedelta, timezone

import pytest

from adk_agent.audit import ListAuditSink
from adk_agent.core import ConnectorSpec
from adk_agent.metrics import MetricsRegistry
from adk_agent.registry import FileCredentialStore, OAuthTokenStore
from adk_agent.secretstore import KeyBackendError, LocalKeyBackend, SecretNotFound
from adk_agent.tools.connectors import ConnectorDenied, ConnectorResponse, build_connector_tools
from adk_agent.tools.oauth_provider import OAuthTokenProvider

OAUTH = {
    "token_url": "https://auth.example.com/token",
    "client_id_ref": "secret://acme/client-id",
    "client_secret_ref": "secret://acme/client-secret",  # pragma: allowlist secret
    "grant": "client_credentials",
    "scopes": ["read"],
}


def _spec(**overrides):
    payload = {
        "connector_id": "crm",
        "tenant": "acme",
        "kind": "http",
        "base_url": "https://crm.example.com",
        "methods": ["GET"],
        "path_prefixes": ["/"],
        "oauth": OAUTH,
    }
    payload.update(overrides)
    return ConnectorSpec.model_validate(payload)


def _backend() -> LocalKeyBackend:
    return LocalKeyBackend({"k1": os.urandom(32)}, "k1")


class MappingSecrets:
    def __init__(self, values):
        self.values = values

    async def resolve(self, reference):
        if reference not in self.values:
            raise SecretNotFound(reference)
        return self.values[reference]


_CLIENT = MappingSecrets(
    {
        "secret://acme/client-id": "client-id-value",  # pragma: allowlist secret
        "secret://acme/client-secret": "client-secret-value",  # pragma: allowlist secret
    }
)


class TokenExchange:
    """Stand-in for the httpx POST to ``token_url``."""

    def __init__(self, payload=None, fail=False):
        self.payload = payload or {
            "access_token": "access-1",
            "token_type": "Bearer",
            "expires_in": 3600,
            "scope": "read",
        }
        self.fail = fail
        self.calls = 0

    async def post(self, url, data=None, timeout=None):
        self.calls += 1
        assert data["client_id"] == "client-id-value"
        assert data["client_secret"] == "client-secret-value"  # pragma: allowlist secret
        if self.fail:
            raise ConnectorDenied("secret_unavailable")
        return self.payload


def _provider(tmp_path, exchange, *, audit=None, metrics=None):
    credentials = FileCredentialStore(tmp_path / "credentials")
    store = OAuthTokenStore(credentials, _backend())
    provider = OAuthTokenProvider(_spec(), store, _CLIENT, audit=audit, metrics=metrics)
    provider._exchange = exchange.post  # type: ignore[method-assign]
    return provider


def test_oauth_refresh_caches_a_fresh_token(tmp_path):
    exchange = TokenExchange()
    provider = _provider(tmp_path, exchange)

    async def scenario():
        first = await provider.access_token()
        second = await provider.access_token()
        bundle = await provider.store.load("acme", "crm")
        return first, second, bundle

    first, second, bundle = asyncio.run(scenario())

    assert first == "access-1"
    assert second == "access-1"
    assert bundle is not None and bundle.expires_at is not None
    assert exchange.calls == 1  # cached


def test_oauth_refresh_forces_on_expiry(tmp_path):
    exchange = TokenExchange(
        {"access_token": "access-2", "token_type": "Bearer", "expires_in": 3600}
    )
    provider = _provider(tmp_path, exchange)

    async def scenario():
        await provider.access_token()
        bundle = await provider.store.load("acme", "crm")
        expired = bundle.model_copy(
            update={"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}
        )
        await provider.store.save("acme", "crm", expired, created_by="test")
        return await provider.access_token()

    assert asyncio.run(scenario()) == "access-2"
    assert exchange.calls == 2


def test_token_exchange_translates_http_failure(monkeypatch):
    class BoomClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            raise RuntimeError("boom")

    monkeypatch.setattr("adk_agent.tools.oauth_provider.httpx.AsyncClient", BoomClient)
    provider = OAuthTokenProvider(_spec(), object(), _CLIENT)

    with pytest.raises(ConnectorDenied) as exc:
        asyncio.run(provider._exchange("https://x", {"grant_type": "client_credentials"}))

    assert exc.value.error_code == "secret_unavailable"


def test_oauth_refresh_failure_maps_to_secret_unavailable(tmp_path):
    provider = _provider(tmp_path, TokenExchange())

    async def scenario():
        await provider.access_token()
        old = await provider.store.load("acme", "crm")
        provider._exchange = TokenExchange(fail=True).post  # type: ignore[method-assign]
        with pytest.raises(ConnectorDenied) as exc:
            await provider.access_token(force=True)
        return old, await provider.store.load("acme", "crm"), exc.value.error_code

    old, after, code = asyncio.run(scenario())
    assert code == "secret_unavailable"
    assert after == old  # old bundle kept for the next retry


def test_oauth_refresh_audits_and_metrics(tmp_path):
    sink = ListAuditSink()
    metrics = MetricsRegistry()
    provider = _provider(tmp_path, TokenExchange(), audit=sink, metrics=metrics)

    async def scenario():
        await provider.access_token()
        await provider.access_token(force=True)

    asyncio.run(scenario())

    events = sink.recent(2)
    assert [event.action for event in events] == [
        "connector.token_refreshed",
        "connector.token_refreshed",
    ]
    assert all(event.status == "ok" for event in events)
    assert all("access-1" not in event.model_dump_json() for event in events)
    assert 'adk_connector_token_refresh_total{outcome="ok"}' in metrics.render()


def _build_with_fake_provider(monkeypatch, spec, adapter, provider):
    monkeypatch.setattr(
        "adk_agent.tools.oauth_provider.OAuthTokenProvider", lambda *a, **k: provider
    )
    [tool] = build_connector_tools([spec], secrets=_CLIENT, oauth_store=object(), adapter=adapter)
    return tool


def test_oauth_handler_retries_a_get_401_once(monkeypatch):
    class ScriptedAdapter:
        def __init__(self):
            self.requests = []

        async def request(self, **kwargs):
            self.requests.append((kwargs["method"], kwargs["url"], dict(kwargs["headers"])))
            if len(self.requests) == 1:
                return ConnectorResponse(401, "application/json", b"{}")
            return ConnectorResponse(200, "application/json", b'{"ok": true}')

    class Provider:
        def __init__(self):
            self.forced = []

        async def access_token(self, *, force=False):
            self.forced.append(force)
            return "tok-2" if force else "tok-1"

    adapter = ScriptedAdapter()
    provider = Provider()
    tool = _build_with_fake_provider(monkeypatch, _spec(), adapter, provider)

    result = asyncio.run(tool.handler(path="/v1/records"))

    assert result["body"] == {"ok": True}
    assert len(adapter.requests) == 2
    assert provider.forced == [False, True]
    assert adapter.requests[0][2]["Authorization"] == "Bearer tok-1"
    assert adapter.requests[1][2]["Authorization"] == "Bearer tok-2"


def test_oauth_write_401_is_not_retried(monkeypatch):
    class ScriptedAdapter:
        def __init__(self):
            self.requests = []

        async def request(self, **kwargs):
            self.requests.append(kwargs)
            return ConnectorResponse(401, "application/json", b"{}")

    class Provider:
        async def access_token(self, *, force=False):
            return "tok"

    adapter = ScriptedAdapter()
    provider = Provider()
    spec = _spec(methods=["POST"])
    tool = _build_with_fake_provider(monkeypatch, spec, adapter, provider)

    result = asyncio.run(tool.handler(path="/v1/records", method="POST", json_body={}))

    assert result["status"] == 401
    assert len(adapter.requests) == 1  # write: no automatic retry


def test_oauth_exchange_rechecks_the_loopback_switch(monkeypatch):
    loopback = dict(OAUTH, token_url="http://127.0.0.1:9999/token")
    spec = _spec(oauth=loopback)
    provider = OAuthTokenProvider(spec, object(), _CLIENT)
    monkeypatch.delenv("ADK_ALLOW_LOOPBACK_TOKEN_URL", raising=False)

    class ShouldNotCall:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            raise AssertionError("httpx must not be called for a gated loopback url")

    monkeypatch.setattr("adk_agent.tools.oauth_provider.httpx.AsyncClient", ShouldNotCall)
    with pytest.raises(ConnectorDenied) as exc:
        asyncio.run(provider._exchange(loopback["token_url"], {"grant_type": "client_credentials"}))
    assert exc.value.error_code == "secret_unavailable"

    class FailClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            raise RuntimeError("boom")

    monkeypatch.setenv("ADK_ALLOW_LOOPBACK_TOKEN_URL", "1")
    monkeypatch.setattr("adk_agent.tools.oauth_provider.httpx.AsyncClient", FailClient)
    with pytest.raises(ConnectorDenied):
        asyncio.run(provider._exchange(loopback["token_url"], {"grant_type": "client_credentials"}))


def test_oauth_writeback_failure_maps_to_secret_unavailable():
    class FailingStore:
        async def load(self, tenant, connector_id):
            return None

        async def save(self, *args, **kwargs):
            raise KeyBackendError("unavailable")

    provider = OAuthTokenProvider(_spec(), FailingStore(), _CLIENT)
    provider._exchange = TokenExchange().post  # type: ignore[method-assign]

    with pytest.raises(ConnectorDenied) as exc:
        asyncio.run(provider.access_token())

    assert exc.value.error_code == "secret_unavailable"


def test_oauth_connectors_fail_closed_without_a_store():
    [tool] = build_connector_tools([_spec()], secrets=_CLIENT, adapter=object())

    with pytest.raises(ConnectorDenied) as exc:
        asyncio.run(tool.handler(path="/v1/records"))

    assert exc.value.error_code == "oauth_not_wired"
