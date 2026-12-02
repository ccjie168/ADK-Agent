"""SLICE-075: the tool catalog file is validated before the console uses it."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from adk_agent.core import ConnectorSpec
from adk_agent.tools import (
    ToolCatalog,
    ToolCatalogError,
    ToolEntry,
    connector_tool_entries,
    load_tool_catalog,
)


def _write(tmp_path, payload):
    path = tmp_path / "tools.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _entry(**overrides):
    entry = {
        "tool_id": "crm.read",
        "description": "read a CRM record",
        "source": "function",
        "data_classes": ["internal"],
        "requires_approval": False,
        "tenant": None,
    }
    entry.update(overrides)
    return entry


def test_load_catalog(tmp_path):
    path = _write(
        tmp_path,
        {"version": 1, "tools": [_entry(), _entry(tool_id="crm.write", source="mcp")]},
    )

    catalog = load_tool_catalog(path)

    assert isinstance(catalog, ToolCatalog)
    assert [tool.tool_id for tool in catalog.tools] == ["crm.read", "crm.write"]
    assert catalog.tools[1].source == "mcp"


def test_duplicate_tool_id(tmp_path):
    path = _write(tmp_path, {"version": 1, "tools": [_entry(), _entry()]})

    with pytest.raises(ToolCatalogError, match="duplicate"):
        load_tool_catalog(path)


def test_bad_source(tmp_path):
    path = _write(tmp_path, {"version": 1, "tools": [_entry(source="shell")]})

    with pytest.raises(ToolCatalogError):
        load_tool_catalog(path)


def test_bad_version(tmp_path):
    path = _write(tmp_path, {"version": 2, "tools": [_entry()]})

    with pytest.raises(ToolCatalogError):
        load_tool_catalog(path)


def test_unsafe_tool_id(tmp_path):
    path = _write(tmp_path, {"version": 1, "tools": [_entry(tool_id="../escape")]})

    with pytest.raises(ToolCatalogError):
        load_tool_catalog(path)


def _connector(**overrides):
    spec = {
        "connector_id": "crm.http",
        "kind": "http",
        "base_url": "https://crm.example.com",
        "methods": ["GET"],
        "data_classes": ["internal"],
    }
    spec.update(overrides)
    return ConnectorSpec.model_validate(spec)


def test_connector_entry():
    [entry] = connector_tool_entries([_connector()])

    assert entry.tool_id == "crm.http"
    assert entry.description == "http connector to https://crm.example.com"
    assert entry.source == "connector"
    assert entry.data_classes == ["internal"]
    assert entry.requires_approval is False
    assert entry.tenant is None


def test_connector_entry_skips_disabled():
    specs = [
        _connector(connector_id="crm.on"),
        _connector(connector_id="crm.off", enabled=False),
    ]

    assert [entry.tool_id for entry in connector_tool_entries(specs)] == ["crm.on"]


def test_catalog_entry_metadata_roundtrips(tmp_path):
    schema = {"type": "object", "properties": {"id": {"type": "string"}}}
    path = _write(
        tmp_path,
        {
            "version": 1,
            "tools": [
                _entry(
                    risk_level="L2",
                    write=True,
                    idempotency_required=True,
                    delegation="controlled-service",
                    input_schema=schema,
                    version="2.1.0",
                    owner="integration-team",
                    timeout_seconds=12.5,
                )
            ],
        },
    )

    [tool] = load_tool_catalog(path).tools

    assert tool.input_schema == schema
    assert tool.version == "2.1.0"
    assert tool.owner == "integration-team"
    assert tool.timeout_seconds == 12.5
    assert tool.risk_level == "L2"
    assert tool.write is True
    assert tool.requires_idempotency is True


def test_catalog_entry_metadata_defaults_are_backward_compatible(tmp_path):
    path = _write(tmp_path, {"version": 1, "tools": [_entry()]})

    [tool] = load_tool_catalog(path).tools

    assert tool.input_schema is None
    assert tool.version == "1"
    assert tool.owner == ""
    assert tool.timeout_seconds is None
    assert tool.requires_idempotency is False


def test_catalog_entry_metadata_validation(tmp_path):
    invalid = [
        {"version": "../bad"},
        {"version": "v" * 65},
        {"owner": "o" * 201},
        {"timeout_seconds": 0},
        {"timeout_seconds": 3601},
        {"input_schema": ["not", "an", "object"]},
        {"input_schema": {"blob": "x" * 65526}},
        {"input_schema": {"maximum": float("inf")}},
    ]
    for overrides in invalid:
        path = _write(tmp_path, {"version": 1, "tools": [_entry(**overrides)]})
        with pytest.raises(ToolCatalogError):
            load_tool_catalog(path)

    with pytest.raises(ValidationError):
        ToolEntry(tool_id="direct", source="function", input_schema={"bad": object()})
    with pytest.raises(ValidationError):
        ToolEntry(tool_id="direct", source="function", timeout_seconds=-1)

    boundary = _write(
        tmp_path,
        {
            "version": 1,
            "tools": [
                _entry(
                    version="v" * 64,
                    owner="o" * 200,
                    timeout_seconds=3600,
                    input_schema={"root": "x" * 65525},
                )
            ],
        },
    )
    [tool] = load_tool_catalog(boundary).tools
    assert tool.version == "v" * 64
    assert tool.owner == "o" * 200
    assert tool.timeout_seconds == 3600.0
    assert tool.input_schema == {"root": "x" * 65525}


def test_connector_entry_carries_timeout_and_defaults():
    [entry] = connector_tool_entries([_connector(timeout_seconds=25)])

    assert entry.timeout_seconds == 25.0
    assert entry.version == "1"
    assert entry.owner == ""
    assert entry.input_schema is None

    [operation] = connector_tool_entries(
        [_connector(operations=[{"tool_id": "crm.http.list", "path": "/v1/list", "method": "GET"}])]
    )
    assert operation.timeout_seconds == 10.0
