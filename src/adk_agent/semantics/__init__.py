"""Semantic layer contracts (ADR-0038 / ADR-0065): terminology, capability, domain, routing."""

from __future__ import annotations

from .capability import CapabilityBinding, CapabilityId, validate_capability_bindings
from .domain import DataDomain
from .evaluation import RoutingEvalCase, RoutingEvalSet
from .feedback import (
    FEEDBACK_RETENTION_DAYS,
    FeedbackKind,
    FeedbackReviewStatus,
    FeedbackSource,
    RoutingFeedbackSignal,
)
from .route_eval import (
    RoutingEvalCaseResult,
    RoutingEvalReport,
    RoutingThresholds,
    build_report,
    capabilities_for_roles,
    evaluate_routing,
)
from .routing import (
    RouteCandidate,
    RoutedCapability,
    RouteDecision,
    RouteDecisionType,
    route_decision,
    route_request,
)
from .store import (
    CapabilityBindingStore,
    CapabilityBindingStoreUnavailable,
    ConceptSchemeStore,
    ConceptSchemeStoreUnavailable,
    RoutingEvalSetStore,
    RoutingEvalSetStoreUnavailable,
    RoutingFeedbackStore,
    RoutingFeedbackStoreUnavailable,
    RoutingSuggestionStore,
    RoutingSuggestionStoreUnavailable,
)
from .suggestion import RoutingSuggestion, SuggestionKind, SuggestionStatus
from .terminology import Concept, ConceptMapping, ConceptScheme, MappingKind, Term

__all__ = [
    "CapabilityBinding",
    "CapabilityBindingStore",
    "CapabilityBindingStoreUnavailable",
    "CapabilityId",
    "Concept",
    "ConceptMapping",
    "ConceptScheme",
    "ConceptSchemeStore",
    "ConceptSchemeStoreUnavailable",
    "DataDomain",
    "FEEDBACK_RETENTION_DAYS",
    "FeedbackKind",
    "FeedbackReviewStatus",
    "FeedbackSource",
    "MappingKind",
    "RouteCandidate",
    "RouteDecision",
    "RouteDecisionType",
    "RoutedCapability",
    "RoutingEvalCase",
    "RoutingEvalCaseResult",
    "RoutingEvalSetStore",
    "RoutingEvalSetStoreUnavailable",
    "RoutingFeedbackSignal",
    "RoutingFeedbackStore",
    "RoutingFeedbackStoreUnavailable",
    "RoutingSuggestion",
    "RoutingSuggestionStore",
    "RoutingSuggestionStoreUnavailable",
    "SuggestionKind",
    "SuggestionStatus",
    "RoutingEvalReport",
    "RoutingEvalSet",
    "RoutingThresholds",
    "Term",
    "build_report",
    "capabilities_for_roles",
    "evaluate_routing",
    "route_decision",
    "route_request",
    "validate_capability_bindings",
]
