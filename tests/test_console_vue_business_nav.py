"""SLICE-328: business/management navigation and the read-only business role."""

from __future__ import annotations

import re
from pathlib import Path

_WEB = Path(__file__).resolve().parents[1] / "web"
_BUSINESS_CAPABILITIES = {"chat.run", "runs.read", "sessions.read", "approvals.read", "audit.read"}


def _read(*parts: str) -> str:
    return _WEB.joinpath(*parts).read_text(encoding="utf-8")


def test_nav_has_business_and_management_areas():
    nav = _read("src", "nav.ts")
    app = _read("src", "App.vue")

    assert 'area: "business"' in nav
    assert 'area: "management"' in nav
    assert "业务" in nav
    assert "业务" in app and "管理" in app

    business = nav.split('area: "business"', 1)[1].split('area: "management"', 1)[0]
    for route in ("/scenarios", "/chat", "/approvals", "/audit"):
        assert f'"{route}"' in business, route
    capabilities = set(re.findall(r'"([a-z]+\.[a-z]+)"', business))
    assert capabilities
    assert capabilities <= _BUSINESS_CAPABILITIES

    management = nav.split('area: "management"', 1)[1]
    for route in ("/registry", "/tools", "/connectors", "/credentials", "/policy", "/roles"):
        assert f'"{route}"' in management, route


def test_sidebar_groups_have_no_orphan_conditions():
    app = _read("src", "App.vue")
    groups = re.findall(
        r'<div v-if="(?P<condition>[^"]*)" class="nav-group">'
        r'(?P<body>.*?)(?=<div (?:v-if="[^"]*" )?class="nav-group">|\n      </nav>)',
        app,
        re.DOTALL,
    )
    assert groups

    for condition, body in groups:
        outer = set(re.findall(r"auth\.hasCapability\('([^']+)'\)", condition))
        links = set(re.findall(r"auth\.hasCapability\('([^']+)'\)", body))
        assert outer <= links, f"group shown for {sorted(outer - links)} with no link"


def test_views_explain_required_capability():
    views = list((_WEB / "src" / "views").glob("*.vue"))
    assert len(views) >= 20

    for path in views:
        src = path.read_text(encoding="utf-8")
        if "无访问权限" in src:
            assert "向管理员申请" in src, path.name


def test_business_nav_dist_built():
    assets = list((_WEB / "dist" / "assets").glob("*.js"))
    assert assets
    bundled = "\n".join(path.read_text(encoding="utf-8") for path in assets)
    assert "业务" in bundled
    assert "管理" in bundled
    assert "向管理员申请" in bundled
