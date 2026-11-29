"""SLICE-331: mobile bottom navigation and card tables (ADR-0051 slice 3)."""

from __future__ import annotations

from pathlib import Path

_WEB = Path(__file__).resolve().parents[1] / "web"


def _read(*parts: str) -> str:
    return _WEB.joinpath(*parts).read_text(encoding="utf-8")


def test_mobile_bottom_nav_has_four_items():
    app = _read("src", "App.vue")

    assert 'class="bottom-nav"' in app
    for label in ("总览", "我的任务", "审批", "更多"):
        assert label in app, label
    for route in ('to="/"', 'to="/tasks"', 'to="/approvals"'):
        assert route in app, route
    assert "navOpen = true" in app
    assert ':aria-expanded="navOpen"' in app
    assert 'aria-controls="console-nav"' in app


def test_mobile_breakpoint_turns_tables_into_cards():
    css = _read("src", "style.css")
    block = css.split("@media (max-width: 640px)", 1)[1]

    assert ".bottom-nav" in block
    assert "display: grid" in block
    assert ".table-wrap table" in block
    assert "min-width: 0" in block
    assert "display: block" in block
    assert "display: none" in block
    assert "min-width: 720px" not in block


def test_mobile_touch_targets():
    css = _read("src", "style.css")
    block = css.split("@media (max-width: 640px)", 1)[1]

    assert "button," in block
    assert "input," in block
    assert "min-height: 44px" in block
    assert "var(--card)" in block
    assert "z-index: 20" in block


def test_mobile_nav_dist_built():
    assets = list((_WEB / "dist" / "assets").glob("*.js"))
    assert assets
    bundled = "\n".join(path.read_text(encoding="utf-8") for path in assets)
    for token in ("bottom-nav", "我的任务", "更多"):
        assert token in bundled, token
