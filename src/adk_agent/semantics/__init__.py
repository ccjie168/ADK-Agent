"""Semantic layer contracts (ADR-0038 / ADR-0065): terminology, capability, domain, routing."""

from __future__ import annotations

from .capability import CapabilityBinding, CapabilityId, validate_capability_bindings
from .config import RoutingConfig, SelectorMode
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
    evaluate_routing_with_selector,
)
from .routing import (
    RouteCandidate,
    RoutedCapability,
    RouteDecision,
    RouteDecisionType,
    binding_data_classes,
    governance_filter,
    route_decision,
    route_request,
)
from .selector import (
    SENSITIVE_DATA_CLASSES,
    ModelRouteSelector,
    RouteSelection,
    RouteSelector,
    RoutingModelGateway,
    route_with_selector,
)
from .store import (
    CapabilityBindingStore,
    CapabilityBindingStoreUnavailable,
    ConceptSchemeStore,
    ConceptSchemeStoreUnavailable,
    RoutingConfigStore,
    RoutingConfigStoreUnavailable,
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
    "ModelRouteSelector",
    "RouteCandidate",
    "RouteDecision",
    "RouteDecisionType",
    "RouteSelection",
    "RouteSelector",
    "RoutedCapability",
    "RoutingConfig",
    "RoutingConfigStore",
    "RoutingConfigStoreUnavailable",
    "RoutingEvalCase",
    "RoutingEvalCaseResult",
    "RoutingEvalSetStore",
    "RoutingEvalSetStoreUnavailable",
    "RoutingFeedbackSignal",
    "RoutingFeedbackStore",
    "RoutingFeedbackStoreUnavailable",
    "RoutingModelGateway",
    "RoutingSuggestion",
    "RoutingSuggestionStore",
    "RoutingSuggestionStoreUnavailable",
    "SENSITIVE_DATA_CLASSES",
    "SelectorMode",
    "SuggestionKind",
    "SuggestionStatus",
    "RoutingEvalReport",
    "RoutingEvalSet",
    "RoutingThresholds",
    "Term",
    "binding_data_classes",
    "build_report",
    "capabilities_for_roles",
    "evaluate_routing",
    "evaluate_routing_with_selector",
    "governance_filter",
    "route_decision",
    "route_request",
    "route_with_selector",
    "validate_capability_bindings",
]
