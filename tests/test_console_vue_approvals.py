"""SLICE-242: the Vue SPA migrates the Approvals panel."""

from __future__ import annotations

from pathlib import Path

_WEB = Path(__file__).resolve().parents[1] / "web"


def _read(*parts: str) -> str:
    return (_WEB.joinpath(*parts)).read_text(encoding="utf-8")


def test_approvals_view_fetches_approvals():
    src = _read("src", "views", "ApprovalsView.vue")

    assert "/api/approvals" in src
    assert "approvals.read" in src


def test_approvals_route_uses_approvals_view():
    src = _read("src", "router", "index.ts")

    assert "ApprovalsView" in src
    assert 'path: "/approvals"' in src


def test_approvals_view_renders_columns():
    src = _read("src", "views", "ApprovalsView.vue")

    assert "step_id" in src
    assert "expires_at" in src


def test_approvals_view_has_four_line_summary():
    src = _read("src", "views", "ApprovalsView.vue")

    for token in ("谁发起", "要做什么", "为什么需要审批", "批准后会发生什么"):
        assert token in src, token
    assert "principal" in src


def test_approvals_view_requires_deny_reason():
    src = _read("src", "views", "ApprovalsView.vue")

    assert "拒绝必须填写原因" in src
    assert "reason.value.trim()" in src
    assert "decide(request, false)" in src


def test_approvals_details_fold_technical_info():
    src = _read("src", "views", "ApprovalsView.vue")

    assert "<details" in src
    assert "技术信息" in src
    assert "run_id" in src and "trace_id" in src


def test_approvals_cards_dist_built():
    assets = list((_WEB / "dist" / "assets").glob("*.js"))
    assert assets
    bundled = "\n".join(path.read_text(encoding="utf-8") for path in assets)
    for token in ("谁发起", "要做什么", "为什么需要审批", "批准后会发生什么", "拒绝必须填写原因"):
        assert token in bundled, token
