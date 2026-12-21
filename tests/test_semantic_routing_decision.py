"""SLICE-406: RouteDecision model constraints (ADR-0065)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from adk_agent.core import AgentRef
from adk_agent.semantics import RouteCandidate, RouteDecision


def _candidate(capability_id: str = "order.lookup", agent_id: str = "order-bot") -> RouteCandidate:
    return RouteCandidate(
        capability_id=capability_id,
        concept_id="order",
        tool_id="lookup_order",
        agent_ref=AgentRef(id=agent_id, version="1.0.0", digest="sha256:" + "b" * 64),
        matched_label="Order",
        score=1.0,
        reason="concept label matched",
    )


def test_route_decision_single_requires_matching_selected():
    first = _candidate()
    other = _candidate(capability_id="order.cancel", agent_id="cancel-bot")

    RouteDecision(decision="single", candidates=[first], selected=first, reason="only candidate")

    with pytest.raises(ValidationError):
        RouteDecision(decision="single", candidates=[first], reason="missing selected")
    with pytest.raises(ValidationError):
        RouteDecision(decision="single", candidates=[first], selected=other, reason="not in list")


def test_route_decision_clarify_requires_two_candidates():
    first = _candidate()
    second = _candidate(capability_id="order.cancel", agent_id="cancel-bot")

    RouteDecision(decision="clarify", candidates=[first, second], reason="multiple candidates")

    with pytest.raises(ValidationError):
        RouteDecision(decision="clarify", candidates=[first], reason="single candidate")
    with pytest.raises(ValidationError):
        RouteDecision(
            decision="clarify", candidates=[first, second], selected=first, reason="selected"
        )


def test_route_decision_roundtrip():
    candidate = _candidate()
    for decision in (
        RouteDecision(decision="single", candidates=[candidate], selected=candidate, reason="one"),
        RouteDecision(decision="none", candidates=[], reason="no label matched"),
        RouteDecision(decision="fallback", candidates=[], reason="no binding"),
    ):
        again = RouteDecision.model_validate_json(decision.model_dump_json())
        assert again == decision
        assert decision.model_dump(mode="json")["decision"] == decision.decision
