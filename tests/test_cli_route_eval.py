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


def test_cli_route_eval_model_mode_requires_model_config(tmp_path, capsys):
    suite, scheme, bindings = _write_inputs(tmp_path, "帮我查订单", "order-agent")

    with pytest.raises(SystemExit) as raised:
        cli.main(
            [
                "route-eval",
                str(suite),
                "--scheme",
                str(scheme),
                "--bindings",
                str(bindings),
                "--selector",
                "model",
            ]
        )

    assert raised.value.code == 1
    assert "--selector-model" in capsys.readouterr().err


def test_cli_route_eval_model_mode_reports_selector_metrics(tmp_path, capsys, monkeypatch):
    from adk_agent.core import AgentRef
    from adk_agent.semantics import RouteCandidate, RouteDecision, RouteSelection

    class FakeSelector:
        def __init__(self) -> None:
            self.calls = 0

        async def select(
            self,
            text,
            scheme,
            bindings,
            deterministic,
            *,
            capabilities=None,
            data_classes=None,
            domains=(),
            invocation=None,
        ):
            self.calls += 1
            binding = bindings[0]
            candidate = RouteCandidate(
                capability_id=binding.capability_id,
                concept_id=binding.concept_id,
                tool_id=binding.tool_id,
                agent_ref=binding.agent_ref
                or AgentRef(id="order-agent", version="1.0.0", digest="sha256:" + "a" * 64),
                matched_label="订单",
            )
            return RouteSelection(
                decision=RouteDecision(
                    decision="single",
                    candidates=[candidate],
                    selected=candidate,
                    reason="model picked",
                    selector="model",
                    model_alias="litellm:fake-model",
                ),
                selector_attempted=True,
                model_alias="litellm:fake-model",
                input_tokens=3,
                output_tokens=2,
                cost_usd=0.01,
                latency_ms=4.0,
            )

    fake = FakeSelector()
    monkeypatch.setattr(cli, "_build_route_selector", lambda args: fake)
    suite, scheme, bindings = _write_inputs(tmp_path, "帮我订火星机票", "order-agent")

    cli.main(
        [
            "route-eval",
            str(suite),
            "--scheme",
            str(scheme),
            "--bindings",
            str(bindings),
            "--selector",
            "model",
            "--selector-model",
            "litellm:fake-model",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert fake.calls == 1
    assert payload["passed"] is True
    assert payload["selector_mode"] == "model"
    assert payload["selector_calls"] == 1
    assert payload["selector_fallbacks"] == 0
    assert payload["out_of_set_selections"] == 0
    assert payload["selector_cost_usd"] == 0.01
    assert payload["selector_latency_ms"] == 4.0
    assert payload["top1_rate"] == 1.0


def test_cli_console_selector_flags_are_wired():
    parser = cli._build_parser()
    args = parser.parse_args(
        [
            "console",
            "--routing-selector-model",
            "litellm:fake-model",
            "--routing-selector-budget-usd",
            "0.25",
        ]
    )
    selector = cli._build_route_selector(args)

    assert selector is not None
    assert selector.provider == "litellm"
    assert selector.model == "fake-model"
    assert selector.policy.budget_usd == 0.25
    assert selector.gateway.budgets is not None

    bad = parser.parse_args(
        [
            "console",
            "--routing-selector-model",
            "litellm:fake-model",
            "--routing-selector-budget-usd",
            "0",
        ]
    )
    with pytest.raises(ValueError):
        cli._build_route_selector(bad)
    invalid = parser.parse_args(["console", "--routing-selector-model", "openai:x"])
    with pytest.raises(ValueError):
        cli._build_route_selector(invalid)
