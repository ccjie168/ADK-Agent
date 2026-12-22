"""Deterministic semantic routing (ADR-0038, orchestration layer; ADR-0065 decisions)."""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Collection, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..core import AgentRef, DataClass
from .capability import CapabilityBinding, CapabilityId
from .domain import DataDomain
from .terminology import Concept, ConceptScheme


class RoutedCapability(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    capability_id: CapabilityId
    concept_id: str = Field(min_length=1)
    tool_id: str = Field(min_length=1)
    matched_label: str = Field(min_length=1)


RouteDecisionType = Literal["single", "clarify", "none", "fallback"]


class RouteCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    capability_id: CapabilityId
    concept_id: str = Field(min_length=1)
    tool_id: str = Field(min_length=1)
    agent_ref: AgentRef | None = None
    matched_label: str = Field(min_length=1)
    score: float = Field(default=0.0, ge=0.0)
    reason: str = ""


class RouteDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    decision: RouteDecisionType
    candidates: list[RouteCandidate] = Field(default_factory=list)
    selected: RouteCandidate | None = None
    reason: str = Field(min_length=1)
    selector: Literal["deterministic", "model"] = "deterministic"
    model_alias: str | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _valid_decision(self) -> RouteDecision:
        if self.decision == "single":
            if self.selected is None:
                raise ValueError("single decision requires selected")
            if self.selected not in self.candidates:
                raise ValueError("selected must be one of the candidates")
        elif self.selected is not None:
            raise ValueError("selected is only valid for a single decision")
        if self.decision == "clarify" and len(self.candidates) < 2:
            raise ValueError("clarify decision requires at least two candidates")
        if self.selector == "deterministic" and self.model_alias is not None:
            raise ValueError("model_alias is only valid when selector is model")
        if self.selector == "model" and self.model_alias is None:
            raise ValueError("model selector decision requires model_alias")
        return self


def route_request(
    text: str,
    scheme: ConceptScheme,
    bindings: Sequence[CapabilityBinding],
) -> list[RoutedCapability]:
    """Return capabilities whose concept labels appear in the request, in concept order."""
    lowered = text.lower()
    by_concept: dict[str, list[CapabilityBinding]] = defaultdict(list)
    for binding in bindings:
        by_concept[binding.concept_id].append(binding)

    routed: list[RoutedCapability] = []
    for concept in scheme.concepts:
        matched = next(
            (
                label.value
                for label in (*concept.pref_labels, *concept.alt_labels, *concept.hidden_labels)
                if label.value.lower() in lowered
            ),
            None,
        )
        if matched is None:
            continue
        for binding in by_concept.get(concept.concept_id, []):
            routed.append(
                RoutedCapability(
                    capability_id=binding.capability_id,
                    concept_id=concept.concept_id,
                    tool_id=binding.tool_id,
                    matched_label=matched,
                )
            )
    return routed


_CJK_NEGATIONS = (
    "不需要",
    "不用再",
    "不要再",
    "别查",
    "别审",
    "别报修",
    "别开发票",
    "别报销",
    "别提交",
    "不要",
    "不用",
    "不想",
    "无需",
    "不是",
    "不查",
    "不看",
    "不审",
    "不报",
    "没有",
    "没要",
)
_EN_NEGATION = re.compile(r"\b(?:do\s+not|don't|dont|not|without|no\s+need)\b")
_BIE_BLOCKERS = frozenset("特区分告类个离派性级差识辨鉴送辞道永阔久临诀惜话拜")
_CLARIFY_RATIO = 0.8


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower()


def _is_negated(normalized: str, start: int) -> bool:
    window_start = max(0, start - 4)
    window = normalized[window_start:start]
    for cue in _CJK_NEGATIONS:
        index = window.rfind(cue)
        if index < 0:
            continue
        if cue.startswith("别"):
            before = window_start + index - 1
            if before >= 0 and normalized[before] in _BIE_BLOCKERS:
                continue
        return True
    return bool(_EN_NEGATION.search(normalized[max(0, start - 24) : start]))


def _has_non_negated(normalized: str, value_lower: str) -> bool:
    position = normalized.find(value_lower)
    while position != -1:
        if not _is_negated(normalized, position):
            return True
        position = normalized.find(value_lower, position + 1)
    return False


def _concept_match(normalized: str, concept: Concept) -> tuple[str, float, int] | None:
    matched_label: str | None = None
    matched_weight = 0.0
    hits = 0
    groups = (
        (concept.pref_labels, 3.0),
        (concept.alt_labels, 2.0),
        (concept.hidden_labels, 1.0),
    )
    for labels, weight in groups:
        for label in labels:
            value_lower = _normalize(label.value)
            if not value_lower or not _has_non_negated(normalized, value_lower):
                continue
            hits += 1
            if matched_label is None:
                matched_label = label.value
                matched_weight = weight
    if matched_label is None:
        return None
    return matched_label, matched_weight, hits


def _concept_depths(scheme: ConceptScheme) -> dict[str, int]:
    parents = {concept.concept_id: list(concept.broader) for concept in scheme.concepts}
    depths: dict[str, int] = {}

    def depth(concept_id: str) -> int:
        if concept_id in depths:
            return depths[concept_id]
        broader = parents.get(concept_id, [])
        value = 0 if not broader else 1 + max(depth(parent) for parent in broader)
        depths[concept_id] = value
        return value

    for concept_id in parents:
        depth(concept_id)
    return depths


def _effective_data_classes(
    binding: CapabilityBinding, domains_by_concept: dict[str, set[DataClass]]
) -> set[DataClass]:
    if binding.data_classes is not None:
        return set(binding.data_classes)
    return set(domains_by_concept.get(binding.concept_id, set()))


def _domains_by_concept(domains: Sequence[DataDomain]) -> dict[str, set[DataClass]]:
    mapping: dict[str, set[DataClass]] = defaultdict(set)
    for domain in domains:
        mapping[domain.concept_id].add(domain.sensitivity)
    return mapping


def binding_data_classes(
    binding: CapabilityBinding, domains: Sequence[DataDomain] = ()
) -> set[DataClass]:
    """Effective data classes for a binding: explicit list, else its concept domains."""
    return _effective_data_classes(binding, _domains_by_concept(domains))


def _binding_allowed(
    binding: CapabilityBinding,
    *,
    capabilities: Collection[str] | None,
    permitted_classes: set[DataClass] | None,
    domains_by_concept: dict[str, set[DataClass]],
) -> bool:
    if binding.agent_ref is None:
        return False
    if (
        binding.required_capability is not None
        and capabilities is not None
        and binding.required_capability not in capabilities
    ):
        return False
    if binding.data_classes is not None and not binding.data_classes:
        return False
    required_classes = _effective_data_classes(binding, domains_by_concept)
    return not (
        required_classes
        and permitted_classes is not None
        and not (required_classes & permitted_classes)
    )


def governance_filter(
    scheme: ConceptScheme,
    bindings: Sequence[CapabilityBinding],
    *,
    capabilities: Collection[str] | None = None,
    data_classes: Collection[DataClass] | None = None,
    domains: Sequence[DataDomain] = (),
) -> list[CapabilityBinding]:
    """Return bindings that pass first-stage governance filters for a routing request."""
    domains_by_concept = _domains_by_concept(domains)
    permitted_classes = set(data_classes) if data_classes is not None else None
    return [
        binding
        for binding in bindings
        if _binding_allowed(
            binding,
            capabilities=capabilities,
            permitted_classes=permitted_classes,
            domains_by_concept=domains_by_concept,
        )
    ]


def route_decision(
    text: str,
    scheme: ConceptScheme,
    bindings: Sequence[CapabilityBinding],
    *,
    capabilities: Collection[str] | None = None,
    data_classes: Collection[DataClass] | None = None,
    domains: Sequence[DataDomain] = (),
) -> RouteDecision:
    """Route text to bound agents through normalization, scoring, and governance filters."""
    normalized = _normalize(text)
    depths = _concept_depths(scheme)
    domains_by_concept = _domains_by_concept(domains)
    bindings_by_concept: dict[str, list[CapabilityBinding]] = defaultdict(list)
    for binding in bindings:
        bindings_by_concept[binding.concept_id].append(binding)
    permitted_classes = set(data_classes) if data_classes is not None else None

    candidates: list[RouteCandidate] = []
    had_match = False
    filtered = 0
    for concept in scheme.concepts:
        match = _concept_match(normalized, concept)
        if match is None:
            continue
        had_match = True
        matched_label, weight, hits = match
        depth = depths.get(concept.concept_id, 0)
        score = weight + 0.5 * depth + 0.1 * hits
        for binding in bindings_by_concept.get(concept.concept_id, []):
            if not _binding_allowed(
                binding,
                capabilities=capabilities,
                permitted_classes=permitted_classes,
                domains_by_concept=domains_by_concept,
            ):
                filtered += 1
                continue
            candidates.append(
                RouteCandidate(
                    capability_id=binding.capability_id,
                    concept_id=concept.concept_id,
                    tool_id=binding.tool_id,
                    agent_ref=binding.agent_ref,
                    matched_label=matched_label,
                    score=score,
                    reason=f"weight={weight},depth={depth},hits={hits}",
                )
            )

    candidates.sort(key=lambda candidate: -candidate.score)
    if not candidates:
        if had_match:
            return RouteDecision(
                decision="fallback",
                reason=f"matched concepts but {filtered} candidate(s) were not routable",
            )
        return RouteDecision(decision="none", reason="no concept label matched")

    top = candidates[0]
    if top.agent_ref is None:
        return RouteDecision(
            decision="fallback",
            candidates=candidates,
            reason="top candidate has no agent_ref",
        )
    top_agent = top.agent_ref.id
    other = next(
        (
            candidate
            for candidate in candidates
            if candidate.agent_ref is not None and candidate.agent_ref.id != top_agent
        ),
        None,
    )
    if (
        other is not None
        and other.agent_ref is not None
        and other.score >= top.score * _CLARIFY_RATIO
    ):
        return RouteDecision(
            decision="clarify",
            candidates=candidates,
            reason=(
                f"close top candidates: {top_agent} ({top.score:.2f}) and "
                f"{other.agent_ref.id} ({other.score:.2f})"
            ),
        )
    return RouteDecision(
        decision="single",
        candidates=candidates,
        selected=top,
        reason=f"highest score {top.score:.2f} for {top_agent}",
    )


__all__ = [
    "RouteCandidate",
    "RouteDecision",
    "RouteDecisionType",
    "RoutedCapability",
    "binding_data_classes",
    "governance_filter",
    "route_decision",
    "route_request",
]
