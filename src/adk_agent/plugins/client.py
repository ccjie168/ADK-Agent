"""Parent side of the plugin host protocol (ADR-0054)."""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
import sys
import tempfile
import uuid
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any, NoReturn

from ..core.plugins import PLUGIN_GROUP
from ..sandbox.frames import FrameError, read_frame_async, write_frame_async

_MAX_STDERR = 8192
_EXIT_GRACE = 3.0
_ALLOWED_ENV = ("SYSTEMROOT", "TEMP", "TMP")


class PluginHostError(Exception):
    """The host process could not be started or failed to answer."""


class PluginHostCrashed(PluginHostError):
    """The host timed out, crashed, or sent a malformed frame."""


class PluginLoadFailed(PluginHostError):
    """The host could not load its entry point; ``reason`` is a fixed code."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class PluginToolError(PluginHostError):
    """A host answered an invoke with a structured error frame."""

    def __init__(self, kind: str, message: str = "") -> None:
        super().__init__(f"{kind}: {message}" if message else kind)
        self.kind = kind
        self.message = message


async def _read_stderr(stream: asyncio.StreamReader | None) -> str:
    if stream is None:
        return ""
    kept = bytearray()
    while True:
        chunk = await stream.read(4096)
        if not chunk:
            break
        if len(kept) < _MAX_STDERR:
            kept.extend(chunk[: _MAX_STDERR - len(kept)])
    return kept.decode("utf-8", "replace")


def _kill(proc: asyncio.subprocess.Process) -> None:
    if os.name == "posix":
        killpg = getattr(os, "killpg", None)
        sigkill = getattr(signal, "SIGKILL", None)
        if killpg is not None and sigkill is not None:
            with suppress(ProcessLookupError, PermissionError):
                killpg(proc.pid, sigkill)
    if proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.kill()


async def _stderr_text(task: asyncio.Task[str] | None) -> str:
    """Collect stderr with a bound so a grandchild cannot hold the pipe forever."""
    if task is None or task.cancelled():
        return ""
    if task.done():
        try:
            return task.result()
        except Exception:  # noqa: BLE001  # diagnostics only
            return ""
    try:
        return await asyncio.wait_for(task, timeout=_EXIT_GRACE)
    except asyncio.TimeoutError:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        return ""


class PluginHost:
    """One long-lived host process for one plugin entry point."""

    def __init__(
        self,
        entry_point: str,
        *,
        group: str = PLUGIN_GROUP,
        plugin_path: Sequence[str] = (),
        call_timeout: float = 30.0,
        start_timeout: float = 30.0,
        cpu_seconds: int = 3600,
        memory_mb: int = 1024,
        open_files: int = 256,
        file_bytes: int = 8 * 1024 * 1024,
        processes: int = 64,
    ) -> None:
        self.entry_point = entry_point
        self.group = group
        self.plugin_path = tuple(plugin_path)
        self.call_timeout = call_timeout
        self.start_timeout = start_timeout
        self.limits = {
            "cpu_seconds": cpu_seconds,
            "memory_mb": memory_mb,
            "open_files": open_files,
            "file_bytes": file_bytes,
            "processes": processes,
        }
        self.workdir = Path(tempfile.mkdtemp(prefix="adk-plugin-host-"))
        self._proc: asyncio.subprocess.Process | None = None
        self._stderr = ""
        self._stderr_task: asyncio.Task[str] | None = None
        self._stderr_read = False
        self._lock = asyncio.Lock()
        self._closed = False
        self._tools: list[dict[str, Any]] = []

    @property
    def returncode(self) -> int | None:
        return None if self._proc is None else self._proc.returncode

    def _env(self) -> dict[str, str]:
        if os.name != "nt":
            return {}
        return {name: os.environ[name] for name in _ALLOWED_ENV if name in os.environ}

    def _argv(self) -> list[str]:
        argv = [
            sys.executable,
            "-I",
            "-m",
            "adk_agent.plugins.host",
            "--entry-point",
            self.entry_point,
            "--group",
            self.group,
        ]
        for path in self.plugin_path:
            argv.extend(["--plugin-path", str(path)])
        for name, value in self.limits.items():
            argv.extend([f"--{name.replace('_', '-')}", str(value)])
        return argv

    async def start(self) -> list[dict[str, Any]]:
        """Spawn the host and fetch its tool metadata."""
        options: dict[str, Any] = {}
        if os.name == "posix":
            options["start_new_session"] = True
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *self._argv(),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=self._env(),
                cwd=self.workdir,
                **options,
            )
        except BaseException:
            shutil.rmtree(self.workdir, ignore_errors=True)
            raise
        self._stderr_task = asyncio.create_task(_read_stderr(self._proc.stderr))
        frame = await self._exchange({"type": "list_tools"}, self.start_timeout)
        if frame.get("type") == "error":
            reason = str(frame.get("message") or frame.get("kind") or "load_failed")
            await self.close()
            raise PluginLoadFailed(reason)
        if frame.get("type") != "tools" or not isinstance(frame.get("tools"), list):
            await self._crash("host sent an invalid tools frame")
        self._tools = frame["tools"]
        return self._tools

    async def list_tools(self) -> list[dict[str, Any]]:
        return list(self._tools)

    async def invoke(self, tool_id: str, args: dict[str, Any]) -> Any:
        call_id = uuid.uuid4().hex
        frame = await self._exchange(
            {"type": "invoke", "call_id": call_id, "tool_id": tool_id, "args": args},
            self.call_timeout,
        )
        if frame.get("call_id") != call_id:
            await self._crash("host answered a different call id")
        if frame.get("type") == "result":
            return frame.get("result")
        if frame.get("type") == "error":
            raise PluginToolError(
                str(frame.get("kind") or "tool_error"), str(frame.get("message") or "")
            )
        await self._crash("host sent an invalid invoke frame")
        raise AssertionError("unreachable")  # pragma: no cover

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        proc = self._proc
        if proc is not None and proc.returncode is None:
            try:
                if proc.stdin is not None:
                    await asyncio.wait_for(write_frame_async(proc.stdin, {"type": "shutdown"}), 1.0)
                await asyncio.wait_for(proc.wait(), _EXIT_GRACE)
            except (asyncio.TimeoutError, BrokenPipeError, ConnectionResetError):
                _kill(proc)
                await self._reap(proc)
        await self._collect_stderr()
        shutil.rmtree(self.workdir, ignore_errors=True)

    async def __aenter__(self) -> PluginHost:
        await self.start()
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.close()

    async def _exchange(self, payload: dict[str, Any], timeout: float) -> dict[str, Any]:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.stdout is None:
            raise PluginHostCrashed("host is not running")
        async with self._lock:
            try:
                await asyncio.wait_for(write_frame_async(proc.stdin, payload), timeout)
                frame = await asyncio.wait_for(read_frame_async(proc.stdout), timeout)
            except asyncio.TimeoutError:
                await self._crash("host timed out")
            except (BrokenPipeError, ConnectionResetError) as exc:
                await self._crash(f"host exited before answering: {type(exc).__name__}")
            except FrameError as exc:
                await self._crash(str(exc))
            if not isinstance(frame, dict):
                await self._crash("host sent a frame that is not an object")
            return frame
        raise AssertionError("unreachable")  # pragma: no cover

    async def _crash(self, message: str) -> NoReturn:
        proc = self._proc
        if proc is not None:
            _kill(proc)
            await self._reap(proc)
        shutil.rmtree(self.workdir, ignore_errors=True)
        detail = f"{message} ({self._stderr.strip()[:200]})" if self._stderr.strip() else message
        raise PluginHostCrashed(detail)

    async def _reap(self, proc: asyncio.subprocess.Process) -> None:
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(proc.wait(), _EXIT_GRACE)
        await self._collect_stderr()

    async def _collect_stderr(self) -> None:
        if self._stderr_read:
            return
        self._stderr_read = True
        self._stderr = await _stderr_text(self._stderr_task)
