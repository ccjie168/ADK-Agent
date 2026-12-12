"""SLICE-307: the Vue console has a capability-aware command palette."""

from __future__ import annotations

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_WEB = _ROOT / "web"


def _read(*parts: str) -> str:
    return _WEB.joinpath(*parts).read_text(encoding="utf-8")


def _nav_routes() -> list[str]:
    return re.findall(r'to:\s*"(/[^"]*)"', _read("src", "nav.ts"))


def test_nav_source_is_shared():
    nav = _read("src", "nav.ts")
    app = _read("src", "App.vue")
    router = _read("src", "router", "index.ts")
    capabilities = _read("src", "api", "capabilities.ts")

    assert "NAV_GROUPS" in nav
    assert "CommandPalette" in app

    routes = set(_nav_routes())
    assert len(routes) >= 26
    for route in routes:
        if route == "/guide":
            assert "external: true" in nav
            continue
        assert f'path: "{route}"' in router, route
    for capability in re.findall(r'"([a-z]+\.[a-z]+)"', nav):
        assert f'"{capability}"' in capabilities, capability

    sidebar = set(re.findall(r'to="(/[^"]*)"', app.split("<template>", 1)[1]))
    assert sidebar == routes - {"/guide"}


def test_palette_filters_by_capability():
    palette = _read("src", "components", "CommandPalette.vue")

    assert "NAV_GROUPS" in palette
    assert "capabilities" in palette
    assert "hasCapability" in palette
    assert "external" in palette
    assert "v-html" not in palette
    assert "toLowerCase" in palette


def test_palette_keyboard_and_a11y():
    palette = _read("src", "components", "CommandPalette.vue")

    assert 'role="dialog"' in palette
    assert 'aria-modal="true"' in palette
    assert "aria-label" in palette
    assert "aria-activedescendant" in palette
    assert "ArrowDown" in palette
    assert "ArrowUp" in palette
    assert "Enter" in palette
    assert "Escape" in palette
    assert "nextTick" in palette
    assert "focus()" in palette
    assert "returnFocus" in palette
    assert "activeElement" in palette
    assert '"Tab"' in palette


def test_palette_shortcut_is_wired():
    app = _read("src", "App.vue")

    assert "CommandPalette" in app
    assert "paletteOpen" in app
    assert "ctrlKey" in app and "metaKey" in app
    assert '"k"' in app or "'k'" in app
    assert 'addEventListener("keydown"' in app
    assert 'removeEventListener("keydown"' in app


def test_palette_is_built():
    assets = "\n".join(
        path.read_text(encoding="utf-8", errors="ignore")
        for path in (_WEB / "dist" / "assets").glob("*.js")
    )

    assert "命令面板" in assets
    assert "跳转到页面" in assets


def test_guide_documents_the_palette():
    guide = (_ROOT / "docs" / "guides" / "console-ui.html").read_text(encoding="utf-8")

    assert "命令面板" in guide
    assert "Ctrl" in guide
    assert "⌘" in guide
    assert "Esc" in guide


def test_guide_covers_the_market_page():
    guide = (_ROOT / "docs" / "guides" / "console-ui.html").read_text(encoding="utf-8")

    assert 'data-route="/market"' in guide
    assert "生态市场" in guide
    assert "connectors.manage" in guide
    assert "--market-catalog" in guide
    assert "--market-keys" in guide
    assert "需在 CLI 安装" in guide


def test_app_ask_ai_pill_is_capability_gated():
    app = _read("src", "App.vue")

    assert 'class="ask-ai-pill"' in app
    assert "问 AI" in app
    index = app.index('class="ask-ai-pill"')
    window = app[max(0, index - 240) : index + 180]
    assert "auth.hasCapability('chat.run')" in window
    assert "/ask-ai" in window
    assert "快速搜索" in app
    assert "Ctrl K" in app


def test_palette_offers_ask_ai_fallback():
    palette = _read("src", "components", "CommandPalette.vue")

    assert "问 AI：" in palette
    assert "/ask-ai" in palette
    assert "query: { q:" in palette
    assert 'kind === "ask"' in palette
    assert "ArrowDown" in palette
    assert "ArrowUp" in palette
    assert "Enter" in palette


def test_palette_locks_background_scroll():
    palette = _read("src", "components", "CommandPalette.vue")

    assert "onBeforeUnmount" in palette
    assert "document.body.style.overflow" in palette
    assert '"hidden"' in palette


def test_ai_home_composer_routes_navigation_and_free_text():
    home = _read("src", "views", "OverviewView.vue")

    assert "问 AI" in home
    assert "ai-composer" in home
    assert "askText" in home
    assert "findNavItem" in home
    assert "visibleNavItems" in home
    assert '"/ask-ai"' in home
    assert "query: { q:" in home
    assert "ai-chip" in home
    assert "今天" in home
    # the existing metrics stay below the workspace
    assert "stat-card" in home
    assert "quick-action" in home


def test_ask_ai_view_prefills_from_query():
    src = _read("src", "views", "AskAiView.vue")
    script = src.split("</script>", 1)[0]

    assert "useRoute" in src
    assert "route.query.q" in src
    assert "nextTick" in src
    assert "focus()" in src
    # ?q= prefills only; asking is still an explicit click/Enter
    assert script.count("runAskAi(") == 1


def test_ai_entry_points_use_the_shared_nav_source():
    nav = _read("src", "nav.ts")
    palette = _read("src", "components", "CommandPalette.vue")
    home = _read("src", "views", "OverviewView.vue")

    assert "export function visibleNavItems" in nav
    assert "export function findNavItem" in nav
    assert 'from "../nav"' in palette
    assert 'from "../nav"' in home
    assert "NAV_GROUPS" in nav
    # the home workspace must not copy the navigation entries
    assert 'label: "总览"' not in home
    assert 'label: "场景"' not in home


def test_ask_ai_entry_points_share_chat_run():
    app = _read("src", "App.vue")
    view = _read("src", "views", "AskAiView.vue")
    nav = _read("src", "nav.ts")

    pill = app.index('class="ask-ai-pill"')
    assert "auth.hasCapability('chat.run')" in app[max(0, pill - 240) : pill + 180]

    sidebar = app.index('to="/ask-ai"')
    sidebar_window = app[max(0, sidebar - 160) : sidebar + 80]
    assert "auth.hasCapability('chat.run')" in sidebar_window
    assert "runs.read" not in sidebar_window

    run_group = app[app.index('<div class="nav-group-label">运行</div>') - 220 : sidebar]
    assert "auth.hasCapability('chat.run')" in run_group

    assert '!auth.hasCapability("chat.run")' in view
    assert "runs.read" not in view

    entry = re.search(r'\{\s*to:\s*"/ask-ai"[^}]*\}', nav)
    assert entry is not None
    assert '"chat.run"' in entry.group(0)
    assert '"runs.read"' not in entry.group(0)


def test_console_ai_entries_are_built():
    assets = "\n".join(
        path.read_text(encoding="utf-8", errors="ignore")
        for path in (_WEB / "dist" / "assets").glob("*.js")
    )

    assert "问 AI：" in assets
    assert "快速搜索" in assets
    assert "今天想做什么" in assets
