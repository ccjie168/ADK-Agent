"""SLICE-324: the console scenario business view (ADR-0048 slice 2)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent.audit import ListAuditSink
from adk_agent.console import build_console_app
from adk_agent.core import ConnectorSpec
from adk_agent.registry import (
    FileAgentLifecycleStore,
    FileAgentRegistry,
    FileArtifactStore,
    FileConnectorStore,
    FileScenarioStore,
)
from adk_agent.registry.terminology import FileConceptSchemeStore

AUTH = {"Authorization": "Bearer secret"}
_TEMPLATES = Path(__file__).resolve().parents[1] / "templates" / "scenarios"
_HAS_CRYPTO = importlib.util.find_spec("cryptography") is not None
needs_crypto = pytest.mark.skipif(not _HAS_CRYPTO, reason="cryptography is not installed")


def _key():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.generate()


def _placeholder(enabled: bool) -> ConnectorSpec:
    return ConnectorSpec(
        connector_id="ticket-system",
        kind="openapi",
        base_url="https://tickets.example.invalid",
        auth_ref="secret://local/ticket-system-token",
        methods=["GET"],
        path_prefixes=["/tickets"],
        enabled=enabled,
    )


def _app(tmp_path, *, roles=("admin",), scenarios=True, connectors=None, sink=None, key=None):
    return build_console_app(
        {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")},
        auth_token="secret",
        roles=list(roles),
        registry=FileAgentRegistry(tmp_path / "registry"),
        artifact_store=FileArtifactStore(tmp_path / "artifacts"),
        connectors=connectors
        if connectors is not None
        else FileConnectorStore(tmp_path / "connectors"),
        terminology=FileConceptSchemeStore(tmp_path / "terminology"),
        lifecycle=FileAgentLifecycleStore(tmp_path / "lifecycle"),
        audit_sink=sink,
        scenarios=FileScenarioStore(tmp_path / "scenarios") if scenarios else None,
        scenario_templates=str(_TEMPLATES) if scenarios else None,
        compose_key=key,
        compose_key_id="publisher-1" if key is not None else None,
        compose_builder_key=key,
        compose_builder_key_id="builder-1" if key is not None else None,
    )


def test_console_lists_scenarios_with_readiness(tmp_path):
    connectors = FileConnectorStore(tmp_path / "connectors")
    import asyncio

    asyncio.run(connectors.add(_placeholder(enabled=False)))
    with TestClient(_app(tmp_path, connectors=connectors)) as client:
        response = client.get("/api/scenarios", headers=AUTH)

    assert response.status_code == 200
    scenarios = {item["id"]: item for item in response.json()["scenarios"]}
    assert set(scenarios) == {
        "contract-review",
        "employee-onboarding",
        "expense-approval",
        "procurement-quote",
        "support-ticket",
    }
    support = scenarios["support-ticket"]
    assert support["title"]
    assert support["audience"]
    assert support["instantiated_at"] is None
    assert support["approvals"] == ["reply"]
    assert support["connectors"] == [
        {"connector_id": "ticket-system", "kind": "openapi", "state": "pending"}
    ]
    assert scenarios["contract-review"]["connectors"][0]["state"] == "missing"


def test_console_lists_ready_connectors(tmp_path):
    connectors = FileConnectorStore(tmp_path / "connectors")
    import asyncio

    asyncio.run(connectors.add(_placeholder(enabled=True)))
    with TestClient(_app(tmp_path, connectors=connectors)) as client:
        response = client.get("/api/scenarios", headers=AUTH)

    scenarios = {item["id"]: item for item in response.json()["scenarios"]}
    assert scenarios["support-ticket"]["connectors"][0]["state"] == "ready"


def test_console_scenarios_reject_unsafe_tenant(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        response = client.get("/api/scenarios?tenant=..%2Fetc", headers=AUTH)

    assert response.status_code == 400
    assert response.json() == {"error": "unsafe_tenant"}


def test_console_scenarios_reject_long_tenant(tmp_path):
    long_tenant = "a" * 130
    with TestClient(_app(tmp_path)) as client:
        response = client.get(f"/api/scenarios?tenant={long_tenant}", headers=AUTH)

    assert response.status_code == 400
    assert response.json() == {"error": "unsafe_tenant"}


@needs_crypto
def test_console_instantiate_rejects_unsafe_tenant(tmp_path):
    with TestClient(_app(tmp_path, key=_key())) as client:
        response = client.post(
            "/api/scenarios/support-ticket/instantiate",
            json={"tenant": "../etc"},
            headers=AUTH,
        )

    assert response.status_code == 400
    assert response.json() == {"error": "unsafe_tenant"}


def test_console_scenarios_admin_tenant_scope(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        response = client.get("/api/scenarios?tenant=other", headers=AUTH)

    assert response.status_code == 200
    assert {item["id"] for item in response.json()["scenarios"]} == {
        "contract-review",
        "employee-onboarding",
        "expense-approval",
        "procurement-quote",
        "support-ticket",
    }
    assert all(item["instantiated_at"] is None for item in response.json()["scenarios"])


@needs_crypto
def test_console_instantiate_rejects_invalid_json(tmp_path):
    with TestClient(_app(tmp_path, key=_key())) as client:
        response = client.post(
            "/api/scenarios/support-ticket/instantiate",
            content=b"not json",
            headers={**AUTH, "Content-Type": "application/json"},
        )

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_request"}


def test_console_scenarios_not_configured(tmp_path):
    with TestClient(_app(tmp_path, scenarios=False)) as client:
        listed = client.get("/api/scenarios", headers=AUTH)
        created = client.post("/api/scenarios/support-ticket/instantiate", json={}, headers=AUTH)

    assert listed.status_code == 404
    assert listed.json() == {"error": "scenarios_not_configured"}
    assert created.status_code == 404
    assert created.json() == {"error": "scenarios_not_configured"}


def test_console_instantiate_requires_compose(tmp_path):
    with TestClient(_app(tmp_path, roles=("viewer",), key=_key())) as client:
        response = client.post("/api/scenarios/support-ticket/instantiate", json={}, headers=AUTH)

    assert response.status_code == 403
    assert response.json() == {"error": "forbidden"}


@needs_crypto
def test_console_instantiate_publishes(tmp_path):
    sink = ListAuditSink()
    with TestClient(_app(tmp_path, sink=sink, key=_key())) as client:
        response = client.post("/api/scenarios/support-ticket/instantiate", json={}, headers=AUTH)

    assert response.status_code == 200
    record = response.json()
    assert record["template_id"] == "support-ticket"
    assert record["tenant"] == "local"
    [event] = [item for item in sink.recent() if item.action == "scenario.instantiated"]
    assert event.template_id == "support-ticket"


@needs_crypto
def test_console_instantiate_openapi_scenario(tmp_path):
    with TestClient(_app(tmp_path, key=_key())) as client:
        response = client.post("/api/scenarios/contract-review/instantiate", json={}, headers=AUTH)
        scenarios = client.get("/api/scenarios", headers=AUTH).json()["scenarios"]

    assert response.status_code == 200
    review = next(item for item in scenarios if item["id"] == "contract-review")
    assert review["instantiated_at"] is not None
    assert review["connectors"][0]["state"] == "pending"


@needs_crypto
def test_console_instantiate_conflict(tmp_path):
    connectors = FileConnectorStore(tmp_path / "connectors")
    import asyncio

    asyncio.run(
        connectors.add(
            ConnectorSpec(
                connector_id="ticket-system",
                kind="http",
                base_url="https://other.example.invalid",
                methods=["GET"],
            )
        )
    )
    with TestClient(_app(tmp_path, connectors=connectors, key=_key())) as client:
        response = client.post("/api/scenarios/support-ticket/instantiate", json={}, headers=AUTH)

    assert response.status_code == 409
    assert response.json() == {"error": "connector_conflict"}


@needs_crypto
def test_console_instantiate_unknown_scenario(tmp_path):
    with TestClient(_app(tmp_path, key=_key())) as client:
        response = client.post("/api/scenarios/no-such/instantiate", json={}, headers=AUTH)

    assert response.status_code == 404
    assert response.json() == {"error": "scenario_not_found"}


@needs_crypto
def test_console_instantiate_tenant_check(tmp_path):
    with TestClient(_app(tmp_path, roles=("publisher",), key=_key())) as client:
        denied = client.post(
            "/api/scenarios/support-ticket/instantiate",
            json={"tenant": "other"},
            headers=AUTH,
        )
        allowed = client.post("/api/scenarios/support-ticket/instantiate", json={}, headers=AUTH)

    assert denied.status_code == 403
    assert denied.json() == {"error": "tenant_forbidden"}
    assert allowed.status_code == 200
