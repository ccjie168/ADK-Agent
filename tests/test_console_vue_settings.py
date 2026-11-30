"""SLICE-342: /settings is a real page, not the migration placeholder."""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "web" / "src"


def _text(name: str) -> str:
    return (WEB / name).read_text(encoding="utf-8")


def test_settings_route_uses_the_settings_view():
    router = _text("router/index.ts")

    assert "SettingsView" in router
    assert '{ path: "/settings", name: "settings", component: SettingsView }' in router


def test_settings_page_offers_theme_choices():
    view = _text("views/SettingsView.vue")

    assert "外观" in view
    assert "浅色" in view
    assert "深色" in view
    assert "setTheme" in view


def test_settings_theme_state_is_shared_with_the_topbar():
    theme = _text("theme.ts")
    app = _text("App.vue")
    view = _text("views/SettingsView.vue")

    assert 'localStorage.setItem("adk_theme"' in app
    assert 'setAttribute("data-theme"' in app
    assert "provide(THEME_KEY" in app
    assert "inject(THEME_KEY)" in view
    assert "InjectionKey" in theme


def test_settings_page_shows_identity_and_capabilities():
    view = _text("views/SettingsView.vue")

    assert "useAuthStore" in view
    assert "principal" in view
    assert "capabilities" in view
    assert "租户" in view
    assert "角色" in view


def test_settings_page_shows_the_build_version():
    view = _text("views/SettingsView.vue")

    assert 'from "../../package.json"' in view
    assert "version" in view
    assert "关于" in view
