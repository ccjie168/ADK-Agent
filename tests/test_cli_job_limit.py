"""SLICE-393: Windows Job limit and POSIX process-tree termination."""

from __future__ import annotations

import asyncio
import os
import sys
import time
from typing import Any

import pytest

from adk_agent.tools import cli_tools


def _env() -> dict[str, str]:
    return cli_tools._base_env(os.path.dirname(sys.executable))


def test_posix_terminate_uses_os_killpg(monkeypatch: pytest.MonkeyPatch) -> None:
    """POSIX termination must call ``os.killpg``, not the nonexistent ``signal.killpg``.

    CPython exposes ``killpg`` on ``os``, never on ``signal``. A
    ``signal.killpg`` lookup is always ``None``, so the old code returned without
    signalling the process group. This lock simulates the POSIX branch on every
    platform so Windows hosts also guard the fix.
    """
    calls: list[tuple[int, int]] = []

    def fake_killpg(pid: int, sig: int) -> None:
        calls.append((pid, sig))

    monkeypatch.setattr(cli_tools, "_WINDOWS", False)
    monkeypatch.setattr(cli_tools.signal, "SIGKILL", 9, raising=False)
    monkeypatch.setattr(cli_tools.os, "killpg", fake_killpg, raising=False)

    class _Process:
        pid = 4321

    cli_tools._terminate(_Process(), None)

    assert calls == [(4321, 9)]


def test_job_assignment_failure_maps_to_cli_unavailable_and_cleans_child(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Bind failure for a CLI child surfaces as ``cli_unavailable``, child reaped.

    On Windows the gateway binds every CLI child to a Job Object so a timeout can
    kill the whole process tree. If the gateway itself runs inside a Job that
    disallows the assignment (IDE/CI sandboxes keep their children in a job), the
    assignment fails. The runner must terminate the already-spawned child, wait
    for it, and raise ``cli_unavailable``. It must not crash or leak an orphan.
    """

    def fail_assign(pid: int) -> Any:
        raise cli_tools.CliToolError("cli_unavailable", "cannot assign the job object")

    terminated: list[tuple[Any, Any]] = []
    real_terminate = cli_tools._terminate

    def spy_terminate(process: Any, job: Any) -> None:
        terminated.append((process, job))
        real_terminate(process, job)

    monkeypatch.setattr(cli_tools, "_assign_job", fail_assign)
    monkeypatch.setattr(cli_tools, "_terminate", spy_terminate)

    argv = [sys.executable, "-c", "import time; time.sleep(30)"]
    with pytest.raises(cli_tools.CliToolError) as raised:
        asyncio.run(cli_tools._run(argv, env=_env(), timeout=5, max_output=65536))

    assert raised.value.error_code == "cli_unavailable"
    # The child is terminated with no job (the assignment is what failed). A
    # second call is only acceptable if the first could not reap it.
    assert terminated, "the spawned child was never terminated"
    process, job = terminated[0]
    assert job is None
    assert all(recorded_job is None for _, recorded_job in terminated)
    assert process.returncode is not None


def test_timeout_kills_the_child_and_reaps_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 30s command with timeout=1 must be killed and reaped, not just reported.

    Raising ``cli_timeout`` while the child keeps running is the defect this
    guards: on POSIX the old ``signal.killpg`` lookup was ``None`` and did
    nothing, so the runner waited out its 5s reaping window twice and left the
    child alive. Here we require the timeout path to finish well under that
    window and the captured child to have a return code.
    """
    terminated: list[tuple[Any, Any]] = []
    real_terminate = cli_tools._terminate

    def spy_terminate(process: Any, job: Any) -> None:
        terminated.append((process, job))
        real_terminate(process, job)

    monkeypatch.setattr(cli_tools, "_terminate", spy_terminate)
    # Isolate the timeout path from the host's own Job policy: this test checks
    # that ``_terminate`` really kills the child, not how assignment behaves (the
    # Job test above covers that). Returning ``None`` matches POSIX.
    monkeypatch.setattr(cli_tools, "_assign_job", lambda pid: None)
    argv = [sys.executable, "-c", "import time; time.sleep(30)"]

    started = time.monotonic()
    with pytest.raises(cli_tools.CliToolError) as raised:
        asyncio.run(cli_tools._run(argv, env=_env(), timeout=1, max_output=65536))
    elapsed = time.monotonic() - started

    assert raised.value.error_code == "cli_timeout"
    assert elapsed < 5, f"timeout path took {elapsed:.1f}s; the child likely survived"
    assert terminated, "the timed-out child was never terminated"
    process = terminated[0][0]
    assert process.returncode is not None, "the timed-out child was not reaped"
