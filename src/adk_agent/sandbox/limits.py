"""POSIX resource limits shared by sandbox workers and plugin hosts (ADR-0024/0054)."""

from __future__ import annotations

import importlib
import os
from typing import Any, cast

_MIB = 1024 * 1024


def apply_limits(limits: dict[str, Any]) -> dict[str, int]:
    """Apply soft=hard rlimits; unsupported values are skipped, not raised."""
    if os.name != "posix":
        return {}
    resource = cast(Any, importlib.import_module("resource"))

    applied: dict[str, int] = {}

    def set_limit(kind: int, key: str, value: int, report: Any = int) -> None:
        try:
            resource.setrlimit(kind, (value, value))
            soft, _ = resource.getrlimit(kind)
        except (ValueError, OSError):
            return
        applied[key] = report(soft)

    cpu = limits.get("cpu_seconds")
    if isinstance(cpu, int) and cpu > 0:
        set_limit(resource.RLIMIT_CPU, "cpu_seconds", cpu)
    memory = limits.get("memory_mb")
    if isinstance(memory, int) and memory > 0:
        set_limit(
            resource.RLIMIT_AS,
            "memory_mb",
            memory * _MIB,
            lambda soft: soft // _MIB,
        )
    files = limits.get("open_files")
    if isinstance(files, int) and files > 0:
        set_limit(resource.RLIMIT_NOFILE, "open_files", files)
    size = limits.get("file_bytes")
    if isinstance(size, int) and size > 0:
        set_limit(resource.RLIMIT_FSIZE, "file_bytes", size)
    processes = limits.get("processes")
    if isinstance(processes, int) and processes > 0:
        set_limit(resource.RLIMIT_NPROC, "processes", processes)
    return applied
