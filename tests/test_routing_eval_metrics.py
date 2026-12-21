"""SLICE-407: route evaluation metrics and threshold checks (ADR-0065)."""

from __future__ import annotations

import pytest

from adk_agent.core import AgentRef
from adk_agent.semantics import (
    CapabilityBinding,
    Concept,
    ConceptScheme,
    RouteCandidate,
    RouteDecision,
    RoutingEvalCase,
    RoutingEvalSet,
    RoutingThresholds,
    Term,
    build_report,
    evaluate_routing,
)

_DIGEST = "sha256:" + "a" * 64


def _candidate(agent: str, capability: str = "cap.a") -> RouteCandidate:
    return RouteCandidate(
        capability_id=capability,
        concept_id="concept",
        tool_id="tool",
        agent_ref=AgentRef(id=agent, version="1.0.0", digest=_DIGEST),
        matched_label="label",
    )


def _single(agent: str, capability: str = "cap.a") -> RouteDecision:
    candidate = _candidate(agent, capability)
    return RouteDecision(
        decision="single",
        candidates=[candidate],
        selected=candidate,
        reason="test",
    )


def _clarify(*agents: str) -> RouteDecision:
    candidates = [_candidate(agent, f"cap.c{index}") for index, agent in enumerate(agents, start=1)]
    return RouteDecision(decision="clarify", candidates=candidates, reason="test")


def _none() -> RouteDecision:
    return RouteDecision(decision="none", reason="test")


def _suite(*expected: str) -> RoutingEvalSet:
    return RoutingEvalSet(
        suite_id="suite",
        version="1.0.0",
        cases=[
            RoutingEvalCase(id=f"case-{index}", utterance="hello", expected_agent=agent)
            for index, agent in enumerate(expected, start=1)
        ],
    )


def test_report_counts_top1_only_single_decisions():
    suite = _suite("a", "b", "a", "a")
    decisions = [_single("a"), _clarify("b", "a"), _single("b"), _none()]

    report = build_report(suite, decisions)

    assert report.total == 4
    assert report.single_count == 2
    assert report.top1_hits == 1
    assert report.topk_hits == 2
    assert report.misroutes == 1
    assert report.clarifications == 1
    assert report.no_matches == 1
    assert report.top1_rate == pytest.approx(0.5)
    assert report.topk_recall == pytest.approx(0.5)
    assert report.misroute_rate == pytest.approx(0.25)
    assert report.clarify_rate == pytest.approx(0.25)
    assert report.nomatch_rate == pytest.approx(0.25)
    assert report.passed is False
    assert len(report.failures) == 5
    assert report.cases[0].top1_hit is True
    assert report.cases[1].decision == "clarify"
    assert report.cases[1].topk_hit is True
    assert report.cases[2].misroute is True
    assert report.cases[3].no_match is True


def test_report_rejects_misaligned_decisions():
    with pytest.raises(ValueError):
        build_report(_suite("a"), [])


def test_report_topk_recall_uses_k_and_unique_agents():
    suite = _suite("c")
    candidates = [
        _candidate("a", "cap.a1"),
        _candidate("a", "cap.a2"),
        _candidate("b", "cap.b"),
        _candidate("c", "cap.c"),
    ]
    decision = RouteDecision(
        decision="single",
        candidates=candidates,
        selected=candidates[0],
        reason="test",
    )
    loose = dict(
        min_top1=0.0,
        min_topk_recall=0.0,
        max_misroute=1.0,
        max_clarify=1.0,
        max_nomatch=1.0,
    )

    in_top3 = build_report(suite, [decision], RoutingThresholds(top_k=3, **loose))
    in_top2 = build_report(suite, [decision], RoutingThresholds(top_k=2, **loose))

    assert in_top3.cases[0].candidates == ["a", "b", "c"]
    assert in_top3.cases[0].topk_hit is True
    assert in_top3.topk_recall == pytest.approx(1.0)
    assert in_top2.cases[0].topk_hit is False
    assert in_top2.topk_recall == pytest.approx(0.0)


def test_report_thresholds_at_exact_boundary_pass():
    suite = _suite(*(["a"] * 20))
    decisions = [_single("a") for _ in range(17)] + [_single("b") for _ in range(3)]
    thresholds = RoutingThresholds(
        min_top1=0.85,
        min_topk_recall=0.85,
        max_misroute=0.15,
        max_clarify=0.0,
        max_nomatch=0.0,
    )

    report = build_report(suite, decisions, thresholds)

    assert report.top1_rate == pytest.approx(0.85)
    assert report.topk_recall == pytest.approx(0.85)
    assert report.misroute_rate == pytest.approx(0.15)
    assert report.passed is True
    assert report.failures == []


@pytest.mark.parametrize(
    "override",
    [{"min_top1": 0.86}, {"min_topk_recall": 0.86}, {"max_misroute": 0.14}],
)
def test_report_thresholds_just_inside_fail(override):
    suite = _suite(*(["a"] * 20))
    decisions = [_single("a") for _ in range(17)] + [_single("b") for _ in range(3)]
    base = dict(
        min_top1=0.85,
        min_topk_recall=0.85,
        max_misroute=0.15,
        max_clarify=0.0,
        max_nomatch=0.0,
    )
    base.update(override)

    report = build_report(suite, decisions, RoutingThresholds(**base))

    assert report.passed is False
    assert len(report.failures) == 1


def _mixed_suite() -> tuple[RoutingEvalSet, list[RouteDecision]]:
    suite = _suite(*(["a"] * 20))
    decisions = (
        [_single("a") for _ in range(12)]
        + [_clarify("a", "b") for _ in range(4)]
        + [_none() for _ in range(4)]
    )
    return suite, decisions


def test_report_clarify_and_nomatch_boundaries_are_inclusive():
    suite, decisions = _mixed_suite()
    thresholds = RoutingThresholds(
        min_top1=1.0,
        min_topk_recall=0.8,
        max_misroute=0.0,
        max_clarify=0.2,
        max_nomatch=0.2,
    )

    report = build_report(suite, decisions, thresholds)

    assert report.clarify_rate == pytest.approx(0.2)
    assert report.nomatch_rate == pytest.approx(0.2)
    assert report.topk_recall == pytest.approx(0.8)
    assert report.passed is True


@pytest.mark.parametrize("override", [{"max_clarify": 0.19}, {"max_nomatch": 0.19}])
def test_report_clarify_and_nomatch_just_inside_fail(override):
    suite, decisions = _mixed_suite()
    base = dict(
        min_top1=1.0,
        min_topk_recall=0.8,
        max_misroute=0.0,
        max_clarify=0.2,
        max_nomatch=0.2,
    )
    base.update(override)

    report = build_report(suite, decisions, RoutingThresholds(**base))

    assert report.passed is False
    assert len(report.failures) == 1


def test_evaluate_routing_runs_current_router_on_suite():
    scheme = ConceptScheme(
        scheme_id="products",
        concepts=[
            Concept(
                concept_id="order",
                pref_labels=[Term(value="订单", language="zh")],
            )
        ],
    )
    bindings = [
        CapabilityBinding(
            capability_id="order.lookup",
            concept_id="order",
            tool_id="lookup_order",
            agent_ref=AgentRef(id="order-agent", version="1.0.0", digest=_DIGEST),
        )
    ]
    suite = RoutingEvalSet(
        suite_id="products",
        version="1.0.0",
        cases=[
            RoutingEvalCase(
                id="order-1",
                utterance="帮我查一下订单",
                expected_agent="order-agent",
            )
        ],
    )

    report = evaluate_routing(suite, scheme, bindings)

    assert report.passed is True
    assert report.top1_rate == pytest.approx(1.0)
    assert report.cases[0].selected_agent == "order-agent"
