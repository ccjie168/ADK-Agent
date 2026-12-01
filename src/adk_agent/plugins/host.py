"""Child process entry for one plugin (ADR-0054). Protocol I/O only."""

from __future__ import annotations

import argparse
import asyncio
import importlib.metadata
import inspect
import json
import os
import sys
from collections.abc import Iterable, Sequence
from typing import Any, BinaryIO

from ..core.plugins import PLUGIN_GROUP, PluginFailure, validate_plugin
from ..sandbox.frames import FrameError, read_frame, write_frame
from ..sandbox.limits import apply_limits
from . import LoadedPlugins, plugin_tools

_ALLOWED_ENV = ("SYSTEMROOT", "TEMP", "TMP")

_DEFAULT_LIMITS = {
    "cpu_seconds": 3600,
    "memory_mb": 1024,
    "open_files": 256,
    "file_bytes": 8 * 1024 * 1024,
    "processes": 64,
}


def _serialize(spec: Any) -> dict[str, Any]:
    return {
        "tool_id": spec.tool_id,
        "data_classes": list(spec.data_classes),
        "requires_approval": spec.requires_approval,
        "egress": spec.egress,
        "write": spec.write,
        "idempotency_required": spec.idempotency_required,
        "risk_level": spec.risk_level,
        "delegation": spec.delegation,
    }


def load_plugin(
    entry_point: str, *, group: str = PLUGIN_GROUP, plugin_path: Sequence[str] = ()
) -> tuple[Any, list[Any]]:
    """Load one entry point and return its instance and floored tool specs."""
    for path in reversed(list(plugin_path)):
        if path not in sys.path:
            sys.path.insert(0, path)
    matches = [
        item for item in importlib.metadata.entry_points(group=group) if item.name == entry_point
    ]
    if not matches:
        raise PluginFailure(entry_point, "entry_point_not_found")
    if len(matches) > 1:
        raise PluginFailure(entry_point, "entry_point_ambiguous")
    try:
        candidate = matches[0].load()()
    except Exception as exc:  # noqa: BLE001  # only the type name leaves the host
        raise PluginFailure(entry_point, type(exc).__name__) from None
    plugin = validate_plugin(entry_point, candidate)
    loaded = LoadedPlugins(plugins=[plugin])
    tools = plugin_tools(loaded)
    if loaded.failures:
        raise loaded.failures[0]
    return plugin, tools


class _Host:
    def __init__(self, tools: Iterable[Any]) -> None:
        self.tools = {spec.tool_id: spec for spec in tools}

    async def reply(self, frame: Any) -> dict[str, Any] | None:
        if not isinstance(frame, dict):
            return {"type": "error", "kind": "invalid_frame"}
        kind = frame.get("type")
        if kind == "list_tools":
            return {"type": "tools", "tools": [_serialize(spec) for spec in self.tools.values()]}
        if kind == "shutdown":
            return None
        if kind != "invoke":
            return {"type": "error", "kind": "invalid_frame"}
        call_id = frame.get("call_id")
        tool_id = frame.get("tool_id")
        args = frame.get("args", {})
        if (
            not isinstance(call_id, str)
            or not isinstance(tool_id, str)
            or not isinstance(args, dict)
        ):
            return {
                "type": "error",
                "call_id": call_id if isinstance(call_id, str) else None,
                "kind": "invalid_frame",
            }
        spec = self.tools.get(tool_id)
        if spec is None:
            return {"type": "error", "call_id": call_id, "kind": "unknown_tool"}
        try:
            result = spec.handler(**args)
            if inspect.isawaitable(result):
                result = await result
        except Exception as exc:  # noqa: BLE001  # never leak exception text
            return {
                "type": "error",
                "call_id": call_id,
                "kind": "tool_error",
                "message": type(exc).__name__,
            }
        try:
            json.dumps(result)
        except (TypeError, ValueError):
            return {"type": "error", "call_id": call_id, "kind": "invalid_result"}
        return {"type": "result", "call_id": call_id, "result": result}


async def serve(plugin: Any, reader: BinaryIO, writer: BinaryIO) -> None:
    """Serve one already-loaded plugin over a pair of frame streams."""
    _, tools = _loaded_tools(plugin)
    await _serve_tools(tools, reader, writer)


def _loaded_tools(plugin: Any) -> tuple[Any, list[Any]]:
    loaded = LoadedPlugins(plugins=[plugin])
    tools = plugin_tools(loaded)
    if loaded.failures:
        raise loaded.failures[0]
    return plugin, tools


def _clear_env() -> None:
    kept = {name: os.environ[name] for name in _ALLOWED_ENV if name in os.environ}
    os.environ.clear()
    os.environ.update(kept)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="adk_agent.plugins.host")
    parser.add_argument("--entry-point", required=True)
    parser.add_argument("--group", default=PLUGIN_GROUP)
    parser.add_argument("--plugin-path", action="append", default=[])
    parser.add_argument("--cpu-seconds", type=int, default=_DEFAULT_LIMITS["cpu_seconds"])
    parser.add_argument("--memory-mb", type=int, default=_DEFAULT_LIMITS["memory_mb"])
    parser.add_argument("--open-files", type=int, default=_DEFAULT_LIMITS["open_files"])
    parser.add_argument("--file-bytes", type=int, default=_DEFAULT_LIMITS["file_bytes"])
    parser.add_argument("--processes", type=int, default=_DEFAULT_LIMITS["processes"])
    args = parser.parse_args(argv)

    protocol_in = sys.stdin.buffer
    protocol_out = sys.stdout.buffer
    protocol_out.flush()
    _clear_env()
    apply_limits(
        {
            "cpu_seconds": args.cpu_seconds,
            "memory_mb": args.memory_mb,
            "open_files": args.open_files,
            "file_bytes": args.file_bytes,
            "processes": args.processes,
        }
    )
    sys.stdout = sys.stderr

    try:
        plugin, tools = load_plugin(
            args.entry_point, group=args.group, plugin_path=args.plugin_path
        )
    except PluginFailure as failure:
        write_frame(
            protocol_out, {"type": "error", "kind": "load_failed", "message": failure.reason}
        )
        return 1
    try:
        asyncio.run(_serve_tools(tools, protocol_in, protocol_out))
    except FrameError:
        return 1
    return 0


async def _serve_tools(tools: list[Any], reader: BinaryIO, writer: BinaryIO) -> None:
    host = _Host(tools)
    while True:
        try:
            frame = read_frame(reader)
        except FrameError:
            return
        reply = await host.reply(frame)
        if reply is None:
            return
        try:
            write_frame(writer, reply)
        except FrameError:
            return


if __name__ == "__main__":  # pragma: no cover - process entry
    raise SystemExit(main())
