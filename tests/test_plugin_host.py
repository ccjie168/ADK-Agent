"""SLICE-344: one host process per plugin (ADR-0054)."""

from __future__ import annotations

import asyncio
import io
import json
import subprocess
import sys
from contextlib import suppress
from pathlib import Path

import pytest

from adk_agent.sandbox.frames import FrameError, read_frame, write_frame

PLUGIN_SOURCE = """\
import asyncio
import os


class Plugin:
    name = "fixture"
    api = 1

    def tools(self):
        return [
            ("echo", self.echo, "echo arguments"),
            ("add", self.add, "add two numbers"),
            ("where", self.where, "report cwd, env and rlimits"),
            ("sleepy", self.sleepy, "sleep"),
            ("broken", self.broken, "raise an exception"),
            ("bad", self.bad, "return a non-JSON value"),
        ]

    def echo(self, **kwargs):
        return {"echo": kwargs}

    async def add(self, a, b):
        return a + b

    def where(self):
        limits = {}
        if os.name == "posix":
            import resource

            limits = {
                "memory_mb": resource.getrlimit(resource.RLIMIT_AS)[0] // (1024 * 1024),
                "open_files": resource.getrlimit(resource.RLIMIT_NOFILE)[0],
                "processes": resource.getrlimit(resource.RLIMIT_NPROC)[0],
            }
        return {"cwd": os.getcwd(), "env": dict(os.environ), "limits": limits}

    async def sleepy(self, seconds=5):
        await asyncio.sleep(seconds)
        return "awake"

    def broken(self):
        raise RuntimeError("boom secret-value")

    def bad(self):
        return object()
"""


def _package(root: Path) -> Path:
    pkg = root / "fixture_pkg"
    pkg.mkdir()
    (pkg / "fixture_plugin.py").write_text(PLUGIN_SOURCE, encoding="utf-8")
    dist = pkg / "fixture_plugin-1.0.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: fixture-plugin\nVersion: 1.0.0\n",
        encoding="utf-8",
    )
    (dist / "entry_points.txt").write_text(
        "[adk_agent.plugins]\nfixture = fixture_plugin:Plugin\n",
        encoding="utf-8",
    )
    return pkg


def _plugin(pkg: Path):
    sys.path.insert(0, str(pkg))
    try:
        import importlib

        module = importlib.import_module("fixture_plugin")
        return module.Plugin()
    finally:
        sys.path.remove(str(pkg))
        sys.modules.pop("fixture_plugin", None)


def _frames(plugin, payloads: list[dict]) -> list[dict]:
    from adk_agent.plugins import host

    stdin = io.BytesIO()
    for payload in payloads:
        write_frame(stdin, payload)
    stdin.seek(0)
    stdout = io.BytesIO()
    asyncio.run(host.serve(plugin, stdin, stdout))
    stdout.seek(0)
    frames = []
    while True:
        try:
            frames.append(read_frame(stdout))
        except FrameError:
            break
    return frames


def test_plugin_package_keeps_exports():
    from adk_agent.plugins import LoadedPlugins, failure_event, load_plugins, plugin_tools

    assert callable(load_plugins)
    assert callable(plugin_tools)
    assert callable(failure_event)
    assert LoadedPlugins().plugins == []


def test_host_lists_tool_metadata(tmp_path):
    plugin = _plugin(_package(tmp_path))

    frames = _frames(plugin, [{"type": "list_tools"}])

    assert frames[0]["type"] == "tools"
    tools = {tool["tool_id"]: tool for tool in frames[0]["tools"]}
    assert set(tools) == {"echo", "add", "where", "sleepy", "broken", "bad"}
    assert tools["echo"]["risk_level"] == "L3"
    assert tools["echo"]["requires_approval"] is True


def test_host_invokes_sync_and_async_tools(tmp_path):
    plugin = _plugin(_package(tmp_path))

    frames = _frames(
        plugin,
        [
            {"type": "invoke", "call_id": "c1", "tool_id": "echo", "args": {"x": 1}},
            {"type": "invoke", "call_id": "c2", "tool_id": "add", "args": {"a": 2, "b": 3}},
        ],
    )

    assert frames[0] == {"type": "result", "call_id": "c1", "result": {"echo": {"x": 1}}}
    assert frames[1] == {"type": "result", "call_id": "c2", "result": 5}


def test_host_rejects_unknown_tool(tmp_path):
    plugin = _plugin(_package(tmp_path))

    frames = _frames(plugin, [{"type": "invoke", "call_id": "c1", "tool_id": "nope", "args": {}}])

    assert frames[0]["type"] == "error"
    assert frames[0]["kind"] == "unknown_tool"
    assert frames[0]["call_id"] == "c1"


def test_host_reports_invalid_result(tmp_path):
    plugin = _plugin(_package(tmp_path))

    frames = _frames(plugin, [{"type": "invoke", "call_id": "c1", "tool_id": "bad", "args": {}}])

    assert frames[0]["type"] == "error"
    assert frames[0]["kind"] == "invalid_result"


def test_host_maps_handler_errors_to_type_names(tmp_path):
    plugin = _plugin(_package(tmp_path))

    frames = _frames(plugin, [{"type": "invoke", "call_id": "c1", "tool_id": "broken", "args": {}}])

    assert frames[0]["kind"] == "tool_error"
    assert frames[0]["message"] == "RuntimeError"
    assert "secret-value" not in json.dumps(frames)


def test_host_rejects_unknown_frames(tmp_path):
    plugin = _plugin(_package(tmp_path))

    frames = _frames(plugin, [{"type": "nope"}])

    assert frames[0]["type"] == "error"
    assert frames[0]["kind"] == "invalid_frame"


def test_plugin_host_spawns_isolated_process(tmp_path):
    from adk_agent.plugins.client import PluginHost

    async def run():
        host = PluginHost("fixture", plugin_path=[str(_package(tmp_path))])
        await host.start()
        try:
            return await host.invoke("where", {}), host.workdir
        finally:
            await host.close()

    where, workdir = asyncio.run(run())

    assert Path(where["cwd"]).resolve() == Path(workdir).resolve()
    assert Path(where["cwd"]).resolve() != Path.cwd().resolve()
    if sys.platform != "win32":
        assert "PATH" not in where["env"]


def test_plugin_host_reports_load_failure(tmp_path):
    from adk_agent.plugins.client import PluginHost, PluginLoadFailed

    async def run():
        host = PluginHost("missing", plugin_path=[str(_package(tmp_path))])
        await host.start()

    with pytest.raises(PluginLoadFailed) as exc:
        asyncio.run(run())

    assert exc.value.reason == "entry_point_not_found"


def test_plugin_host_times_out_and_kills(tmp_path):
    from adk_agent.plugins.client import PluginHost, PluginHostCrashed

    async def run():
        host = PluginHost("fixture", plugin_path=[str(_package(tmp_path))], call_timeout=0.2)
        await host.start()
        try:
            with pytest.raises(PluginHostCrashed):
                await host.invoke("sleepy", {"seconds": 5})
            assert host.returncode is not None
            assert not host.workdir.exists()
        finally:
            await host.close()

    asyncio.run(run())


def test_stderr_text_tolerates_a_cancelled_task():
    from adk_agent.plugins.client import _stderr_text

    async def run():
        task = asyncio.ensure_future(asyncio.sleep(10))
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        return await _stderr_text(task)

    assert asyncio.run(run()) == ""


def test_plugin_host_shutdown(tmp_path):
    from adk_agent.plugins.client import PluginHost

    async def run():
        host = PluginHost("fixture", plugin_path=[str(_package(tmp_path))])
        await host.start()
        await host.close()
        return host.returncode

    assert asyncio.run(run()) is not None


@pytest.mark.skipif(sys.platform == "win32", reason="RLIMIT is POSIX-only")
def test_plugin_host_applies_posix_limits(tmp_path):
    from adk_agent.plugins.client import PluginHost

    async def run():
        host = PluginHost("fixture", plugin_path=[str(_package(tmp_path))])
        await host.start()
        try:
            return await host.invoke("where", {})
        finally:
            await host.close()

    limits = asyncio.run(run())["limits"]

    assert limits["memory_mb"] == 1024
    assert limits["open_files"] == 256
    assert limits["processes"] == 64


def test_plugin_host_keeps_plugin_code_out_of_the_parent(tmp_path):
    pkg = _package(tmp_path)
    script = tmp_path / "probe.py"
    script.write_text(
        "import asyncio, json, sys\n"
        "from adk_agent.plugins.client import PluginHost\n"
        "async def main():\n"
        "    host = PluginHost('fixture', plugin_path=[sys.argv[1]])\n"
        "    await host.start()\n"
        "    try:\n"
        "        await host.invoke('echo', {'x': 1})\n"
        "    finally:\n"
        "        await host.close()\n"
        "    print(json.dumps({'imported': 'fixture_plugin' in sys.modules}))\n"
        "asyncio.run(main())\n",
        encoding="utf-8",
    )

    completed = subprocess.run(
        [sys.executable, str(script), str(pkg)],
        capture_output=True,
        text=True,
        check=True,
    )

    assert json.loads(completed.stdout) == {"imported": False}
