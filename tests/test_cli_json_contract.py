"""SLICE-379: every CLI leaf supports --json with stable exit codes and envelopes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest

from adk_agent import cli


def _leaves(parser: argparse.ArgumentParser) -> list[argparse.ArgumentParser]:
    leaves: list[argparse.ArgumentParser] = []
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        for child in action.choices.values():
            if any(isinstance(item, argparse._SubParsersAction) for item in child._actions):
                leaves.extend(_leaves(child))
            else:
                leaves.append(child)
    return leaves


def test_every_cli_leaf_accepts_json():
    leaves = _leaves(cli._build_parser())

    assert len(leaves) >= 60
    missing = [
        leaf.prog for leaf in leaves if not any(item.dest == "json" for item in leaf._actions)
    ]
    assert missing == []


def test_json_usage_error_is_an_envelope(capsys):
    with pytest.raises(SystemExit) as raised:
        cli.main(["market", "verify", "--json"])

    assert raised.value.code == 2
    captured = capsys.readouterr()
    payload = json.loads(captured.err)
    assert payload["error"]["code"] == "cli_usage"
    assert payload["error"]["detail"]
    assert captured.out == ""


def test_json_business_failure_uses_the_existing_code(capsys, monkeypatch):
    monkeypatch.delenv("ADK_MARKET_KEYS", raising=False)
    with pytest.raises(SystemExit) as raised:
        cli.main(["market", "verify", "nope", "--json"])

    assert raised.value.code == 1
    captured = capsys.readouterr()
    payload = json.loads(captured.err)
    assert payload["error"]["code"] == "market_invalid"
    assert "--market-keys" in payload["error"]["detail"]
    assert captured.out == ""


def test_json_string_exit_is_normalised(capsys, monkeypatch):
    def boom(argv):
        raise SystemExit("boom")

    monkeypatch.setattr(cli, "_run_cli", boom)
    with pytest.raises(SystemExit) as raised:
        cli.main(["anything", "--json"])

    assert raised.value.code == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["error"]["code"] == "cli_failed"
    assert payload["error"]["detail"] == "boom"


def test_json_unexpected_exception_is_an_envelope(capsys, monkeypatch):
    def explode(argv):
        raise RuntimeError("disk gone")

    monkeypatch.setattr(cli, "_run_cli", explode)
    with pytest.raises(SystemExit) as raised:
        cli.main(["anything", "--json"])

    assert raised.value.code == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["error"]["code"] == "cli_failed"
    assert "RuntimeError: disk gone" in payload["error"]["detail"]


def test_json_exit_code_above_two_is_normalised(capsys, monkeypatch):
    def fail(argv):
        raise SystemExit(3)

    monkeypatch.setattr(cli, "_run_cli", fail)
    with pytest.raises(SystemExit) as raised:
        cli.main(["anything", "--json"])

    assert raised.value.code == 1
    assert json.loads(capsys.readouterr().err)["error"]["code"] == "cli_failed"


def test_json_success_outputs_one_document(capsys):
    cli.main(["plugins", "list", "--json"])

    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out) == {"plugins": [], "failures": []}


def test_json_new_reports_created_files(capsys, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    cli.main(["new", "demo_agent", "--json"])

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert payload["created"]
    assert all(Path(item).is_file() for item in payload["created"])
    assert captured.err == ""
