"""SLICE-325: the scenario runbook covers template-to-trial-run."""

from __future__ import annotations

from pathlib import Path

import pytest

from adk_agent.cli import main

_GUIDE = Path(__file__).resolve().parents[1] / "docs" / "guides" / "scenarios.md"


def _help(capsys, argv: list[str]) -> str:
    with pytest.raises(SystemExit) as exc:
        main([*argv, "--help"])
    assert exc.value.code == 0
    return capsys.readouterr().out


def test_guide_covers_the_full_walkthrough():
    text = _GUIDE.read_text(encoding="utf-8")

    for token in (
        "scenario list",
        "scenario instantiate",
        "connectors enable",
        "--auth-ref",
        "credentials register",
        "secret://",
        "scenario.instantiated",
        "待填密钥",
        "未登记",
        "--scenarios-dir",
        "/scenarios",
        "试运行",
        "查看记录",
        "--audit-file",
        "templates/scenarios",
    ):
        assert token in text, token


def test_guide_flags_exist_in_help(capsys):
    scenario_instantiate = _help(capsys, ["scenario", "instantiate"])
    for flag in (
        "--tenant",
        "--templates-dir",
        "--registry",
        "--artifact-dir",
        "--key",
        "--builder-key",
        "--connectors-dir",
        "--terminology-dir",
        "--scenarios-dir",
        "--audit-file",
    ):
        assert flag in scenario_instantiate, flag

    connectors_enable = _help(capsys, ["connectors", "enable"])
    for flag in ("--connectors-dir", "--id", "--auth-ref"):
        assert flag in connectors_enable, flag

    credentials_register = _help(capsys, ["credentials", "register"])
    for flag in ("--tenant", "--id", "--secret-ref", "--secret-stdin", "--credentials-dir"):
        assert flag in credentials_register, flag

    console = _help(capsys, ["console"])
    for flag in (
        "--scenarios-dir",
        "--scenarios-templates-dir",
        "--compose-key",
        "--compose-builder-key",
        "--audit-file",
    ):
        assert flag in console, flag


def test_guide_covers_the_demo(capsys):
    text = _GUIDE.read_text(encoding="utf-8")

    for token in ("五分钟演示", "adk-agent demo", "--no-serve", "--port", "127.0.0.1:8000"):
        assert token in text, token

    demo = _help(capsys, ["demo"])
    for flag in ("--dir", "--port", "--host", "--no-serve"):
        assert flag in demo, flag
