"""SLICE-346: the shipped connector examples import into real tools."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from adk_agent.connector_examples import ConnectorExampleError, load_example_catalog
from adk_agent.core import ConnectorSpec
from adk_agent.tools import import_openapi

EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "connectors"

CASES = {
    "github-issues": (
        "github",
        {
            "github.listIssues": ("L2", False),
            "github.createIssue": ("L3", True),
            "github.createIssueComment": ("L2", True),
        },
    ),
    "jira-issues": (
        "jira",
        {
            "jira.searchIssues": ("L2", False),
            "jira.createIssue": ("L3", True),
            "jira.transitionIssue": ("L3", True),
        },
    ),
    "slack-messages": (
        "slack",
        {
            "slack.listChannels": ("L2", False),
            "slack.postMessage": ("L3", True),
            "slack.inviteToChannel": ("L2", True),
        },
    ),
    "sap-purchase-orders": (
        "sap",
        {
            "sap.listPurchaseOrders": ("L2", False),
            "sap.getPurchaseOrder": ("L2", False),
            "sap.createPurchaseOrder": ("L3", True),
            "sap.updatePurchaseOrder": ("L3", True),
        },
    ),
    "manhattan-inventory": (
        "manhattan",
        {
            "manhattan.listInventory": ("L2", False),
            "manhattan.getShipment": ("L2", False),
            "manhattan.confirmShipment": ("L3", True),
        },
    ),
    "mes-work-orders": (
        "mes",
        {
            "mes.listWorkOrders": ("L2", False),
            "mes.getWorkOrder": ("L2", False),
            "mes.reportProduction": ("L3", True),
        },
    ),
}

ILLUSTRATIVE = ("sap-purchase-orders", "manhattan-inventory", "mes-work-orders")

MCP_EXAMPLES = {
    "mcp-http": ("http", "mcp-support", "L2"),
    "mcp-stdio": ("stdio", "mcp-files", "L3"),
}


@pytest.mark.parametrize("stem", sorted(CASES))
def test_connector_example_imports(stem):
    connector_id, expected = CASES[stem]
    document = json.loads((EXAMPLES / f"{stem}.json").read_text(encoding="utf-8"))

    imported = import_openapi(document, connector_id)

    assert imported.skipped == []
    assert {tool.tool_id: (tool.risk_level, tool.write) for tool in imported.tools} == expected
    assert imported.connector.base_url.startswith("https://")


@pytest.mark.parametrize("stem", sorted(CASES))
def test_connector_examples_carry_no_secrets(stem):
    text = (EXAMPLES / f"{stem}.json").read_text(encoding="utf-8")

    assert "secret://" not in text
    assert "Bearer " not in text
    assert "ghp_" not in text
    assert "xoxb-" not in text


def test_sap_example_marks_purchase_orders_confidential():
    document = json.loads((EXAMPLES / "sap-purchase-orders.json").read_text(encoding="utf-8"))

    imported = import_openapi(document, "sap")

    for tool_id in ("sap.createPurchaseOrder", "sap.updatePurchaseOrder"):
        tool = next(item for item in imported.tools if item.tool_id == tool_id)
        assert tool.data_classes == ["internal", "confidential"]


@pytest.mark.parametrize("stem", ILLUSTRATIVE)
def test_illustrative_examples_are_labeled(stem):
    document = json.loads((EXAMPLES / f"{stem}.json").read_text(encoding="utf-8"))

    assert "not a vendor-certified" in document["info"]["description"]


@pytest.mark.parametrize("stem", sorted(MCP_EXAMPLES))
def test_mcp_example_records_validate(stem):
    transport, connector_id, risk = MCP_EXAMPLES[stem]
    payload = json.loads((EXAMPLES / f"{stem}.json").read_text(encoding="utf-8"))

    spec = ConnectorSpec.model_validate(payload)

    assert spec.kind == "mcp"
    assert spec.mcp_transport == transport
    assert spec.connector_id == connector_id
    assert spec.risk_level == risk
    assert spec.operations == []


def test_mcp_stdio_example_names_the_allowlisted_command():
    payload = json.loads((EXAMPLES / "mcp-stdio.json").read_text(encoding="utf-8"))

    spec = ConnectorSpec.model_validate(payload)

    assert spec.mcp_command == "npx"
    assert spec.mcp_args[:1] == ["-y"]
    assert spec.risk_level == "L3"
    assert spec.data_classes == ["confidential"]


def test_mcp_examples_carry_no_real_secrets():
    for stem in MCP_EXAMPLES:
        text = (EXAMPLES / f"{stem}.json").read_text(encoding="utf-8")

        assert "Bearer " not in text
        assert "ghp_" not in text
        assert "sk-" not in text


def test_jira_example_uses_the_live_search_endpoint():
    document = json.loads((EXAMPLES / "jira-issues.json").read_text(encoding="utf-8"))

    imported = import_openapi(document, "jira")

    search = next(
        operation
        for operation in imported.connector.operations
        if operation.tool_id == "jira.searchIssues"
    )
    assert search.path == "/rest/api/3/search/jql"


def test_imported_connector_binds_auth_ref_after_disable_enable(tmp_path):
    from adk_agent.registry import FileConnectorStore

    document = json.loads((EXAMPLES / "github-issues.json").read_text(encoding="utf-8"))
    imported = import_openapi(document, "github")
    store = FileConnectorStore(tmp_path / "connectors")

    asyncio.run(store.add(imported.connector))
    assert imported.connector.auth_ref is None

    asyncio.run(store.disable("github", by="test"))
    enabled = asyncio.run(
        store.enable(
            "github",
            auth_ref="secret://local/github-token",
            by="test",  # pragma: allowlist secret
        )
    )

    assert enabled.enabled is True
    assert enabled.auth_ref == "secret://local/github-token"  # pragma: allowlist secret


def test_connector_examples_are_packaged():
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"

    assert '"examples/connectors" = "adk_agent/connector_examples"' in pyproject.read_text(
        encoding="utf-8"
    )


def test_missing_example_directory_is_an_error(tmp_path):
    with pytest.raises(ConnectorExampleError):
        load_example_catalog(tmp_path / "missing")
