"""SLICE-393: a denied Windows Job assignment is fail-closed, not a crash."""

from __future__ import annotations

import asyncio
import os
import sys
from typing import Any

import pytest

from adk_agent.tools import cli_tools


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
        asyncio.run(
            cli_tools._run(
                argv,
                env=cli_tools._base_env(os.path.dirname(sys.executable)),
                timeout=5,
                max_output=65536,
            )
        )

    assert raised.value.error_code == "cli_unavailable"
    # The child is terminated with no job (the assignment is what failed), and it
    # has exited by the time the failure propagates: no orphan survives.
    [(process, job)] = terminated
    assert job is None
    assert process.returncode is not None
