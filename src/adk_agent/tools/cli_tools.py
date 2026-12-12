"""Declarative CLI tool execution for ``serve-tool-gateway`` (ADR-0060)."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from ..core import AgentRef, AuditEvent, AuditSink, DataClass, Principal, RiskLevel
from ..core.market_cli import CliSubcommand, CliToolSpec, CliValueSpec
from ..secretstore import PrefixedEnvSecretProvider
from .registry import ToolOutcome, ToolSpec

_MAX_VALUE_CHARS = 256
_MAX_ARGV = 64
_MAX_ARG_CHARS = 512
_STDERR_CAP = 64 * 1024
_VERSION_TIMEOUT = 5
_WINDOWS = os.name == "nt"
_PACKAGE_ID = re.compile(r"^[a-z0-9][a-z0-9._-]*$")


class CliToolError(RuntimeError):
    error_code = "cli_unavailable"
    tool_kind: str | None = "cli"

    def __init__(
        self,
        code: str,
        detail: str = "",
        *,
        exit_code: int | None = None,
        truncated: bool | None = None,
    ) -> None:
        self.error_code = code
        self.exit_code = exit_code
        self.truncated = truncated
        super().__init__(detail or code)


class InstalledCliTool(BaseModel):
    """The ``<id>.json`` file written by ``market install --target cli``."""

    model_config = ConfigDict(extra="forbid")

    id: str
    version: str
    risk_level: RiskLevel
    data_classes: list[DataClass]
    network_hosts: list[str] = []
    spec: CliToolSpec


@dataclass
class _RunResult:
    exit_code: int
    stdout: bytes
    stderr: bytes
    truncated: bool


def _resolve_command(command: str, cli_path: str) -> Path:
    if os.path.isabs(command):
        candidate = Path(command)
        if not candidate.is_file():
            raise CliToolError("cli_unavailable", "command is not a file")
        _check_executable(candidate)
        return candidate.resolve()
    directories = [part for part in cli_path.split(os.pathsep) if part]
    if not directories:
        raise CliToolError("cli_unavailable", "--cli-path is required for bare commands")
    for directory in directories:
        candidate = Path(directory) / command
        if candidate.is_file():
            _check_executable(candidate)
            return candidate.resolve()
    raise CliToolError("cli_unavailable", "command is not in --cli-path")


def _check_executable(path: Path) -> None:
    if _WINDOWS:
        if path.suffix.lower() != ".exe":
            raise CliToolError("cli_unavailable", "only .exe commands are allowed on Windows")
        return
    if not os.access(path, os.X_OK):
        raise CliToolError("cli_unavailable", "command is not executable")


def _value_text(spec: CliValueSpec, value: Any, *, positional: bool = False) -> str:
    if isinstance(value, bool):
        if spec.type not in (None, "boolean"):
            raise CliToolError("cli_not_allowed", "boolean value in a non-boolean slot")
        text = "true" if value else "false"
    elif isinstance(value, int):
        if spec.type not in (None, "integer"):
            raise CliToolError("cli_not_allowed", "integer value in a non-integer slot")
        text = str(value)
    elif isinstance(value, str):
        if spec.type not in (None, "string"):
            raise CliToolError("cli_not_allowed", "string value in a non-string slot")
        text = value
    else:
        raise CliToolError("cli_not_allowed", "argument values must be scalar")
    if len(text) > _MAX_VALUE_CHARS:
        raise CliToolError("cli_not_allowed", "argument value is too long")
    if any(
        ord(char) < 0x20
        or ord(char) == 0x7F
        or 0xD800 <= ord(char) <= 0xDFFF
        or ord(char) in (0x2028, 0x2029)
        for char in text
    ):
        raise CliToolError("cli_not_allowed", "argument value contains a control character")
    if positional and text.startswith("-"):
        raise CliToolError("cli_not_allowed", "positional values must not look like flags")
    if spec.enum is not None and not any(
        type(item) is type(value) and item == value for item in spec.enum
    ):
        raise CliToolError("cli_not_allowed", "argument value is not in the enum")
    if spec.pattern is not None and re.fullmatch(spec.pattern, text) is None:
        raise CliToolError("cli_not_allowed", "argument value does not match the pattern")
    return text


def _argv_for(spec: CliToolSpec, subcommand: CliSubcommand, args: dict[str, Any]) -> list[str]:
    known = set(subcommand.args) | {flag.name for flag in subcommand.flags}
    unknown = set(args) - known
    if unknown:
        raise CliToolError("cli_not_allowed", "undeclared arguments")
    missing = set(subcommand.args) - set(args)
    if missing:
        raise CliToolError("cli_not_allowed", "missing declared arguments")
    argv = [subcommand.name]
    for name, value_spec in subcommand.args.items():
        argv.append(_value_text(value_spec, args[name], positional=True))
    for flag in subcommand.flags:
        if flag.name not in args:
            continue
        value = args[flag.name]
        if isinstance(value, bool) and value and flag.value.type in (None, "boolean"):
            argv.append(flag.name)
            continue
        if isinstance(value, bool) and not value:
            continue
        argv.extend([flag.name, _value_text(flag.value, value)])
    if len(argv) + 1 > _MAX_ARGV:
        raise CliToolError("cli_not_allowed", "too many argv entries")
    if any(len(item) > _MAX_ARG_CHARS for item in argv):
        raise CliToolError("cli_not_allowed", "argument is too long")
    return argv


def _base_env(cli_path: str) -> dict[str, str]:
    env: dict[str, str] = {}
    if _WINDOWS:
        for name in ("SYSTEMROOT", "TEMP", "TMP"):
            value = os.environ.get(name)
            if value:
                env[name] = value
    env["PATH"] = cli_path
    return env


async def _read_limited(stream: Any, cap: int, on_limit: Any) -> tuple[bytes, bool]:
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = await stream.read(65536)
        if not chunk:
            break
        if size + len(chunk) > cap:
            chunks.append(chunk[: cap - size])
            await on_limit()
            return b"".join(chunks), True
        chunks.append(chunk)
        size += len(chunk)
    return b"".join(chunks), False


def _terminate(process: Any, job: Any) -> None:
    if _WINDOWS:
        if job is not None:
            _kill_job(job)
        with contextlib.suppress(Exception):
            process.kill()
        return
    killpg = getattr(signal, "killpg", None)
    sigkill = getattr(signal, "SIGKILL", None)
    if killpg is None or sigkill is None:  # pragma: no cover - POSIX only
        return
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        killpg(process.pid, sigkill)


def _kernel32() -> Any:
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    return kernel32


def _assign_job(pid: int) -> Any:
    if not _WINDOWS:
        return None
    import ctypes
    from ctypes import wintypes

    class _Limits(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IoCounters(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _Extended(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _Limits),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = _kernel32()
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise CliToolError("cli_unavailable", "cannot create a job object")
    info = _Extended()
    info.BasicLimitInformation.LimitFlags = 0x2000
    if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        kernel32.CloseHandle(job)
        raise CliToolError("cli_unavailable", "cannot configure the job object")
    handle = kernel32.OpenProcess(0x0100 | 0x0200, False, pid)
    if not handle:
        kernel32.CloseHandle(job)
        raise CliToolError("cli_unavailable", "cannot open the child process")
    if not kernel32.AssignProcessToJobObject(job, handle):
        kernel32.CloseHandle(handle)
        kernel32.CloseHandle(job)
        raise CliToolError("cli_unavailable", "cannot assign the job object")
    kernel32.CloseHandle(handle)
    return job


def _kill_job(job: Any) -> None:
    if not _WINDOWS:
        return
    kernel32 = _kernel32()
    with contextlib.suppress(Exception):
        kernel32.TerminateJobObject(job, 1)


def _close_job(job: Any) -> None:
    if not _WINDOWS:
        return
    kernel32 = _kernel32()
    with contextlib.suppress(Exception):
        kernel32.TerminateJobObject(job, 1)
        kernel32.CloseHandle(job)


async def _run(
    argv: list[str],
    *,
    env: dict[str, str],
    timeout: int,
    max_output: int,
) -> _RunResult:
    workdir = tempfile.mkdtemp(prefix="adk-cli-")
    process = None
    job = None
    try:
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                cwd=workdir,
                start_new_session=not _WINDOWS,
            )
        except OSError:
            raise CliToolError("cli_unavailable", "command could not be started") from None
        try:
            job = _assign_job(process.pid)
        except CliToolError:
            _terminate(process, None)
            with contextlib.suppress(Exception):
                await asyncio.wait_for(process.wait(), 5)
            raise

        async def limit() -> None:
            _terminate(process, job)

        stdout_task = asyncio.create_task(_read_limited(process.stdout, max_output, limit))
        stderr_task = asyncio.create_task(_read_limited(process.stderr, _STDERR_CAP, limit))
        try:
            await asyncio.wait_for(process.wait(), timeout)
        except asyncio.TimeoutError:
            _terminate(process, job)
            with contextlib.suppress(Exception):
                await asyncio.wait_for(process.wait(), 5)
            stdout_task.cancel()
            stderr_task.cancel()
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
            raise CliToolError("cli_timeout", "command timed out") from None
        try:
            (stdout, stdout_truncated), (stderr, stderr_truncated) = await asyncio.wait_for(
                asyncio.gather(stdout_task, stderr_task), 5
            )
        except asyncio.TimeoutError:
            _terminate(process, job)
            stdout_task.cancel()
            stderr_task.cancel()
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
            raise CliToolError("cli_output_limit", "output pipes did not close") from None
        if stdout_truncated or stderr_truncated:
            raise CliToolError("cli_output_limit", "output limit exceeded", truncated=True)
        code = process.returncode or 0
        if code < 0:
            code = min(255, 128 + abs(code))
        if code > 255:
            code = 255
        return _RunResult(code, stdout, stderr, False)
    finally:
        if process is not None and process.returncode is None:
            _terminate(process, job)
            with contextlib.suppress(Exception):
                await asyncio.wait_for(process.wait(), 5)
        if job is not None:
            _close_job(job)
        shutil.rmtree(workdir, ignore_errors=True)


class CliExecutor:
    def __init__(
        self,
        installed: InstalledCliTool,
        *,
        cli_path: str,
        secrets: Any | None = None,
        version_check: bool = True,
        audit: AuditSink | None = None,
    ) -> None:
        self.installed = installed
        self.spec = installed.spec
        self.cli_path = cli_path
        self.secrets = secrets or PrefixedEnvSecretProvider()
        self.audit = audit
        self.command = _resolve_command(self.spec.command, cli_path)
        if version_check:
            self._version_checked = False
        else:
            self._version_checked = True

    async def _env(self) -> dict[str, str]:
        env = _base_env(self.cli_path)
        for name, reference in self.spec.env.items():
            try:
                env[name] = await self.secrets.resolve(reference)
            except Exception:
                raise CliToolError("cli_unavailable", "secret is unavailable") from None
        return env

    async def enable(self) -> None:
        if self._version_checked:
            return
        try:
            result = await _run(
                [str(self.command), "--version"],
                env=await self._env(),
                timeout=_VERSION_TIMEOUT,
                max_output=_STDERR_CAP,
            )
        except CliToolError as exc:
            await self._audit_version(exc.error_code, exc.exit_code)
            raise
        await self._audit_version(
            None if result.exit_code == 0 else "cli_unavailable", result.exit_code
        )
        if result.exit_code != 0:
            raise CliToolError(
                "cli_unavailable", "version check failed", exit_code=result.exit_code
            )
        self._version_checked = True

    async def _audit_version(self, error_code: str | None, exit_code: int | None) -> None:
        if self.audit is None:
            return
        await self.audit.emit(
            AuditEvent(
                event_id=uuid.uuid4().hex,
                run_id=uuid.uuid4().hex,
                trace_id=uuid.uuid4().hex,
                tenant="local",
                principal=Principal(tenant="local", subject="cli-gateway", kind="service"),
                agent_ref=AgentRef(
                    id=self.installed.id,
                    version=self.installed.version,
                    digest="sha256:" + hashlib.sha256(self.installed.id.encode()).hexdigest(),
                ),
                action="cli.version_check",
                target=f"{self.installed.id}",
                status="ok" if error_code is None else "error",
                error_code=error_code,
                tool_kind="cli",
                exit_code=exit_code,
                timestamp=datetime.now(timezone.utc),
            )
        )

    async def invoke(self, subcommand: CliSubcommand, args: dict[str, Any]) -> ToolOutcome:
        argv = [str(self.command), *_argv_for(self.spec, subcommand, args)]
        env = await self._env()
        result = await _run(
            argv,
            env=env,
            timeout=self.spec.timeout_seconds,
            max_output=self.spec.max_output_bytes,
        )
        if result.exit_code != 0:
            raise CliToolError("cli_failed", "command failed", exit_code=result.exit_code)
        text = result.stdout.decode("utf-8", errors="replace")
        if self.spec.output == "json":
            try:
                output: Any = json.loads(text)
            except ValueError:
                raise CliToolError("cli_output_invalid", "stdout is not JSON") from None
        else:
            output = text
        return ToolOutcome(
            output=output, tool_kind="cli", exit_code=result.exit_code, truncated=False
        )


def _load_file(path: Path) -> InstalledCliTool:
    try:
        return InstalledCliTool.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise CliToolError("cli_unavailable", f"{path.name} is not a valid cli tool") from None


def _check_package_id(package_id: str) -> None:
    segments = package_id.split(".")
    if (
        not _PACKAGE_ID.fullmatch(package_id)
        or len(segments) < 3
        or any(not segment for segment in segments)
        or ".." in package_id
    ):
        raise CliToolError("cli_unavailable", "invalid cli package id")


async def load_cli_tools(
    directory: str | Path,
    *,
    enabled: list[str],
    cli_path: str,
    secrets: Any | None = None,
    version_check: bool = True,
    audit: AuditSink | None = None,
) -> list[ToolSpec]:
    root = Path(directory)
    if not root.is_dir():
        raise CliToolError("cli_unavailable", "--cli-tools-dir is not a directory")
    root_resolved = root.resolve()
    wanted = set(enabled)
    installed: dict[str, InstalledCliTool] = {}
    for package_id in sorted(wanted):
        _check_package_id(package_id)
        path = root / f"{package_id}.json"
        if not path.is_file():
            raise CliToolError("cli_unavailable", "enabled cli package is not installed")
        if not path.resolve().is_relative_to(root_resolved):
            raise CliToolError("cli_unavailable", f"{path.name} escapes the tools directory")
        package = _load_file(path)
        if package.id != package_id:
            raise CliToolError("cli_unavailable", f"{path.name} does not match its id")
        installed[package_id] = package
    specs: list[ToolSpec] = []
    for package_id in sorted(wanted):
        executor = CliExecutor(
            installed[package_id],
            cli_path=cli_path,
            secrets=secrets,
            version_check=version_check,
            audit=audit,
        )
        await executor.enable()
        package = installed[package_id]
        for subcommand in package.spec.subcommands:
            specs.append(
                ToolSpec(
                    tool_id=f"{package.id}.{subcommand.name}",
                    handler=_handler(executor, subcommand),
                    data_classes=tuple(package.data_classes),
                    risk_level=package.risk_level,
                    egress="third_party" if _networked(package) else "none",
                    write=False,
                )
            )
    return specs


def _networked(package: InstalledCliTool) -> bool:
    return bool(package.network_hosts)


def _handler(executor: CliExecutor, subcommand: CliSubcommand) -> Any:
    async def call(**kwargs: Any) -> ToolOutcome:
        return await executor.invoke(subcommand, kwargs)

    return call


__all__ = ["CliExecutor", "CliToolError", "InstalledCliTool", "load_cli_tools"]
