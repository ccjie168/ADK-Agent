"""SLICE-396: the end-to-end P13 check runs the default Vue shell, not legacy."""

from __future__ import annotations

from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prove_it_works.py"


def _p13_body() -> str:
    text = _SCRIPT.read_text(encoding="utf-8")
    start = text.index("def check_console_ui")
    end = text.index("\ndef check_model_switch", start)
    return text[start:end]


def test_prove_p13_uses_the_default_vue_shell():
    body = _p13_body()

    assert '"--ui"' not in body
    assert "ADK Console · Vue" in body
    assert '<div id="app"></div>' in body
    assert "/assets/" in body
    assert "/api/live" in body
    for endpoint in (
        "/api/overview",
        "/api/quota",
        "/api/rag",
        "/api/semantics",
        "/api/model-config",
        "/api/audit",
    ):
        assert endpoint in body, endpoint
