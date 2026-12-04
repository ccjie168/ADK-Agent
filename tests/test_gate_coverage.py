"""NFR-009: the single gate must enforce the coverage threshold."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_gate():
    spec = importlib.util.spec_from_file_location("adk_check_gate", ROOT / "scripts" / "check.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_gate_enforces_coverage():
    gate = _load_gate()
    test_step = next(step for step in gate.FAST_STEPS if step[0] == "test")
    args = test_step[2]

    assert "--cov=adk_agent" in args
    assert gate.COVERAGE_MIN == 80
    assert f"--cov-fail-under={gate.COVERAGE_MIN}" in args
