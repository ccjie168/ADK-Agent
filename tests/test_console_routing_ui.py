"""SLICE-413: Vue check and update entries for intent routing (ADR-0066)."""

from __future__ import annotations

from pathlib import Path

_WEB = Path(__file__).resolve().parents[1] / "web"


def _read(*parts: str) -> str:
    return _WEB.joinpath(*parts).read_text(encoding="utf-8")


def test_semantics_view_has_bindings_replay_review_and_config_entries():
    src = _read("src", "views", "SemanticsView.vue")

    for token in (
        "/api/bindings",
        "/api/import/bindings",
        "/api/semantics/decide",
        "/api/routing/feedback",
        "/api/routing/suggestions",
        "/api/routing/suggestions/aggregate",
        "/api/routing/config",
        "semantics.write",
        "clarify_only",
        "capability_id",
        "required_capability",
        "model_alias",
        "selectorDraft",
        "markSelectorDirty",
    ):
        assert token in src, token


def test_import_view_supports_bindings_kind():
    src = _read("src", "views", "ImportView.vue")

    assert 'value="bindings"' in src
    assert "能力绑定" in src
    assert "/api/import/" in src
    assert "kind.value" in src


def test_chat_and_ask_ai_offer_feedback_and_selector_display():
    ask = _read("src", "views", "AskAiView.vue")
    for token in (
        "/api/routing/feedback",
        "clarify_choice",
        "user_correction",
        "negative_feedback",
        "selector",
        "model_alias",
        "selector_fallback",
        "resetFeedbackForm",
        "syncFeedbackKind",
        ":disabled=\"feedbackKind === 'negative_feedback'\"",
    ):
        assert token in ask, token

    chat = _read("src", "views", "ChatView.vue")
    for token in (
        "/api/routing/feedback",
        "clarify_choice",
        "user_correction",
        "negative_feedback",
        "console_chat",
        "resetFeedbackForm",
        "syncFeedbackKind",
        ":disabled=\"feedbackKind === 'negative_feedback'\"",
    ):
        assert token in chat, token
    assert chat.count("resetFeedbackForm()") >= 4
    error_branch = chat.split('event.name === "error"', 1)[1]
    assert "resetFeedbackForm();" in error_branch[:600]


def test_built_bundle_includes_routing_ui_entries():
    bundles = sorted((_WEB / "dist" / "assets").glob("index-*.js"))

    assert bundles, "web/dist/assets has no built JavaScript bundle"
    text = "\n".join(bundle.read_text(encoding="utf-8") for bundle in bundles)
    for token in (
        "/api/routing/config",
        "/api/routing/feedback",
        "/api/bindings",
        "/api/semantics/decide",
        "使用说明",
        "帮我查订单物流",
    ):
        assert token in text, token


def test_semantics_view_includes_inline_usage_guide():
    src = _read("src", "views", "SemanticsView.vue")

    for token in (
        "使用说明",
        "术语表 → 能力绑定 → 路由试算 → 对话/Ask AI 使用 → 反馈与建议人工审核 → 路由设置与评估",
        "REPLAY_EXAMPLES",
        "useReplayExample",
        "帮我查订单物流",
        "我要查订单和退款",
        "今天天气怎么样",
        "能力绑定 JSON 示例",
        "required_capability",
        "<details",
        "route-eval",
        "ops.read",
        "semantics.write",
        "人工接受",
        "agent_ref.id 与当前已加载的 Agent 名称一致",
    ):
        assert token in src, token
