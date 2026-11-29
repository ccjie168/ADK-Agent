"""SLICE-335: nightly passive DAST baseline (ADR-0052 slice 4)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "dast.yml"
RULES = ROOT / ".github" / "zap-rules.conf"
ZAP_STEP = "ZAP baseline (passive only)"


def _workflow() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def _step(workflow: str, marker: str) -> str:
    """Return one YAML list item, from its marker line to the next sibling item."""
    lines = workflow.splitlines()
    for index, line in enumerate(lines):
        if marker not in line or not line.lstrip().startswith("- "):
            continue
        indent = len(line) - len(line.lstrip())
        block = [line]
        for following in lines[index + 1 :]:
            stripped = following.lstrip()
            if stripped.startswith("- ") and len(following) - len(stripped) == indent:
                break
            block.append(following)
        return "\n".join(block)
    raise AssertionError(f"step containing {marker!r} not found")


def _rule_lines() -> list[str]:
    lines = RULES.read_text(encoding="utf-8").splitlines()
    return [line for line in lines if line.strip() and not line.lstrip().startswith("#")]


def test_zap_baseline_runs_nightly_against_the_demo():
    workflow = _workflow()

    assert re.search(r"^on:\s*$", workflow, re.M)
    assert re.search(r'^\s+- cron: "0 3 \* \* 1"\s*$', workflow, re.M)
    assert re.search(r"^\s+workflow_dispatch:\s*$", workflow, re.M)

    demo = _step(workflow, "- name: Start the demo console")
    assert "python -m adk_agent demo" in demo
    assert re.search(r"--port (\d+)", demo)

    zap = _step(workflow, "- name: ZAP baseline (passive only)")
    assert "zap-baseline.py" in zap
    assert re.search(r"-t http://127\.0\.0\.1:\d+", zap)

    artifact = _step(workflow, "uses: actions/upload-artifact")
    assert "if: always()" in artifact
    assert "zap-report.html" in artifact


def test_zap_targets_the_demo_readiness_port():
    workflow = _workflow()

    demo = _step(workflow, "- name: Start the demo console")
    port = re.search(r"--port (\d+)", demo)
    assert port, "demo step must bind an explicit port"
    assert f"http://127.0.0.1:{port.group(1)}/healthz" in demo

    zap = _step(workflow, "- name: ZAP baseline (passive only)")
    targets = re.findall(r"-t (http://[^\s]+)", zap)
    assert targets == [f"http://127.0.0.1:{port.group(1)}"], targets


def test_zap_step_runs_as_root_and_writes_the_report():
    zap = _step(_workflow(), f"- name: {ZAP_STEP}")

    assert zap.count("docker run") == 1
    assert "--network host" in zap
    assert "--user root" in zap
    assert '-v "$PWD:/zap/wrk"' in zap
    assert "-r zap-report.html" in zap


def test_zap_image_is_digest_pinned():
    workflow = _workflow()

    images = re.findall(r"ghcr\.io/zaproxy/zaproxy:[^\s\\]+", workflow)
    assert len(images) == 1
    assert re.fullmatch(r"ghcr\.io/zaproxy/zaproxy:2\.16\.0@sha256:[0-9a-f]{64}", images[0])


def test_dast_is_passive_only():
    workflow = _workflow()
    zap = _step(workflow, f"- name: {ZAP_STEP}")

    assert "-I" in zap
    assert "zap-full-scan" not in workflow
    assert "zap-api-scan" not in workflow


def test_zap_rules_block_deterministic_findings():
    workflow = _workflow()
    zap = _step(workflow, f"- name: {ZAP_STEP}")

    assert "-c /zap/wrk/.github/zap-rules.conf" in zap

    rule_lines = _rule_lines()
    assert rule_lines, "rules file must declare at least one rule"
    ids = set()
    levels = set()
    for line in rule_lines:
        fields = line.split("\t")
        assert len(fields) >= 3, f"ZAP needs id <TAB> level <TAB> message: {line!r}"
        assert fields[1] in {"FAIL", "WARN", "INFO", "IGNORE"}, line
        ids.add(fields[0])
        levels.add(fields[1])
    assert "FAIL" in levels
    assert {"90022", "90033"} <= ids
