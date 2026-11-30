"""SLICE-343: Playwright smoke against the demo (ADR-0053)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
CI = ROOT / ".github" / "workflows" / "ci.yml"


def test_playwright_dependency_is_declared():
    pkg = (WEB / "package.json").read_text(encoding="utf-8")

    assert '"@playwright/test"' in pkg


def test_playwright_config_points_at_the_demo():
    config = (WEB / "playwright.config.ts").read_text(encoding="utf-8")

    assert '"http://127.0.0.1:8080"' in config
    assert 'trace: "retain-on-failure"' in config
    assert "chromium" in config


def test_ci_runs_browser_smoke_against_the_demo():
    job = CI.read_text(encoding="utf-8").split("browser-smoke", 1)[1]

    assert "playwright install --with-deps chromium" in job
    assert "PYTHONPATH=src" in job, "the demo must import from src so _WEB_DIST stays in the repo"
    assert "python -m adk_agent demo" in job
    assert "http://127.0.0.1:8080/healthz" in job
    assert "npx playwright test" in job
    assert "upload-artifact" in job


def test_e2e_covers_the_main_paths():
    spec = (WEB / "e2e" / "smoke.spec.ts").read_text(encoding="utf-8")

    for marker in ("登录", "总览", "审批", "场景", "设置", "390", "approval-card", "试运行"):
        assert marker in spec, marker


def test_e2e_logs_in_with_the_demo_token():
    spec = (WEB / "e2e" / "smoke.spec.ts").read_text(encoding="utf-8")

    assert "demo-token" in spec
    assert "Bearer token" in spec
