"""Routing evaluation metrics and thresholds (ADR-0065, slice 2)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..core import AgentRef, Invocation, Principal
from ..core.roles import (
    CAPABILITIES_ALL,
    CAPABILITIES_BASE,
    CAPABILITIES_BUSINESS,
    CAPABILITIES_OPERATOR,
    CAPABILITIES_PUBLISHER,
)
from .capability import CapabilityBinding
from .evaluation import RoutingEvalCase, RoutingEvalSet
from .routing import RouteCandidate, RouteDecision, RouteDecisionType, route_decision
from .selector import RouteSelector, route_with_selector
from .terminology import ConceptScheme

_EPS = 1e-9


class RoutingThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_top1: float = Field(default=0.85, ge=0.0, le=1.0)
    min_topk_recall: float = Field(default=0.95, ge=0.0, le=1.0)
    max_misroute: float = Field(default=0.02, ge=0.0, le=1.0)
    max_clarify: float = Field(default=0.20, ge=0.0, le=1.0)
    max_nomatch: float = Field(default=0.10, ge=0.0, le=1.0)
    max_fallback_rate: float = Field(default=0.30, ge=0.0, le=1.0)
    top_k: int = Field(default=3, ge=1, le=20)


class RoutingEvalCaseResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    case_id: str
    utterance: str
    expected_agent: str
    decision: RouteDecisionType
    selected_agent: str | None = None
    candidates: list[str] = Field(default_factory=list)
    top1_hit: bool
    topk_hit: bool
    misroute: bool
    clarify: bool
    no_match: bool


class RoutingEvalReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    suite_id: str
    version: str
    total: int
    single_count: int
    top1_hits: int
    topk_hits: int
    misroutes: int
    clarifications: int
    no_matches: int
    top1_rate: float
    topk_recall: float
    misroute_rate: float
    clarify_rate: float
    nomatch_rate: float
    thresholds: RoutingThresholds
    passed: bool
    failures: list[str]
    cases: list[RoutingEvalCaseResult]
    selector_mode: Literal["deterministic", "model"] = "deterministic"
    selector_calls: int = Field(default=0, ge=0)
    selector_fallbacks: int = Field(default=0, ge=0)
    selector_fallback_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    out_of_set_selections: int = Field(default=0, ge=0)
    selector_input_tokens: int = Field(default=0, ge=0)
    selector_output_tokens: int = Field(default=0, ge=0)
    selector_cost_usd: float = Field(default=0.0, ge=0.0)
    selector_latency_ms: float = Field(default=0.0, ge=0.0)


def capabilities_for_roles(roles: Sequence[str]) -> list[str]:
    """Map built-in role names to console capabilities for eval principals."""
    granted: set[str] = set()
    for role in roles:
        if role == "admin":
            granted |= CAPABILITIES_ALL
        elif role in {"operator", "ops", "approver"}:
            granted |= CAPABILITIES_OPERATOR
        elif role in {"publisher", "developer"}:
            granted |= CAPABILITIES_PUBLISHER
        elif role == "business":
            granted |= CAPABILITIES_BUSINESS
    return sorted(granted or CAPABILITIES_BASE)


def _matches(candidate: RouteCandidate, case: RoutingEvalCase) -> bool:
    ref = candidate.agent_ref
    if ref is None:
        return False
    if ref.id == case.expected_agent:
        return case.expected_version is None or ref.version == case.expected_version
    return ref.id in case.acceptable_agents


def _unique_agent_candidates(candidates: Sequence[RouteCandidate]) -> list[RouteCandidate]:
    seen: set[str] = set()
    unique: list[RouteCandidate] = []
    for candidate in candidates:
        if candidate.agent_ref is None:
            continue
        if candidate.agent_ref.id in seen:
            continue
        seen.add(candidate.agent_ref.id)
        unique.append(candidate)
    return unique


def _case_result(
    case: RoutingEvalCase, decision: RouteDecision, top_k: int
) -> RoutingEvalCaseResult:
    selected_agent = (
        decision.selected.agent_ref.id
        if decision.selected is not None and decision.selected.agent_ref is not None
        else None
    )
    unique = _unique_agent_candidates(decision.candidates)
    is_single = decision.decision == "single" and selected_agent is not None
    top1_hit = bool(
        is_single and decision.selected is not None and _matches(decision.selected, case)
    )
    topk_hit = any(_matches(candidate, case) for candidate in unique[:top_k])
    return RoutingEvalCaseResult(
        case_id=case.id,
        utterance=case.utterance,
        expected_agent=case.expected_agent,
        decision=decision.decision,
        selected_agent=selected_agent,
        candidates=[candidate.agent_ref.id for candidate in unique if candidate.agent_ref],
        top1_hit=top1_hit,
        topk_hit=topk_hit,
        misroute=decision.decision == "single" and not top1_hit,
        clarify=decision.decision == "clarify",
        no_match=decision.decision in ("none", "fallback"),
    )


def build_report(
    eval_set: RoutingEvalSet,
    decisions: Sequence[RouteDecision],
    thresholds: RoutingThresholds | None = None,
    *,
    selector_mode: Literal["deterministic", "model"] = "deterministic",
    selector_calls: int = 0,
    selector_fallbacks: int = 0,
    out_of_set_selections: int = 0,
    selector_input_tokens: int = 0,
    selector_output_tokens: int = 0,
    selector_cost_usd: float = 0.0,
    selector_latency_ms: float = 0.0,
) -> RoutingEvalReport:
    """Compute routing metrics from decisions aligned with the eval set cases."""
    thresholds = thresholds if thresholds is not None else RoutingThresholds()
    if len(decisions) != len(eval_set.cases):
        raise ValueError("decisions must align one-to-one with eval cases")
    results = [
        _case_result(case, decision, thresholds.top_k)
        for case, decision in zip(eval_set.cases, decisions, strict=True)
    ]
    total = len(results)
    single_count = sum(1 for item in results if item.decision == "single")
    top1_hits = sum(1 for item in results if item.top1_hit)
    topk_hits = sum(1 for item in results if item.topk_hit)
    misroutes = sum(1 for item in results if item.misroute)
    clarifications = sum(1 for item in results if item.clarify)
    no_matches = sum(1 for item in results if item.no_match)
    top1_rate = top1_hits / single_count if single_count else 0.0
    topk_recall = topk_hits / total if total else 0.0
    misroute_rate = misroutes / total if total else 0.0
    clarify_rate = clarifications / total if total else 0.0
    nomatch_rate = no_matches / total if total else 0.0
    fallback_rate = selector_fallbacks / selector_calls if selector_calls else 0.0

    failures: list[str] = []
    if top1_rate + _EPS < thresholds.min_top1:
        failures.append(f"top1_rate {top1_rate:.4f} < {thresholds.min_top1:.4f}")
    if topk_recall + _EPS < thresholds.min_topk_recall:
        failures.append(f"topk_recall {topk_recall:.4f} < {thresholds.min_topk_recall:.4f}")
    if misroute_rate - _EPS > thresholds.max_misroute:
        failures.append(f"misroute_rate {misroute_rate:.4f} > {thresholds.max_misroute:.4f}")
    if clarify_rate - _EPS > thresholds.max_clarify:
        failures.append(f"clarify_rate {clarify_rate:.4f} > {thresholds.max_clarify:.4f}")
    if nomatch_rate - _EPS > thresholds.max_nomatch:
        failures.append(f"nomatch_rate {nomatch_rate:.4f} > {thresholds.max_nomatch:.4f}")
    if out_of_set_selections > 0:
        failures.append(f"selector_out_of_set {out_of_set_selections} > 0")
    if fallback_rate - _EPS > thresholds.max_fallback_rate:
        failures.append(
            f"selector_fallback_rate {fallback_rate:.4f} > {thresholds.max_fallback_rate:.4f}"
        )

    return RoutingEvalReport(
        suite_id=eval_set.suite_id,
        version=eval_set.version,
        total=total,
        single_count=single_count,
        top1_hits=top1_hits,
        topk_hits=topk_hits,
        misroutes=misroutes,
        clarifications=clarifications,
        no_matches=no_matches,
        top1_rate=top1_rate,
        topk_recall=topk_recall,
        misroute_rate=misroute_rate,
        clarify_rate=clarify_rate,
        nomatch_rate=nomatch_rate,
        thresholds=thresholds,
        passed=not failures,
        failures=failures,
        cases=results,
        selector_mode=selector_mode,
        selector_calls=selector_calls,
        selector_fallbacks=selector_fallbacks,
        selector_fallback_rate=fallback_rate,
        out_of_set_selections=out_of_set_selections,
        selector_input_tokens=selector_input_tokens,
        selector_output_tokens=selector_output_tokens,
        selector_cost_usd=selector_cost_usd,
        selector_latency_ms=selector_latency_ms,
    )


def _case_decision(
    case: RoutingEvalCase, scheme: ConceptScheme, bindings: Sequence[CapabilityBinding]
) -> RouteDecision:
    capabilities = capabilities_for_roles(case.roles) if case.roles else None
    return route_decision(
        case.utterance,
        scheme,
        bindings,
        capabilities=capabilities,
        data_classes=case.data_classes,
    )


def evaluate_routing(
    eval_set: RoutingEvalSet,
    scheme: ConceptScheme,
    bindings: Sequence[CapabilityBinding],
    thresholds: RoutingThresholds | None = None,
) -> RoutingEvalReport:
    decisions = [_case_decision(case, scheme, bindings) for case in eval_set.cases]
    return build_report(eval_set, decisions, thresholds)


async def evaluate_routing_with_selector(
    eval_set: RoutingEvalSet,
    scheme: ConceptScheme,
    bindings: Sequence[CapabilityBinding],
    thresholds: RoutingThresholds | None = None,
    *,
    selector: RouteSelector | None,
    selector_mode: Literal["deterministic", "model"] = "model",
    tenant: str = "eval",
) -> RoutingEvalReport:
    if selector_mode == "model" and selector is None:
        raise ValueError("selector is required when selector_mode is model")
    decisions: list[RouteDecision] = []
    calls = fallbacks = out_of_set = 0
    input_tokens = output_tokens = 0
    cost_usd = 0.0
    latency_ms = 0.0
    principal = Principal(tenant=tenant, subject="route-eval", kind="service")
    agent_ref = AgentRef(id="routing", version="0", digest="sha256:" + "0" * 64)
    active_selector = selector if selector_mode == "model" else None
    for case in eval_set.cases:
        capabilities = capabilities_for_roles(case.roles) if case.roles else None
        invocation = Invocation(
            run_id=uuid.uuid4().hex,
            trace_id=uuid.uuid4().hex,
            principal=principal,
            agent_ref=agent_ref,
            input="",
        )
        selection = await route_with_selector(
            case.utterance,
            scheme,
            bindings,
            selector=active_selector,
            capabilities=capabilities,
            data_classes=case.data_classes,
            invocation=invocation,
        )
        decisions.append(selection.decision)
        if selection.selector_attempted:
            calls += 1
            if selection.fallback:
                fallbacks += 1
            if selection.out_of_set:
                out_of_set += 1
            input_tokens += selection.input_tokens
            output_tokens += selection.output_tokens
            cost_usd += selection.cost_usd
            latency_ms += selection.latency_ms
    return build_report(
        eval_set,
        decisions,
        thresholds,
        selector_mode=selector_mode,
        selector_calls=calls,
        selector_fallbacks=fallbacks,
        out_of_set_selections=out_of_set,
        selector_input_tokens=input_tokens,
        selector_output_tokens=output_tokens,
        selector_cost_usd=cost_usd,
        selector_latency_ms=latency_ms,
    )


__all__ = [
    "RoutingEvalCaseResult",
    "RoutingEvalReport",
    "RoutingThresholds",
    "build_report",
    "capabilities_for_roles",
    "evaluate_routing",
    "evaluate_routing_with_selector",
]
