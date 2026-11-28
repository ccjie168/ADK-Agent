"""SLICE-321: MCP servers as governed connectors (ADR-0047 slice 2)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from adk_agent.core import ConnectorSpec
from adk_agent.tools import mcp_connectors
from adk_agent.tools.connectors import ConnectorDenied
from adk_agent.tools.mcp_connectors import build_mcp_tools, call_tool, discover_tools


def _stdio(**overrides) -> ConnectorSpec:
    body = {
        "connector_id": "files",
        "kind": "mcp",
        "base_url": "stdio://files",
        "mcp_transport": "stdio",
        "mcp_command": "python",
        "mcp_args": ["-m", "demo"],
    }
    body.update(overrides)
    return ConnectorSpec(**body)


class _Session:
    def __init__(self, tools, result=None, error=None) -> None:
        self._tools = tools
        self._result = result or SimpleNamespace(structuredContent={"ok": True}, content=[])
        self._error = error
        self.calls: list[tuple[str, dict]] = []

    async def initialize(self) -> None:
        return None

    async def list_tools(self):
        if self._error is not None:
            raise self._error
        return SimpleNamespace(
            tools=[SimpleNamespace(name=name, description=desc) for name, desc in self._tools]
        )

    async def call_tool(self, name, arguments):
        if self._error is not None:
            raise self._error
        self.calls.append((name, arguments))
        return self._result


def _patch_connect(monkeypatch, session):
    @asynccontextmanager
    async def _connect(spec, *, secrets=None):
        yield session

    monkeypatch.setattr(mcp_connectors, "_connect", _connect)


def test_discover_tools_lists_names(monkeypatch):
    _patch_connect(monkeypatch, _Session([("read", "Read a file"), ("write", "Write")]))

    tools = asyncio.run(discover_tools(_stdio()))

    assert tools == [("read", "Read a file"), ("write", "Write")]


def test_build_mcp_tools_prefixes_and_carries_risk(monkeypatch):
    _patch_connect(monkeypatch, _Session([("read", ""), ("write", "")]))

    tools = asyncio.run(build_mcp_tools([_stdio(risk_level="L3", data_classes=["confidential"])]))

    assert [tool.tool_id for tool in tools] == ["files.read", "files.write"]
    for tool in tools:
        assert tool.risk_level == "L3"
        assert tool.needs_approval is True
        assert tool.requires_idempotency is True
        assert tool.data_classes == ("confidential",)
        assert tool.egress == "third_party"


def test_build_mcp_tools_rejects_duplicate_names(monkeypatch):
    _patch_connect(monkeypatch, _Session([("read", "")]))
    spec = _stdio(connector_id="files")
    other = _stdio(connector_id="files")  # same id → same tool names

    with pytest.raises(ValueError):
        asyncio.run(build_mcp_tools([spec, other]))


def test_call_tool_passes_arguments(monkeypatch):
    session = _Session([("read", "")])
    _patch_connect(monkeypatch, session)

    result = asyncio.run(call_tool(_stdio(), "read", {"path": "/tmp/x"}))

    assert result == {"ok": True}
    assert session.calls == [("read", {"path": "/tmp/x"})]


def test_call_tool_surfaces_errors(monkeypatch):
    _patch_connect(monkeypatch, _Session([], error=RuntimeError("boom")))

    with pytest.raises(ConnectorDenied) as exc:
        asyncio.run(call_tool(_stdio(), "read", {}))

    assert exc.value.error_code == "connector_unavailable"


def test_tool_error_result_is_denied(monkeypatch):
    session = _Session([], result=SimpleNamespace(isError=True, content=[]))
    _patch_connect(monkeypatch, session)

    with pytest.raises(ConnectorDenied) as exc:
        asyncio.run(call_tool(_stdio(), "read", {}))

    assert exc.value.error_code == "tool_error"


def test_mcp_connector_model_rules():
    # Records written before SLICE-321 carry no transport: valid but inert.
    legacy = ConnectorSpec(
        connector_id="x",
        kind="mcp",
        base_url="https://label.example",
        methods=["GET"],
        path_prefixes=["/"],
        mcp_args=[],
    )
    assert legacy.mcp_transport is None
    with pytest.raises(ValueError):
        ConnectorSpec(
            connector_id="x",
            kind="mcp",
            base_url="stdio://x",
            mcp_transport="stdio",
        )
    with pytest.raises(ValueError):
        ConnectorSpec(connector_id="x", kind="http", base_url="https://a.example")
    with pytest.raises(ValueError):
        ConnectorSpec(
            connector_id="x",
            kind="http",
            base_url="https://a.example",
            methods=["GET"],
            path_prefixes=["/"],
            mcp_transport="stdio",
            mcp_command="python",
        )


def test_http_connectors_do_not_build_mcp_tools(monkeypatch):
    called = []

    @asynccontextmanager
    async def _connect(spec, *, secrets=None):
        called.append(spec.connector_id)
        yield _Session([("x", "")])

    monkeypatch.setattr(mcp_connectors, "_connect", _connect)
    http = ConnectorSpec(
        connector_id="crm",
        kind="http",
        base_url="https://crm.example",
        methods=["GET"],
        path_prefixes=["/"],
    )

    tools = asyncio.run(build_mcp_tools([http]))

    assert tools == []
    assert called == []


def test_stdio_commands_need_an_allowlist(monkeypatch):
    called = []

    @asynccontextmanager
    async def _connect(spec, *, secrets=None):
        called.append(spec.connector_id)
        yield _Session([("read", "")])

    monkeypatch.setattr(mcp_connectors, "_connect", _connect)

    with pytest.raises(ConnectorDenied) as exc:
        asyncio.run(build_mcp_tools([_stdio()], allowed_commands=set()))
    assert exc.value.error_code == "command_not_allowed"
    assert called == []

    tools = asyncio.run(build_mcp_tools([_stdio()], allowed_commands={"python"}))
    assert [tool.tool_id for tool in tools] == ["files.read"]
    assert called == ["files"]


def test_health_check_never_runs_a_stdio_command(monkeypatch):
    from adk_agent.registry.connector_health import check_connector

    called = []

    @asynccontextmanager
    async def _connect(spec, *, secrets=None):
        called.append(spec.connector_id)
        yield _Session([("read", "")])

    monkeypatch.setattr(mcp_connectors, "_connect", _connect)

    health = asyncio.run(check_connector(_stdio()))

    assert health.status == "unconfigured"
    assert health.reason == "command_not_allowed"
    assert called == []


def test_health_check_probes_an_allowed_stdio_command(monkeypatch):
    from adk_agent.registry.connector_health import check_connector

    @asynccontextmanager
    async def _connect(spec, *, secrets=None):
        yield _Session([("read", "")])

    monkeypatch.setattr(mcp_connectors, "_connect", _connect)

    health = asyncio.run(check_connector(_stdio(), allowed_commands={"python"}))

    assert health.status == "healthy"


def test_transport_less_records_stay_inert(monkeypatch):
    called = []

    @asynccontextmanager
    async def _connect(spec, *, secrets=None):
        called.append(spec.connector_id)
        yield _Session([("read", "")])

    monkeypatch.setattr(mcp_connectors, "_connect", _connect)
    legacy = ConnectorSpec(
        connector_id="legacy_mcp",
        kind="mcp",
        base_url="https://label.example",
        methods=["GET"],
        path_prefixes=["/"],
    )

    assert asyncio.run(build_mcp_tools([legacy])) == []
    assert called == []


def test_health_check_reports_a_transport_less_record(monkeypatch):
    from adk_agent.registry.connector_health import check_connector

    called = []

    @asynccontextmanager
    async def _connect(spec, *, secrets=None):
        called.append(spec.connector_id)
        yield _Session([("read", "")])

    monkeypatch.setattr(mcp_connectors, "_connect", _connect)
    legacy = ConnectorSpec(
        connector_id="legacy_mcp",
        kind="mcp",
        base_url="https://label.example",
        methods=["GET"],
        path_prefixes=["/"],
    )

    health = asyncio.run(check_connector(legacy))

    assert health.status == "unconfigured"
    assert health.reason == "no_transport"
    assert called == []


def test_http_connector_tools_and_catalog_skip_mcp():
    from adk_agent.tools import build_connector_tools, connector_tool_entries

    spec = _stdio()

    assert build_connector_tools([spec], secrets=None) == []  # type: ignore[arg-type]
    assert connector_tool_entries([spec]) == []
