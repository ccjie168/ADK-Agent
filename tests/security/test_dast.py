"""SLICE-335: nightly passive DAST baseline (ADR-0052 slice 4)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _workflow() -> str:
    return (ROOT / ".github" / "workflows" / "dast.yml").read_text(encoding="utf-8")


def test_zap_baseline_runs_nightly_against_the_demo():
    workflow = _workflow()

    assert "schedule:" in workflow
    assert "workflow_dispatch:" in workflow
    assert "python -m adk_agent demo" in workflow
    assert "http://127.0.0.1:8080/healthz" in workflow
    assert "zap-baseline.py" in workflow
    assert "--network host" in workflow
    assert "upload-artifact" in workflow
    assert "zap-report.html" in workflow


def test_zap_image_is_digest_pinned():
    workflow = _workflow()

    assert re.search(r"ghcr\.io/zaproxy/zaproxy:2\.16\.0@sha256:[0-9a-f]{64}", workflow)


def test_dast_is_passive_only():
    workflow = _workflow()

    assert "-I" in workflow
    assert "zap-full-scan" not in workflow
    assert "zap-api-scan" not in workflow
