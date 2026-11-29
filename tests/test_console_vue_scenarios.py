"""SLICE-324: the Vue scenario business view (ADR-0048 slice 2)."""

from __future__ import annotations

from pathlib import Path

_WEB = Path(__file__).resolve().parents[1] / "web"


def _read(*parts: str) -> str:
    return _WEB.joinpath(*parts).read_text(encoding="utf-8")


def test_scenarios_view_fetches_and_gates():
    src = _read("src", "views", "ScenariosView.vue")

    assert "/api/scenarios" in src
    assert "runs.read" in src
    assert "registry.compose" in src
    assert 'data-capability="registry.compose"' in src
    assert "已就绪" in src and "待填密钥" in src and "未登记" in src


def test_scenarios_route_and_nav():
    router = _read("src", "router", "index.ts")
    nav = _read("src", "nav.ts")

    assert "ScenariosView" in router
    assert 'path: "/scenarios"' in router
    assert 'to: "/scenarios"' in nav
    assert '"runs.read"' in nav


def test_scenarios_view_run_links_to_chat():
    src = _read("src", "views", "ScenariosView.vue")

    assert 'path: "/chat"' in src
    assert "agent: item.agents[0]?.name" in src
    assert "text: item.examples[0]" in src


def test_scenarios_view_records_link_and_audit_filter():
    view = _read("src", "views", "ScenariosView.vue")
    audit = _read("src", "views", "AuditView.vue")

    assert 'path: "/audit"' in view
    assert "template: item.id" in view
    assert "route.query.template" in audit
    assert "event.template_id === template.value" in audit
    # The banner must not be a v-else-if branch that swallows the event list.
    assert 'v-if="!denied && !error && template"' in audit
    assert 'v-if="!denied && !error && visible.length > 0"' in audit
    assert 'v-else-if="template"' not in audit


def test_chat_view_reads_query_prefill():
    src = _read("src", "views", "ChatView.vue")

    assert "useRoute" in src
    assert "route.query.agent" in src
    assert "route.query.text" in src
    assert "message.value = wantedText" in src


def test_scenarios_dist_built():
    assets = list((_WEB / "dist" / "assets").glob("*.js"))
    assert assets
    bundled = "\n".join(path.read_text(encoding="utf-8") for path in assets)
    assert "一键安装" in bundled
    assert "/scenarios" in bundled
