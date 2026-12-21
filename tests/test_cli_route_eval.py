"""SLICE-407: route-eval CLI contract (ADR-0065)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from adk_agent import cli

_DIGEST = "sha256:" + "a" * 64


def _scheme_payload() -> dict:
    return {
        "scheme_id": "mini",
        "concepts": [
            {
                "concept_id": "order",
                "pref_labels": [{"value": "订单", "language": "zh"}],
            }
        ],
    }


def _bindings_payload() -> list[dict]:
    return [
        {
            "capability_id": "order.lookup",
            "concept_id": "order",
            "tool_id": "lookup_order",
            "agent_ref": {"id": "order-agent", "version": "1.0.0", "digest": _DIGEST},
        }
    ]


def _write_inputs(tmp_path: Path, utterance: str, expected: str) -> tuple[Path, Path, Path]:
    scheme = tmp_path / "scheme.json"
    bindings = tmp_path / "bindings.json"
    suite = tmp_path / "suite.json"
    scheme.write_text(json.dumps(_scheme_payload()), encoding="utf-8")
    bindings.write_text(json.dumps(_bindings_payload()), encoding="utf-8")
    suite.write_text(
        json.dumps(
            {
                "suite_id": "mini",
                "version": "1.0.0",
                "cases": [{"id": "case-1", "utterance": utterance, "expected_agent": expected}],
            }
        ),
        encoding="utf-8",
    )
    return suite, scheme, bindings


def test_cli_route_eval_reports_metrics(tmp_path, capsys):
    suite, scheme, bindings = _write_inputs(tmp_path, "帮我查订单", "order-agent")
    out = tmp_path / "report.json"

    cli.main(
        [
            "route-eval",
            str(suite),
            "--scheme",
            str(scheme),
            "--bindings",
            str(bindings),
            "--out",
            str(out),
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is True
    assert payload["total"] == 1
    assert payload["top1_rate"] == 1.0
    assert payload["misroute_rate"] == 0.0
    assert payload["thresholds"]["min_top1"] == 0.85
    assert payload["cases"][0]["selected_agent"] == "order-agent"
    assert json.loads(out.read_text(encoding="utf-8")) == payload


def test_cli_route_eval_exits_one_when_threshold_missed(tmp_path, capsys):
    suite, scheme, bindings = _write_inputs(tmp_path, "帮我订火星机票", "order-agent")

    with pytest.raises(SystemExit) as raised:
        cli.main(
            [
                "route-eval",
                str(suite),
                "--scheme",
                str(scheme),
                "--bindings",
                str(bindings),
            ]
        )

    assert raised.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is False
    assert payload["failures"]
    assert payload["no_matches"] == 1


def test_cli_route_eval_overrides_thresholds(tmp_path, capsys):
    suite, scheme, bindings = _write_inputs(tmp_path, "帮我订火星机票", "order-agent")

    cli.main(
        [
            "route-eval",
            str(suite),
            "--scheme",
            str(scheme),
            "--bindings",
            str(bindings),
            "--min-top1",
            "0",
            "--min-topk-recall",
            "0",
            "--max-misroute",
            "1",
            "--max-clarify",
            "1",
            "--max-nomatch",
            "1",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is True
    assert payload["thresholds"]["max_nomatch"] == 1.0


def test_cli_route_eval_json_failure_is_an_envelope(tmp_path, capsys):
    suite, scheme, bindings = _write_inputs(tmp_path, "帮我订火星机票", "order-agent")

    with pytest.raises(SystemExit) as raised:
        cli.main(
            [
                "route-eval",
                str(suite),
                "--scheme",
                str(scheme),
                "--bindings",
                str(bindings),
                "--json",
            ]
        )

    assert raised.value.code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err)["error"]["code"] == "cli_failed"
