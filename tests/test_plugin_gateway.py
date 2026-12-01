"""SLICE-345: plugin hosts behind the tool gateway (ADR-0054 slice 2)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

PLUGIN_SOURCE = """\
import asyncio


class Plugin:
    name = "fixture"
    api = 1

    def tools(self):
        return [
            ("fixture.echo", self.echo, "echo"),
            ("fixture.sleepy", self.sleepy, "sleep"),
            ("fixture.broken", self.broken, "raise"),
        ]

    def echo(self, **kwargs):
        return {"echo": kwargs}

    async def sleepy(self, seconds=5):
        await asyncio.sleep(seconds)
        return "awake"

    def broken(self):
        raise RuntimeError("secret-value")
"""

OTHER_SOURCE = """\
class Plugin:
    name = "other"
    api = 1

    def tools(self):
        return [("other.echo", self.echo, "echo")]

    def echo(self, **kwargs):
        return {"other": kwargs}
"""


def _package(root: Path) -> Path:
    pkg = root / "gateway_pkg"
    pkg.mkdir()
    (pkg / "fixture_plugin.py").write_text(PLUGIN_SOURCE, encoding="utf-8")
    (pkg / "other_plugin.py").write_text(OTHER_SOURCE, encoding="utf-8")
    dist = pkg / "fixture_plugin-1.0.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: fixture-plugin\nVersion: 1.0.0\n",
        encoding="utf-8",
    )
    (dist / "entry_points.txt").write_text(
        "[adk_agent.plugins]\nfixture = fixture_plugin:Plugin\nother = other_plugin:Plugin\n",
        encoding="utf-8",
    )
    return pkg


class _Sink:
    def __init__(self) -> None:
        self.events: list[object] = []

    async def emit(self, event: object) -> None:
        self.events.append(event)


def _start(names, pkg, **kwargs):
    from adk_agent.plugins.gateway import start_hosts

    return start_hosts(names, plugin_path=[str(pkg)], sink=kwargs.pop("sink", None), **kwargs)


def test_gateway_starts_no_plugin_without_allow():
    from adk_agent.cli import _plugin_selection

    mode, names = _plugin_selection(
        SimpleNamespace(plugins=True, plugin_allow=[], plugin_in_process=False)
    )

    assert (mode, names) == ("none", ())


def test_plugin_allow_filters_entry_points(tmp_path):
    pkg = _package(tmp_path)

    async def run():
        hosted = await _start(["fixture"], pkg)
        try:
            return [spec.tool_id for spec in hosted.specs]
        finally:
            await hosted.close()

    tool_ids = asyncio.run(run())

    assert tool_ids == ["fixture.echo", "fixture.sleepy", "fixture.broken"]
    assert not any(tool_id.startswith("other.") for tool_id in tool_ids)


def test_host_tools_are_gateway_tools(tmp_path):
    pkg = _package(tmp_path)

    async def run():
        hosted = await _start(["fixture"], pkg)
        try:
            spec = next(item for item in hosted.specs if item.tool_id == "fixture.echo")
            return await spec.handler(**{"x": 1})
        finally:
            await hosted.close()

    assert asyncio.run(run()) == {"echo": {"x": 1}}


def test_host_load_failure_is_audited_and_skipped(tmp_path, capsys):
    sink = _Sink()

    async def run():
        hosted = await _start(["missing", "fixture"], _package(tmp_path), sink=sink)
        try:
            return [spec.tool_id for spec in hosted.specs]
        finally:
            await hosted.close()

    tool_ids = asyncio.run(run())

    assert tool_ids and all(tool_id.startswith("fixture.") for tool_id in tool_ids)
    assert [event.action for event in sink.events] == ["plugin.load_failed"]
    assert sink.events[0].error_code == "entry_point_not_found"
    assert "missing" in capsys.readouterr().err


def test_host_crash_maps_to_plugin_crashed(tmp_path):
    from adk_agent.plugins.gateway import PluginCallError

    async def run():
        hosted = await _start(["fixture"], _package(tmp_path), call_timeout=0.2)
        try:
            spec = next(item for item in hosted.specs if item.tool_id == "fixture.sleepy")
            with pytest.raises(PluginCallError) as exc:
                await spec.handler(**{"seconds": 5})
            return exc.value.error_code
        finally:
            await hosted.close()

    assert asyncio.run(run()) == "plugin_crashed"


def test_host_tool_errors_keep_the_kind(tmp_path):
    from adk_agent.plugins.gateway import PluginCallError

    async def run():
        hosted = await _start(["fixture"], _package(tmp_path))
        try:
            spec = next(item for item in hosted.specs if item.tool_id == "fixture.broken")
            with pytest.raises(PluginCallError) as exc:
                await spec.handler()
            return exc.value.error_code, str(exc.value)
        finally:
            await hosted.close()

    error_code, message = asyncio.run(run())

    assert error_code == "tool_error"
    assert "secret-value" not in message


def test_hosts_are_closed_with_the_gateway(tmp_path):
    async def run():
        hosted = await _start(["fixture", "other"], _package(tmp_path))
        assert len(hosted.hosts) == 2
        await hosted.close()
        return [host.returncode for host in hosted.hosts]

    assert all(code is not None for code in asyncio.run(run()))


def test_plugin_flags_require_plugins(capsys):
    from adk_agent import cli

    for argv in (
        ["serve-tool-gateway", "--plugin-allow", "fixture"],
        ["serve-tool-gateway", "--plugin-in-process"],
    ):
        with pytest.raises(SystemExit) as exc:
            cli.main(argv)
        assert exc.value.code == 1

    with pytest.raises(SystemExit) as exc:
        cli.main(["serve-tool-gateway", "--plugins", "--plugin-allow", "a", "--plugin-in-process"])
    assert exc.value.code == 1


def test_plugin_in_process_keeps_the_legacy_loader():
    from adk_agent.cli import _plugin_selection

    mode, names = _plugin_selection(
        SimpleNamespace(plugins=True, plugin_allow=[], plugin_in_process=True)
    )

    assert (mode, names) == ("process", ())


def test_plugin_allow_is_deduplicated():
    from adk_agent.cli import _plugin_selection

    mode, names = _plugin_selection(
        SimpleNamespace(plugins=True, plugin_allow=["a", "b", "a"], plugin_in_process=False)
    )

    assert (mode, names) == ("host", ("a", "b"))


def test_host_metadata_keeps_governance_fields(tmp_path):
    async def run():
        hosted = await _start(["fixture"], _package(tmp_path))
        try:
            spec = next(item for item in hosted.specs if item.tool_id == "fixture.echo")
            return spec.risk_level, spec.requires_approval
        finally:
            await hosted.close()

    assert asyncio.run(run()) == ("L3", True)
