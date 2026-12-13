"""SLICE-395: the console CLI defaults to Vue and warns once for the legacy shell."""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent import cli, console
from adk_agent.console import build_console_app

_ENV_TO_CLEAR = (
    "ADK_APPROVAL_DIR",
    "ADK_BUILDER_KEYS",
    "ADK_SECRET_KEKS",
    "ADK_SECRET_KEKS_FILE",
    "APPROVAL_DATABASE_URL",
    "AUDIT_DATABASE_URL",
    "CONNECTOR_REQUEST_DATABASE_URL",
    "CREDENTIAL_DATABASE_URL",
    "QUOTA_URL",
    "RATE_LIMIT_URL",
    "ROLE_DATABASE_URL",
    "SESSION_URL",
    "USER_BINDING_DATABASE_URL",
)


@pytest.fixture
def clean_env(monkeypatch):
    """Keep ambient store/credential variables from changing the console wiring."""
    for name in _ENV_TO_CLEAR:
        monkeypatch.delenv(name, raising=False)


def _agents():
    return {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")}


def _run_console(monkeypatch, *extra: str) -> list[dict]:
    calls: list[dict] = []
    monkeypatch.setattr(cli, "_load_agents", lambda _path: {})
    monkeypatch.setattr(console, "run_console", lambda **kwargs: calls.append(kwargs))
    cli.main(["console", "--agents", "agents.py", "--allow-unauthenticated", *extra])
    return calls


def test_console_parser_defaults_to_vue():
    args = cli._build_parser().parse_args(["console", "--agents", "agents.py"])

    assert args.ui == "vue"


def test_console_parser_keeps_legacy_choice():
    args = cli._build_parser().parse_args(["console", "--agents", "agents.py", "--ui", "legacy"])

    assert args.ui == "legacy"


def test_console_legacy_ui_warns_on_startup(monkeypatch, capsys, clean_env):
    calls = _run_console(monkeypatch, "--ui", "legacy")
    err = capsys.readouterr().err

    assert calls[0]["ui"] == "legacy"
    assert "deprecated" in err.lower()
    assert "0.2.0" in err or "90 days" in err
    assert "--ui vue" in err
    assert "token" not in err.lower()


def test_console_vue_ui_emits_no_deprecation_warning(monkeypatch, capsys, clean_env):
    calls = _run_console(monkeypatch, "--ui", "vue")
    err = capsys.readouterr().err

    assert calls[0]["ui"] == "vue"
    assert "deprecated" not in err.lower()


def test_console_default_ui_emits_no_deprecation_warning(monkeypatch, capsys, clean_env):
    calls = _run_console(monkeypatch)
    err = capsys.readouterr().err

    assert calls[0]["ui"] == "vue"
    assert "deprecated" not in err.lower()


def test_vue_assets_missing_warns_loudly_and_falls_back(tmp_path, monkeypatch, caplog):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("legacy shell", encoding="utf-8")
    monkeypatch.setattr("adk_agent.console._WEB_DIST", dist)

    with caplog.at_level(logging.WARNING, logger="adk_agent.console"):
        app = build_console_app(_agents(), auth_token="secret", ui="vue")
        with TestClient(app) as client:
            page = client.get("/")

    assert "ADK Console · Vue" not in page.text
    message = " ".join(record.getMessage().lower() for record in caplog.records)
    assert "falling back" in message
    assert "deprecated" in message
    assert "0.2.0" in message or "90 days" in message
