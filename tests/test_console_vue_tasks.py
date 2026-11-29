"""SLICE-329: business overview to-dos and the my-tasks page (ADR-0051 slice 1)."""

from __future__ import annotations

from pathlib import Path

_WEB = Path(__file__).resolve().parents[1] / "web"


def _read(*parts: str) -> str:
    return _WEB.joinpath(*parts).read_text(encoding="utf-8")


def test_business_overview_builds_todo_from_existing_apis():
    src = _read("src", "views", "OverviewView.vue")

    assert "businessMode" in src
    assert '"/api/approvals"' in src
    assert '"/api/scenarios"' in src
    assert '"/api/runs?limit=50"' in src
    for token in ("待我审批", "未就绪场景", "最近失败"):
        assert token in src, token
    assert 'v-if="canApprove"' in src


def test_business_overview_survives_partial_failure():
    src = _read("src", "views", "OverviewView.vue")

    for token in ("approvalsError", "scenariosError", "runsError"):
        assert token in src, token
    for token in ("审批暂不可用", "场景暂不可用", "运行记录暂不可用"):
        assert token in src, token
    assert src.count("catch") >= 3


def test_tasks_view_maps_status_words():
    src = _read("src", "views", "TasksView.vue")

    for status in ("ok", "error", "denied", "pending", "running"):
        assert status in src, status
    for word in ("等待审批", "进行中", "已完成", "失败"):
        assert word in src, word
    assert "STATUS_WORDS" in src
    assert "run.subject === auth.principal?.subject" in src
    assert "!waiting.has(run.run_id)" in src
    assert 'v-if="runsError"' in src
    assert "runsError && approvalsError" not in src


def test_tasks_view_folds_technical_details():
    src = _read("src", "views", "TasksView.vue")

    assert "<details" in src
    assert "技术信息" in src
    assert "run_id" in src and "trace_id" in src


def test_business_area_has_overview_and_tasks():
    nav = _read("src", "nav.ts")
    app = _read("src", "App.vue")
    router = _read("src", "router", "index.ts")

    business = nav.split('area: "business"', 1)[1].split('area: "management"', 1)[0]
    assert 'to: "/"' in business
    assert 'to: "/tasks"' in business
    assert business.count('capabilities: ["runs.read"]') >= 2
    assert 'path: "/tasks"' in router
    assert "TasksView" in router
    assert 'to="/" class="nav-item"' in app
    assert 'to="/tasks" class="nav-item"' in app
    assert "我的任务" in app


def test_tasks_dist_built():
    assets = list((_WEB / "dist" / "assets").glob("*.js"))
    assert assets
    bundled = "\n".join(path.read_text(encoding="utf-8") for path in assets)
    assert "我的任务" in bundled
    assert "等待审批" in bundled
    assert "/tasks" in bundled
