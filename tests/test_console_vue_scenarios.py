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


def test_scenarios_view_has_three_step_wizard():
    src = _read("src", "views", "ScenariosView.vue")

    for token in ("开始使用", "1. 安装", "2. 填密钥", "3. 试运行", "保存密钥", "scenario-wizard"):
        assert token in src, token
    assert 'data-capability="registry.compose"' in src


def test_scenarios_view_calls_provision():
    src = _read("src", "views", "ScenariosView.vue")

    assert "/provision" in src
    assert "secret" in src
    assert 'type="password"' in src
    assert "await load()" in src


def test_scenarios_wizard_dist_built():
    assets = list((_WEB / "dist" / "assets").glob("*.js"))
    assert assets
    bundled = "\n".join(path.read_text(encoding="utf-8") for path in assets)
    assert "开始使用" in bundled
    assert "保存密钥" in bundled
    assert "/provision" in bundled


def test_scenarios_view_maps_error_codes():
    src = _read("src", "views", "ScenariosView.vue")

    for code in (
        "scenarios_not_configured",
        "scenario_not_found",
        "scenario_invalid",
        "scenario_conflict",
        "connector_conflict",
        "scenario_store_unavailable",
        "scenario_instantiate_failed",
        "invalid_connector",
        "credential_conflict",
        "credential_disabled",
        "secret_backend_unavailable",
        "credential_store_unavailable",
        "connector_not_found",
        "unsafe_tenant",
        "invalid_request",
    ):
        assert code in src, code
    assert "找不到这个场景" in src
    assert "humanError(data.error, response.status)" in src
    assert "${data.error ?? response.status}" not in src

    assets = list((_WEB / "dist" / "assets").glob("*.js"))
    assert assets
    bundled = "\n".join(path.read_text(encoding="utf-8") for path in assets)
    assert "找不到这个场景" in bundled
    assert "密钥库暂时不可用" in bundled
