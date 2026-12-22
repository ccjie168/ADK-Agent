"""SLICE-412: selector metrics and model-mode evaluation (ADR-0066)."""

from __future__ import annotations

import asyncio

import pytest

from adk_agent.core import AgentRef
from adk_agent.semantics import (
    CapabilityBinding,
    Concept,
    ConceptScheme,
    RouteCandidate,
    RouteDecision,
    RouteSelection,
    RoutingEvalCase,
    RoutingEvalSet,
    RoutingThresholds,
    Term,
    build_report,
    evaluate_routing_with_selector,
)

_DIGEST = "sha256:" + "a" * 64


def _ref(agent: str) -> AgentRef:
    return AgentRef(id=agent, version="1.0.0", digest=_DIGEST)


def _scheme() -> ConceptScheme:
    return ConceptScheme(
        scheme_id="services",
        concepts=[
            Concept(concept_id="order", pref_labels=[Term(value="订单", language="zh")]),
            Concept(concept_id="expense", pref_labels=[Term(value="报销", language="zh")]),
            Concept(concept_id="contract", pref_labels=[Term(value="合同", language="zh")]),
        ],
    )


def _bindings() -> list[CapabilityBinding]:
    return [
        CapabilityBinding(
            capability_id="order.lookup",
            concept_id="order",
            tool_id="lookup_order",
            agent_ref=_ref("order-agent"),
        ),
        CapabilityBinding(
            capability_id="expense.claim",
            concept_id="expense",
            tool_id="submit_expense",
            agent_ref=_ref("expense-agent"),
        ),
        CapabilityBinding(
            capability_id="contract.review",
            concept_id="contract",
            tool_id="review_contract",
            agent_ref=_ref("contract-agent"),
        ),
    ]


def _case(case_id: str, utterance: str, expected: str) -> RoutingEvalCase:
    return RoutingEvalCase(id=case_id, utterance=utterance, expected_agent=expected)


def test_report_defaults_selector_fields_for_deterministic():
    eval_set = RoutingEvalSet(
        suite_id="mini",
        version="1.0.0",
        cases=[_case("c1", "帮我查订单", "order-agent")],
    )
    decision = RouteDecision(
        decision="single",
        candidates=[
            RouteCandidate(
                capability_id="order.lookup",
                concept_id="order",
                tool_id="lookup_order",
                agent_ref=_ref("order-agent"),
                matched_label="订单",
            )
        ],
        selected=RouteCandidate(
            capability_id="order.lookup",
            concept_id="order",
            tool_id="lookup_order",
            agent_ref=_ref("order-agent"),
            matched_label="订单",
        ),
        reason="ok",
    )

    report = build_report(eval_set, [decision])

    assert report.passed is True
    assert report.selector_mode == "deterministic"
    assert report.selector_calls == 0
    assert report.selector_fallbacks == 0
    assert report.selector_fallback_rate == 0.0
    assert report.out_of_set_selections == 0
    assert report.selector_input_tokens == 0
    assert report.selector_output_tokens == 0
    assert report.selector_cost_usd == 0.0
    assert report.selector_latency_ms == 0.0
    assert report.thresholds.max_fallback_rate == 0.30


def test_report_fails_when_out_of_set_or_fallback_over_threshold():
    eval_set = RoutingEvalSet(
        suite_id="mini",
        version="1.0.0",
        cases=[
            _case("c1", "帮我查订单", "order-agent"),
            _case("c2", "今天天气怎么样", "order-agent"),
        ],
    )
    decisions = [
        RouteDecision(decision="none", reason="a"),
        RouteDecision(decision="none", reason="b"),
    ]

    report = build_report(
        eval_set,
        decisions,
        selector_mode="model",
        selector_calls=2,
        selector_fallbacks=1,
        out_of_set_selections=1,
    )

    assert report.passed is False
    assert report.selector_fallback_rate == 0.5
    assert any("out_of_set" in item for item in report.failures)
    assert any("fallback_rate" in item for item in report.failures)


def test_evaluate_routing_with_model_selector_reports_latency_cost_and_fallback():
    eval_set = RoutingEvalSet(
        suite_id="mini",
        version="1.0.0",
        cases=[
            _case("c1", "报销这张合同", "expense-agent"),
            _case("c2", "今天天气怎么样", "order-agent"),
            _case("c3", "帮我查订单", "order-agent"),
        ],
    )
    seen: list[RouteDecision] = []

    class FakeSelector:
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
            seen.append(deterministic)
            if deterministic.decision == "clarify":
                selected = next(
                    item
                    for item in deterministic.candidates
                    if item.capability_id == "expense.claim"
                )
                return RouteSelection(
                    decision=RouteDecision(
                        decision="single",
                        candidates=list(deterministic.candidates),
                        selected=selected,
                        reason="model picked expense",
                        selector="model",
                        model_alias="fake-selector",
                    ),
                    selector_attempted=True,
                    model_alias="fake-selector",
                    input_tokens=10,
                    output_tokens=4,
                    cost_usd=0.02,
                    latency_ms=12.5,
                )
            return RouteSelection(
                decision=deterministic,
                selector_attempted=True,
                fallback=True,
                model_alias="fake-selector",
                input_tokens=5,
                output_tokens=2,
                cost_usd=0.01,
                latency_ms=8.0,
            )

    thresholds = RoutingThresholds(
        min_top1=0.0,
        min_topk_recall=0.0,
        max_misroute=1.0,
        max_clarify=1.0,
        max_nomatch=1.0,
        max_fallback_rate=0.6,
    )
    report = asyncio.run(
        evaluate_routing_with_selector(
            eval_set,
            _scheme(),
            _bindings(),
            thresholds,
            selector=FakeSelector(),
            selector_mode="model",
        )
    )

    assert [item.decision for item in seen] == ["clarify", "none"]
    assert report.passed is True
    assert report.selector_mode == "model"
    assert report.selector_calls == 2
    assert report.selector_fallbacks == 1
    assert report.selector_fallback_rate == 0.5
    assert report.out_of_set_selections == 0
    assert report.selector_input_tokens == 15
    assert report.selector_output_tokens == 6
    assert report.selector_cost_usd == 0.03
    assert report.selector_latency_ms == 20.5
    assert report.cases[0].selected_agent == "expense-agent"
    assert report.cases[0].decision == "single"
    assert report.cases[1].decision == "none"
    assert report.cases[2].decision == "single"


def test_evaluate_routing_with_selector_requires_selector_in_model_mode():
    eval_set = RoutingEvalSet(
        suite_id="mini",
        version="1.0.0",
        cases=[_case("c1", "帮我查订单", "order-agent")],
    )
    with pytest.raises(ValueError):
        asyncio.run(
            evaluate_routing_with_selector(
                eval_set,
                _scheme(),
                _bindings(),
                selector=None,
                selector_mode="model",
            )
        )
