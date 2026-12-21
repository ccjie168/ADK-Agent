"""Deterministic semantic routing (ADR-0038, orchestration layer; ADR-0065 decisions)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..core import AgentRef
from .capability import CapabilityBinding, CapabilityId
from .terminology import ConceptScheme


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


__all__ = [
    "RouteCandidate",
    "RouteDecision",
    "RouteDecisionType",
    "RoutedCapability",
    "route_request",
]
