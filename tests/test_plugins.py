"""SLICE-322: entry-point plugins as tool sources (ADR-0047 slice 3)."""

from __future__ import annotations

import json

import pytest

from adk_agent.core.plugins import PLUGINS_API
from adk_agent.plugins import load_plugins, plugin_tools
from adk_agent.tools import FunctionRegistry, ToolSpec


class _EntryPoint:
    def __init__(self, name, value=None, error=None) -> None:
        self.name = name
        self._value = value
        self._error = error

    def load(self):
        if self._error is not None:
            raise self._error
        return self._value


async def _gateway_tool(**kwargs):
    return {}


class _ToolPlugin:
    name = "plug"
    version = "1"
    api = PLUGINS_API

    def tools(self):
        return [("plug.tool", _gateway_tool, "A plugin tool")]


def _patch_entry_points(monkeypatch, entry_points):
    import adk_agent.plugins as module

    monkeypatch.setattr(module, "_entry_points", lambda group: entry_points)


class _Plugin:
    def __init__(self, name="demo", api=PLUGINS_API, tools=None, version="1") -> None:
        self.name = name
        self.api = api
        self.version = version
        self._tools = tools

    def tools(self):
        if self._tools is None:
            raise AssertionError("plugin declares no tools")
        return self._tools


def _tool(tool_id="demo.ping", risk=None, approval=False):
    async def call(**kwargs):
        return {"ok": True}

    return ToolSpec(
        tool_id=tool_id,
        handler=call,
        requires_approval=approval,
        risk_level=risk,
    )


def test_loader_reads_entry_points(monkeypatch):
    _patch_entry_points(monkeypatch, [_EntryPoint("demo", _Plugin)])

    loaded = load_plugins()

    assert [plugin.name for plugin in loaded.plugins] == ["demo"]
    assert loaded.failures == []


def test_api_mismatch_is_rejected(monkeypatch):
    _patch_entry_points(monkeypatch, [_EntryPoint("old", lambda: _Plugin(api=PLUGINS_API + 1))])

    loaded = load_plugins()

    assert loaded.plugins == []
    [failure] = loaded.failures
    assert failure.reason == "api_mismatch"
    assert failure.entry_point == "old"


def test_failed_plugin_does_not_block_others(monkeypatch):
    _patch_entry_points(
        monkeypatch,
        [
            _EntryPoint("broken", error=RuntimeError("boom")),
            _EntryPoint("demo", _Plugin),
        ],
    )

    loaded = load_plugins()

    assert [plugin.name for plugin in loaded.plugins] == ["demo"]
    [failure] = loaded.failures
    assert failure.reason == "RuntimeError"
    assert "boom" not in failure.reason


def test_plugin_tools_are_raised_to_l3(monkeypatch):
    _patch_entry_points(monkeypatch, [_EntryPoint("demo", _Plugin)])
    loaded = load_plugins()
    loaded.plugins[0]._tools = [_tool(risk=None), _tool("demo.public", risk="L2")]

    tools = plugin_tools(loaded)

    assert [tool.tool_id for tool in tools] == ["demo.ping", "demo.public"]
    for tool in tools:
        assert tool.risk_level == "L3"
        assert tool.requires_approval is True
        assert tool.needs_approval is True
        assert tool.requires_idempotency is True


def test_high_risk_plugin_tools_are_kept(monkeypatch):
    _patch_entry_points(monkeypatch, [_EntryPoint("demo", _Plugin)])
    loaded = load_plugins()
    loaded.plugins[0]._tools = [_tool(risk="L4", approval=True)]

    [tool] = plugin_tools(loaded)

    assert tool.risk_level == "L4"


def test_plugin_without_tools_is_valid(monkeypatch):
    class NoTools:
        name = "empty"
        api = PLUGINS_API

    _patch_entry_points(monkeypatch, [_EntryPoint("empty", NoTools)])

    loaded = load_plugins()

    assert [plugin.name for plugin in loaded.plugins] == ["empty"]
    assert plugin_tools(loaded) == []


def test_tuple_tools_and_duplicates(monkeypatch):
    async def handler(**kwargs):
        return {}

    _patch_entry_points(monkeypatch, [_EntryPoint("demo", _Plugin)])
    loaded = load_plugins()
    loaded.plugins[0]._tools = [
        ("demo.tuple", handler, "A tuple tool"),
        ("demo.tuple", handler, "Duplicate"),
        ("", handler, "Empty id"),
        ("demo.not_callable", "nope", "Bad handler"),
    ]

    tools = plugin_tools(loaded)

    assert [tool.tool_id for tool in tools] == ["demo.tuple"]
    reasons = [failure.reason for failure in loaded.failures]
    assert reasons == ["duplicate_tool_id", "invalid_tool", "invalid_tool"]


def test_plugin_tool_conflicts_with_gateway_tools(monkeypatch):
    _patch_entry_points(monkeypatch, [_EntryPoint("demo", _Plugin)])
    loaded = load_plugins()
    loaded.plugins[0]._tools = [_tool("clash")]

    with pytest.raises(ValueError):
        FunctionRegistry(plugin_tools(loaded) + [_tool("clash")])


def test_plugin_tools_failure_is_recorded(monkeypatch):
    class Exploding(_Plugin):
        def tools(self):
            raise RuntimeError("boom")

    _patch_entry_points(monkeypatch, [_EntryPoint("demo", Exploding)])

    loaded = load_plugins()
    tools = plugin_tools(loaded)

    assert tools == []
    assert [failure.reason for failure in loaded.failures] == ["RuntimeError"]


def test_cli_plugins_list(tmp_path, capsys, monkeypatch):
    import adk_agent.plugins as module
    from adk_agent.cli import main

    monkeypatch.setattr(
        module,
        "_entry_points",
        lambda group: [
            _EntryPoint("demo", _Plugin),
            _EntryPoint("old", lambda: _Plugin(api=0)),
        ],
    )

    code = main(["plugins", "list"])
    assert code in (0, None)
    payload = json.loads(capsys.readouterr().out)

    assert payload["plugins"] == [{"name": "demo", "version": "1", "tools": "declared"}]
    assert payload["failures"] == [{"entry_point": "old", "reason": "api_mismatch"}]


def test_plugin_failure_is_audited(monkeypatch):
    from types import SimpleNamespace

    import adk_agent.plugins as module
    from adk_agent.audit import ListAuditSink
    from adk_agent.cli import _plugin_tool_specs

    monkeypatch.setattr(
        module, "_entry_points", lambda group: [_EntryPoint("old", lambda: _Plugin(api=0))]
    )
    sink = ListAuditSink()

    specs = _plugin_tool_specs(SimpleNamespace(plugins=True), sink, "local")

    assert specs == []
    [event] = sink.recent(10)
    assert event.action == "plugin.load_failed"
    assert event.target == "old"
    assert event.error_code == "api_mismatch"
    assert event.tenant == "local"


def test_gateway_does_not_load_plugins_by_default(monkeypatch):
    from types import SimpleNamespace

    import adk_agent.plugins as module
    from adk_agent.cli import _plugin_tool_specs

    called = []
    monkeypatch.setattr(module, "_entry_points", lambda group: called.append(group) or [])

    assert _plugin_tool_specs(SimpleNamespace(plugins=False), None, "local") == []
    assert _plugin_tool_specs(SimpleNamespace(), None, "local") == []
    assert called == []


def test_tools_phase_failures_are_audited(monkeypatch):
    from types import SimpleNamespace

    import adk_agent.plugins as module
    from adk_agent.audit import ListAuditSink
    from adk_agent.cli import _plugin_tool_specs

    class Exploding:
        name = "boom"
        api = PLUGINS_API

        def tools(self):
            raise RuntimeError("secret-text")

    monkeypatch.setattr(module, "_entry_points", lambda group: [_EntryPoint("boom", Exploding)])
    sink = ListAuditSink()

    assert _plugin_tool_specs(SimpleNamespace(plugins=True), sink, "local") == []

    [event] = sink.recent(10)
    assert event.target == "boom"
    assert event.error_code == "RuntimeError"


def test_plugin_item_errors_never_escape(monkeypatch):
    class BadIterable:
        def __iter__(self):
            raise RuntimeError("secret-text")

    _patch_entry_points(monkeypatch, [_EntryPoint("demo", _Plugin)])
    loaded = load_plugins()
    loaded.plugins[0]._tools = [BadIterable()]

    tools = plugin_tools(loaded)

    assert tools == []
    assert [failure.reason for failure in loaded.failures] == ["invalid_tool"]


def test_cross_plugin_duplicate_is_skipped(monkeypatch):
    async def handler(**kwargs):
        return {}

    _patch_entry_points(
        monkeypatch,
        [_EntryPoint("a", lambda: _Plugin(name="a")), _EntryPoint("b", lambda: _Plugin(name="b"))],
    )
    loaded = load_plugins()
    loaded.plugins[0]._tools = [("dup", handler, "first")]
    loaded.plugins[1]._tools = [("dup", handler, "second")]

    tools = plugin_tools(loaded)

    assert [tool.tool_id for tool in tools] == ["dup"]
    assert [(f.entry_point, f.reason) for f in loaded.failures] == [("b", "duplicate_tool_id")]


def _run_gateway(monkeypatch, argv, entry_points):
    """Run serve-tool-gateway with uvicorn and the app builder stubbed out."""
    import uvicorn

    import adk_agent.cli as cli_mod
    import adk_agent.plugins as plugins_mod
    import adk_agent.tools as tools_mod

    captured: dict = {}

    class SpyGateway:
        def __init__(self, registry, **kwargs):
            captured["ids"] = sorted(spec.tool_id for spec in registry.specs())

    async def handler(**kwargs):
        return {}

    monkeypatch.setattr(tools_mod, "FunctionToolGateway", SpyGateway)
    monkeypatch.setattr("adk_agent.tools.service.build_tool_gateway_app", lambda *a, **k: object())
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: None)
    monkeypatch.setattr(plugins_mod, "_entry_points", lambda group: entry_points)

    cli_mod.main(["serve-tool-gateway", "--host", "127.0.0.1", "--port", "0", *argv])
    return captured


def test_gateway_keeps_file_tools_when_plugins_are_loaded(tmp_path, monkeypatch):
    tools_file = tmp_path / "tools.py"
    tools_file.write_text("tools = {'filetool': lambda: {'ok': True}}\n", encoding="utf-8")

    captured = _run_gateway(
        monkeypatch,
        ["--tools", str(tools_file), "--plugins", "--plugin-in-process"],
        [_EntryPoint("plug", _ToolPlugin)],
    )

    assert captured["ids"] == ["filetool", "plug.tool"]


def test_gateway_runs_with_plugins_alone(monkeypatch):
    captured = _run_gateway(
        monkeypatch,
        ["--plugins", "--plugin-in-process"],
        [_EntryPoint("plug", _ToolPlugin)],
    )

    assert captured["ids"] == ["plug.tool"]
