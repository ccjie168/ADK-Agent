"""SLICE-326: one-call connector provisioning for the scenario wizard."""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent.audit import ListAuditSink
from adk_agent.console import build_console_app
from adk_agent.registry import (
    FileAgentLifecycleStore,
    FileAgentRegistry,
    FileArtifactStore,
    FileConnectorStore,
    FileCredentialStore,
    FileScenarioStore,
)
from adk_agent.registry.terminology import FileConceptSchemeStore

AUTH = {"Authorization": "Bearer secret"}
_TEMPLATES = Path(__file__).resolve().parents[1] / "templates" / "scenarios"
_HAS_CRYPTO = importlib.util.find_spec("cryptography") is not None
needs_crypto = pytest.mark.skipif(not _HAS_CRYPTO, reason="cryptography is not installed")


def _kek(monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    raw = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    ring = json.dumps({"active": "k1", "keys": {"k1": base64.b64encode(raw).decode("ascii")}})
    monkeypatch.setenv("ADK_SECRET_KEKS", ring)
    monkeypatch.delenv("ADK_SECRET_KEKS_FILE", raising=False)
    monkeypatch.delenv("ADK_SECRET_BACKEND", raising=False)


def _app(tmp_path, *, roles=("admin",), sink=None, audit=None):
    return build_console_app(
        {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")},
        auth_token="secret",
        roles=list(roles),
        registry=FileAgentRegistry(tmp_path / "registry"),
        artifact_store=FileArtifactStore(tmp_path / "artifacts"),
        connectors=FileConnectorStore(tmp_path / "connectors"),
        terminology=FileConceptSchemeStore(tmp_path / "terminology"),
        lifecycle=FileAgentLifecycleStore(tmp_path / "lifecycle"),
        credentials=FileCredentialStore(tmp_path / "credentials"),
        audit_sink=sink if sink is not None else audit,
        scenarios=FileScenarioStore(tmp_path / "scenarios"),
        scenario_templates=str(_TEMPLATES),
    )


def _seed_placeholder(tmp_path):
    import asyncio

    from adk_agent.core import ConnectorSpec

    store = FileConnectorStore(tmp_path / "connectors")
    asyncio.run(
        store.add(
            ConnectorSpec(
                connector_id="ticket-system",
                kind="openapi",
                base_url="https://tickets.example.invalid",
                auth_ref="secret://local/ticket-system-token",
                methods=["GET"],
                enabled=False,
            )
        )
    )
    return store


@needs_crypto
def test_provision_writes_binding_and_enables(tmp_path, monkeypatch):
    _kek(monkeypatch)
    _seed_placeholder(tmp_path)
    sink = ListAuditSink()
    with TestClient(_app(tmp_path, sink=sink)) as client:
        response = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": "tok-abc-123"},  # pragma: allowlist secret
            headers=AUTH,
        )

    assert response.status_code == 200
    assert response.json() == {"connector_id": "ticket-system", "state": "ready"}
    binding = asyncio.run(
        FileCredentialStore(tmp_path / "credentials").get("local", "ticket-system-token")
    )
    assert binding is not None
    assert binding.secret_ref == "secret://local/ticket-system-token"  # pragma: allowlist secret
    assert binding.wrapped_secret is not None  # pragma: allowlist secret
    spec = asyncio.run(FileConnectorStore(tmp_path / "connectors").get("ticket-system"))
    assert spec is not None and spec.enabled is True
    [event] = [item for item in sink.recent() if item.action == "connector.provision"]
    assert event.target == "local/ticket-system"
    assert event.secret_ref == "secret://local/ticket-system-token"  # pragma: allowlist secret
    assert "tok-abc-123" not in json.dumps(event.model_dump(mode="json"))


@needs_crypto
def test_provision_is_idempotent_and_rotates_secret(tmp_path, monkeypatch):
    _kek(monkeypatch)
    _seed_placeholder(tmp_path)
    with TestClient(_app(tmp_path)) as client:
        first = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": "one"},  # pragma: allowlist secret
            headers=AUTH,
        )
        second = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": "two"},  # pragma: allowlist secret
            headers=AUTH,
        )

    assert first.status_code == 200
    assert second.status_code == 200
    binding = asyncio.run(
        FileCredentialStore(tmp_path / "credentials").get("local", "ticket-system-token")
    )
    assert binding is not None and binding.enabled is True
    assert binding.wrapped_secret is not None


@needs_crypto
def test_provision_unknown_connector(tmp_path, monkeypatch):
    _kek(monkeypatch)
    with TestClient(_app(tmp_path)) as client:
        response = client.post(
            "/api/scenarios/support-ticket/connectors/no-such/provision",
            json={"secret": "x"},
            headers=AUTH,
        )

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_connector"}


@needs_crypto
def test_provision_requires_a_secret_reference(tmp_path, monkeypatch):
    _kek(monkeypatch)
    raw = json.loads((_TEMPLATES / "support-ticket.json").read_text(encoding="utf-8"))
    raw["connectors"][0].pop("auth_ref")
    templates = tmp_path / "templates"
    templates.mkdir()
    (templates / "support-ticket.json").write_text(json.dumps(raw), encoding="utf-8")
    app = build_console_app(
        {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")},
        auth_token="secret",
        roles=["admin"],
        connectors=FileConnectorStore(tmp_path / "connectors"),
        credentials=FileCredentialStore(tmp_path / "credentials"),
        scenarios=FileScenarioStore(tmp_path / "scenarios"),
        scenario_templates=str(templates),
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": "x"},
            headers=AUTH,
        )

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_connector"}


@needs_crypto
def test_provision_rejects_empty_secret(tmp_path, monkeypatch):
    _kek(monkeypatch)
    with TestClient(_app(tmp_path)) as client:
        empty = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": ""},
            headers=AUTH,
        )
        newline = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": "a\nb"},  # pragma: allowlist secret
            headers=AUTH,
        )

    assert empty.status_code == 400
    assert empty.json() == {"error": "invalid_request"}
    assert newline.status_code == 400


@needs_crypto
def test_provision_requires_compose(tmp_path, monkeypatch):
    _kek(monkeypatch)
    with TestClient(_app(tmp_path, roles=("viewer",))) as client:
        response = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": "x"},
            headers=AUTH,
        )

    assert response.status_code == 403


@needs_crypto
def test_provision_without_key_backend(tmp_path, monkeypatch):
    for name in ("ADK_SECRET_KEKS", "ADK_SECRET_KEKS_FILE", "ADK_SECRET_BACKEND"):
        monkeypatch.delenv(name, raising=False)
    with TestClient(_app(tmp_path)) as client:
        response = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": "x"},
            headers=AUTH,
        )

    assert response.status_code == 503
    assert response.json() == {"error": "secret_backend_unavailable"}


@needs_crypto
def test_provision_does_not_enable_when_binding_fails(tmp_path, monkeypatch):
    _kek(monkeypatch)
    connectors = _seed_placeholder(tmp_path)

    class _FailingCredentials:
        async def get(self, tenant, credential_id):
            return None

        async def add(self, binding):
            from adk_agent.core import CredentialStoreError

            raise CredentialStoreError("credential store is down")

    app = build_console_app(
        {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")},
        auth_token="secret",
        roles=["admin"],
        connectors=connectors,
        credentials=_FailingCredentials(),
        scenarios=FileScenarioStore(tmp_path / "scenarios"),
        scenario_templates=str(_TEMPLATES),
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": "x"},
            headers=AUTH,
        )

    assert response.status_code == 503
    assert response.json() == {"error": "credential_store_unavailable"}
    spec = asyncio.run(connectors.get("ticket-system"))
    assert spec is not None and spec.enabled is False


@needs_crypto
def test_provision_accepts_the_boundary_length(tmp_path, monkeypatch):
    _kek(monkeypatch)
    _seed_placeholder(tmp_path)
    with TestClient(_app(tmp_path)) as client:
        at_limit = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": "x" * 4096},
            headers=AUTH,
        )
        over_limit = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": "x" * 4097},
            headers=AUTH,
        )
        missing = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={},
            headers=AUTH,
        )

    assert at_limit.status_code == 200
    assert over_limit.status_code == 400
    assert over_limit.json() == {"error": "invalid_request"}
    assert missing.status_code == 400


@needs_crypto
def test_provision_does_not_reenable_a_disabled_binding(tmp_path, monkeypatch):
    _kek(monkeypatch)
    _seed_placeholder(tmp_path)
    store = FileCredentialStore(tmp_path / "credentials")

    async def seed():
        from datetime import datetime, timezone

        from adk_agent.core import CredentialBinding

        await store.add(
            CredentialBinding(
                credential_id="ticket-system-token",
                tenant="local",
                secret_ref="secret://local/ticket-system-token",  # pragma: allowlist secret
                created_by="ops",
                created_at=datetime.now(timezone.utc),
                enabled=False,
            )
        )

    asyncio.run(seed())
    with TestClient(_app(tmp_path)) as client:
        response = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": "x"},
            headers=AUTH,
        )

    assert response.status_code == 409
    assert response.json() == {"error": "credential_disabled"}
    spec = asyncio.run(FileConnectorStore(tmp_path / "connectors").get("ticket-system"))
    assert spec is not None and spec.enabled is False
    binding = asyncio.run(store.get("local", "ticket-system-token"))
    assert binding is not None and binding.enabled is False


@needs_crypto
def test_provision_rejects_an_unsafe_reference(tmp_path, monkeypatch):
    _kek(monkeypatch)
    raw = json.loads((_TEMPLATES / "support-ticket.json").read_text(encoding="utf-8"))
    raw["connectors"][0]["auth_ref"] = "secret://../evil"
    templates = tmp_path / "templates"
    templates.mkdir()
    (templates / "support-ticket.json").write_text(json.dumps(raw), encoding="utf-8")
    app = build_console_app(
        {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")},
        auth_token="secret",
        roles=["admin"],
        connectors=FileConnectorStore(tmp_path / "connectors"),
        credentials=FileCredentialStore(tmp_path / "credentials"),
        scenarios=FileScenarioStore(tmp_path / "scenarios"),
        scenario_templates=str(templates),
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/scenarios/support-ticket/connectors/ticket-system/provision",
            json={"secret": "x"},
            headers=AUTH,
        )

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_connector"}
