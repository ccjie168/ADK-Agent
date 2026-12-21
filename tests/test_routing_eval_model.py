"""SLICE-406: routing evaluation set model (ADR-0065)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from adk_agent.semantics import RoutingEvalCase, RoutingEvalSet


def _eval_set(cases: list[RoutingEvalCase]) -> RoutingEvalSet:
    return RoutingEvalSet(suite_id="support-routing", version="1.0.0", cases=cases)


def test_routing_eval_set_rejects_duplicate_case_ids():
    case = RoutingEvalCase(id="c1", utterance="查一下我的订单", expected_agent="order-bot")

    with pytest.raises(ValidationError):
        _eval_set([case, case])


def test_routing_eval_set_roundtrip():
    suite = _eval_set(
        [
            RoutingEvalCase(
                id="c1",
                utterance="帮我看看这张报销单",
                expected_agent="expense-bot",
                expected_version="1.0.0",
                acceptable_agents=["finance-bot"],
                roles=["business"],
                data_classes=["internal"],
            ),
            RoutingEvalCase(id="c2", utterance="合同审阅", expected_agent="contract-bot"),
        ]
    )

    again = RoutingEvalSet.model_validate_json(suite.model_dump_json())

    assert again == suite
    assert suite.cases[0].expected_agent == "expense-bot"
    assert suite.cases[1].acceptable_agents == []


def test_routing_eval_set_requires_cases():
    with pytest.raises(ValidationError):
        RoutingEvalSet(suite_id="empty", version="1.0.0", cases=[])
