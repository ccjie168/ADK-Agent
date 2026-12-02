"""SLICE-363: console MCP registration follows the ADR-0056 stdio policy."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent.audit import ListAuditSink
from adk_agent.console import build_console_app
from adk_agent.core import ConnectorSpec, parse_credential_ref
from adk_agent.registry import FileConnectorRequestStore, FileConnectorStore

AUTH = {"Authorization": "Bearer secret"}
EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "connectors"


def _app(
    tmp_path,
    *,
    roles=("admin",),
    allow_mcp_stdio=False,
    commands=(),
    requests=False,
    audit=None,
):
    return build_console_app(
        {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")},
        auth_token="secret",
        roles=list(roles),
        connectors=FileConnectorStore(tmp_path / "connectors"),
        connector_requests=(
            FileConnectorRequestStore(tmp_path / "connector-requests") if requests else None
        ),
        allow_mcp_stdio=allow_mcp_stdio,
        mcp_allowed_commands=list(commands),
        audit_sink=audit,
    )


def _mcp_body(**overrides):
    body = {
        "connector_id": "mcp-files",
        "tenant": "local",
        "kind": "mcp",
        "base_url": "stdio://files",
        "mcp_transport": "stdio",
        "mcp_command": "npx",
        "mcp_args": ["-y", "@modelcontextprotocol/server-filesystem", "/srv/adk-data"],
        "data_classes": ["confidential"],
        "risk_level": "L3",
    }
    body.update(overrides)
    return body


def test_mcp_config_reports_stdio_disabled_by_default(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        response = client.get("/api/connectors/mcp-config", headers=AUTH)

    assert response.status_code == 200
    assert response.json() == {
        "stdio_enabled": False,
        "allowed_commands": [],
        "risk_floor": "L3",
    }


def test_mcp_config_requires_connectors_manage(tmp_path):
    with TestClient(_app(tmp_path, roles=["operator"])) as client:
        response = client.get("/api/connectors/mcp-config", headers=AUTH)

    assert response.status_code == 403
    assert response.json() == {"error": "forbidden"}


def test_mcp_config_reports_allowed_commands(tmp_path):
    with TestClient(
        _app(tmp_path, allow_mcp_stdio=True, commands=["npx", "docker", "npx"])
    ) as client:
        response = client.get("/api/connectors/mcp-config", headers=AUTH)

    assert response.status_code == 200
    assert response.json() == {
        "stdio_enabled": True,
        "allowed_commands": ["docker", "npx"],
        "risk_floor": "L3",
    }


def test_register_http_mcp_from_console(tmp_path):
    sink = ListAuditSink()
    body = {
        "connector_id": "mcp-support",
        "tenant": "local",
        "kind": "mcp",
        "base_url": "https://mcp.example.internal/mcp",
        "mcp_transport": "http",
        "data_classes": ["internal"],
        "risk_level": "L2",
    }
    with TestClient(_app(tmp_path, audit=sink)) as client:
        created = client.post("/api/connectors", json=body, headers=AUTH)
        listed = client.get("/api/connectors?tenant=local", headers=AUTH)

    assert created.status_code == 201
    assert created.json()["mcp_transport"] == "http"
    assert [item["connector_id"] for item in listed.json()] == ["mcp-support"]
    [event] = [item for item in sink.recent() if item.action == "connector.register"]
    assert event.target == "local/mcp-support"


def test_register_stdio_mcp_requires_the_flag(tmp_path):
    with TestClient(_app(tmp_path, commands=["npx"])) as client:
        response = client.post(
            "/api/connectors",
            json={**_mcp_body(), "confirm_stdio": True},
            headers=AUTH,
        )

    assert response.status_code == 403
    assert response.json() == {"error": "mcp_stdio_disabled"}


def test_register_stdio_mcp_requires_an_allowed_command(tmp_path):
    with TestClient(_app(tmp_path, allow_mcp_stdio=True, commands=["docker"])) as client:
        response = client.post(
            "/api/connectors",
            json={**_mcp_body(), "confirm_stdio": True},
            headers=AUTH,
        )

    assert response.status_code == 403
    assert response.json() == {"error": "mcp_command_not_allowed"}


def test_register_stdio_mcp_requires_l3(tmp_path):
    missing = {key: value for key, value in _mcp_body().items() if key != "risk_level"}
    with TestClient(_app(tmp_path, allow_mcp_stdio=True, commands=["npx"])) as client:
        low = client.post(
            "/api/connectors",
            json={**_mcp_body(risk_level="L2"), "confirm_stdio": True},
            headers=AUTH,
        )
        absent = client.post(
            "/api/connectors",
            json={**missing, "confirm_stdio": True},
            headers=AUTH,
        )

    assert low.status_code == 400
    assert low.json() == {"error": "mcp_stdio_risk_floor"}
    assert absent.status_code == 400
    assert absent.json() == {"error": "mcp_stdio_risk_floor"}


def test_register_stdio_mcp_requires_confirmation(tmp_path):
    with TestClient(_app(tmp_path, allow_mcp_stdio=True, commands=["npx"])) as client:
        absent = client.post("/api/connectors", json=_mcp_body(), headers=AUTH)
        rejected = client.post(
            "/api/connectors",
            json={**_mcp_body(), "confirm_stdio": False},
            headers=AUTH,
        )
        wrong_type = client.post(
            "/api/connectors",
            json={**_mcp_body(), "confirm_stdio": "true"},
            headers=AUTH,
        )

    assert absent.status_code == 400
    assert absent.json() == {"error": "confirmation_required"}
    assert rejected.status_code == 400
    assert rejected.json() == {"error": "confirmation_required"}
    assert wrong_type.status_code == 400
    assert wrong_type.json() == {"error": "invalid_request"}


def test_register_stdio_mcp_with_flags(tmp_path):
    sink = ListAuditSink()
    with TestClient(_app(tmp_path, allow_mcp_stdio=True, commands=["npx"], audit=sink)) as client:
        created = client.post(
            "/api/connectors",
            json={**_mcp_body(), "confirm_stdio": True},
            headers=AUTH,
        )
        listed = client.get("/api/connectors?tenant=local", headers=AUTH)

    assert created.status_code == 201
    assert created.json()["risk_level"] == "L3"
    assert created.json()["mcp_command"] == "npx"
    assert [item["connector_id"] for item in listed.json()] == ["mcp-files"]
    [event] = [item for item in sink.recent() if item.action == "connector.register"]
    assert event.target == "local/mcp-files"


def test_approving_stdio_request_requires_the_flag(tmp_path):
    with TestClient(_app(tmp_path, commands=["npx"], requests=True)) as client:
        requested = client.post(
            "/api/connector-requests",
            json={"spec": _mcp_body(), "reason": "need local files"},
            headers=AUTH,
        )
        request_id = requested.json()["request_id"]
        decided = client.post(
            f"/api/connector-requests/{request_id}/decide",
            json={"approved": True},
            headers=AUTH,
        )
        still = client.get("/api/connector-requests?tenant=local", headers=AUTH)

    assert requested.status_code == 201
    assert decided.status_code == 403
    assert decided.json() == {"error": "mcp_stdio_disabled"}
    assert [item["status"] for item in still.json()] == ["pending"]


def test_approving_stdio_request_with_flags_registers_it(tmp_path):
    with TestClient(
        _app(tmp_path, allow_mcp_stdio=True, commands=["npx"], requests=True)
    ) as client:
        requested = client.post(
            "/api/connector-requests",
            json={"spec": _mcp_body(), "reason": "need local files"},
            headers=AUTH,
        )
        request_id = requested.json()["request_id"]
        decided = client.post(
            f"/api/connector-requests/{request_id}/decide",
            json={"approved": True},
            headers=AUTH,
        )
        listed = client.get("/api/connectors?tenant=local", headers=AUTH)

    assert decided.status_code == 200
    assert decided.json()["status"] == "approved"
    assert [item["connector_id"] for item in listed.json()] == ["mcp-files"]


def test_connector_examples_expose_mcp_form_fields(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        response = client.get("/api/connector-examples", headers=AUTH)

    assert response.status_code == 200
    entries = {item["name"]: item for item in response.json()}
    stdio = entries["mcp-stdio.json"]["fields"]
    assert stdio["mcp_transport"] == "stdio"
    assert stdio["mcp_command"] == "npx"
    assert stdio["mcp_args"][0] == "-y"
    assert stdio["data_classes"] == ["confidential"]
    assert stdio["risk_level"] == "L3"
    assert stdio["tenant"] is None
    http = entries["mcp-http.json"]["fields"]
    assert http["tenant"] == "local"
    assert http["auth_ref"] == "secret://local/mcp-support-token"
    assert entries["sap-purchase-orders.json"]["fields"] is None


def test_mcp_http_example_uses_matching_tenant():
    payload = json.loads((EXAMPLES / "mcp-http.json").read_text(encoding="utf-8"))

    spec = ConnectorSpec.model_validate(payload)
    ref_tenant, _ = parse_credential_ref(spec.auth_ref or "")

    assert spec.tenant == "local"
    assert spec.tenant == ref_tenant
