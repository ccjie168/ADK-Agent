"""SLICE-362: the console lists built-in examples and imports OpenAPI ones."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent.audit import ListAuditSink
from adk_agent.console import build_console_app
from adk_agent.registry import FileConnectorStore

AUTH = {"Authorization": "Bearer secret"}


def _app(tmp_path, *, roles=("admin",), connectors=True, audit=None):
    return build_console_app(
        {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")},
        auth_token="secret",
        roles=roles,
        connectors=FileConnectorStore(tmp_path / "connectors") if connectors else None,
        audit_sink=audit,
    )


def test_connector_examples_lists_builtin(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        response = client.get("/api/connector-examples", headers=AUTH)

    assert response.status_code == 200
    entries = {item["name"]: item for item in response.json()}
    sap = entries["sap-purchase-orders.json"]
    assert sap["kind"] == "openapi"
    assert sap["connector_id"] == "sap"
    assert sap["importable"] is True
    assert sap["illustrative"] is True
    assert {tool["tool_id"] for tool in sap["tools"]} == {
        "sap.listPurchaseOrders",
        "sap.getPurchaseOrder",
        "sap.createPurchaseOrder",
        "sap.updatePurchaseOrder",
    }

    mcp = entries["mcp-http.json"]
    assert mcp["kind"] == "mcp"
    assert mcp["transport"] == "http"
    assert mcp["importable"] is False
    assert mcp["tools"] == []

    assert sum(1 for item in entries.values() if item["kind"] == "openapi") == 6
    assert sum(1 for item in entries.values() if item["kind"] == "mcp") == 2


def test_examples_are_listed_without_a_connector_store(tmp_path):
    with TestClient(_app(tmp_path, connectors=False)) as client:
        response = client.get("/api/connector-examples", headers=AUTH)

    assert response.status_code == 200
    assert response.json()


def test_connector_examples_requires_connectors_read(tmp_path):
    with TestClient(_app(tmp_path, roles=["requester"])) as client:
        response = client.get("/api/connector-examples", headers=AUTH)

    assert response.status_code == 403
    assert response.json() == {"error": "forbidden"}


def test_import_requires_connectors_manage(tmp_path):
    with TestClient(_app(tmp_path, roles=["operator"])) as client:
        response = client.post(
            "/api/connectors/import-openapi",
            json={"example": "sap-purchase-orders.json", "dry_run": True},
            headers=AUTH,
        )

    assert response.status_code == 403
    assert response.json() == {"error": "forbidden"}


def test_connector_example_preview_does_not_store(tmp_path):
    store = FileConnectorStore(tmp_path / "connectors")
    app = build_console_app(
        {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")},
        auth_token="secret",
        roles=["admin"],
        connectors=store,
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/connectors/import-openapi",
            json={"example": "sap-purchase-orders.json", "dry_run": True},
            headers=AUTH,
        )

    assert response.status_code == 200
    body = response.json()
    assert body["dry_run"] is True
    assert body["connector"]["connector_id"] == "sap"
    assert [tool["tool_id"] for tool in body["tools"]][0].startswith("sap.")
    assert asyncio.run(store.list("local")) == []


def test_import_connector_example_adds_it(tmp_path):
    sink = ListAuditSink()
    with TestClient(_app(tmp_path, audit=sink)) as client:
        response = client.post(
            "/api/connectors/import-openapi",
            json={"example": "sap-purchase-orders.json"},
            headers=AUTH,
        )
        listed = client.get("/api/connectors?tenant=local", headers=AUTH)

    assert response.status_code == 201
    assert response.json()["dry_run"] is False
    assert response.json()["connector"]["connector_id"] == "sap"
    assert [item["connector_id"] for item in listed.json()] == ["sap"]
    [event] = [item for item in sink.recent() if item.action == "connector.register"]
    assert event.target == "local/sap"


def test_import_rejects_unknown_and_mcp_examples(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        unknown = client.post(
            "/api/connectors/import-openapi",
            json={"example": "missing.json"},
            headers=AUTH,
        )
        unsafe = client.post(
            "/api/connectors/import-openapi",
            json={"example": "../secrets.json"},
            headers=AUTH,
        )
        mcp = client.post(
            "/api/connectors/import-openapi",
            json={"example": "mcp-http.json"},
            headers=AUTH,
        )
        bad_dry_run = client.post(
            "/api/connectors/import-openapi",
            json={"example": "sap-purchase-orders.json", "dry_run": "true"},
            headers=AUTH,
        )

    assert unknown.status_code == 404
    assert unknown.json() == {"error": "example_not_found"}
    assert unsafe.status_code == 404
    assert mcp.status_code == 400
    assert mcp.json() == {"error": "example_not_importable"}
    assert bad_dry_run.status_code == 400
    assert bad_dry_run.json() == {"error": "invalid_request"}


def test_import_conflict_is_reported(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        first = client.post(
            "/api/connectors/import-openapi",
            json={"example": "sap-purchase-orders.json"},
            headers=AUTH,
        )
        same = client.post(
            "/api/connectors/import-openapi",
            json={"example": "sap-purchase-orders.json"},
            headers=AUTH,
        )
        different = client.post(
            "/api/connectors/import-openapi",
            json={
                "example": "sap-purchase-orders.json",
                "base_url": "https://sap.other.example",
            },
            headers=AUTH,
        )

    assert first.status_code == 201
    assert same.status_code == 201
    assert different.status_code == 409
    assert different.json() == {"error": "connector_conflict"}


def test_reimport_reports_the_stored_record(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        first = client.post(
            "/api/connectors/import-openapi",
            json={"example": "sap-purchase-orders.json"},
            headers=AUTH,
        )
        client.post("/api/connectors/sap/disable", headers=AUTH)
        second = client.post(
            "/api/connectors/import-openapi",
            json={"example": "sap-purchase-orders.json"},
            headers=AUTH,
        )

    assert first.status_code == 201
    assert second.status_code == 201
    assert second.json()["connector"]["enabled"] is False


def test_import_base_url_override_is_used(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        response = client.post(
            "/api/connectors/import-openapi",
            json={
                "example": "manhattan-inventory.json",
                "base_url": "https://wms.acme.example",
                "dry_run": True,
            },
            headers=AUTH,
        )

    assert response.status_code == 200
    assert response.json()["connector"]["base_url"] == "https://wms.acme.example"
