"""Concept scheme and capability binding storage ports (ADR-0038 / ADR-0065)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from .capability import CapabilityBinding
from .config import RoutingConfig
from .evaluation import RoutingEvalSet
from .feedback import RoutingFeedbackSignal
from .suggestion import RoutingSuggestion
from .terminology import ConceptScheme


class ConceptSchemeStoreUnavailable(Exception):
    """The terminology store cannot be reached or written."""


class ConceptSchemeStore(Protocol):
    async def put(self, tenant: str, scheme: ConceptScheme) -> ConceptScheme: ...
    async def get(self, tenant: str, scheme_id: str) -> ConceptScheme | None: ...
    async def list(self, tenant: str) -> list[ConceptScheme]: ...


class CapabilityBindingStoreUnavailable(Exception):
    """The capability binding store cannot be reached or written."""


class CapabilityBindingStore(Protocol):
    async def replace(
        self, tenant: str, bindings: Sequence[CapabilityBinding]
    ) -> list[CapabilityBinding]: ...
    async def list(self, tenant: str) -> list[CapabilityBinding]: ...
    async def get(self, tenant: str, capability_id: str) -> CapabilityBinding | None: ...


class RoutingFeedbackStoreUnavailable(Exception):
    """The routing feedback store cannot be reached or written."""


class RoutingFeedbackStore(Protocol):
    async def add(self, tenant: str, signal: RoutingFeedbackSignal) -> RoutingFeedbackSignal: ...
    async def list(self, tenant: str) -> list[RoutingFeedbackSignal]: ...
    async def purge_expired(self, tenant: str, before: datetime) -> int: ...


class RoutingSuggestionStoreUnavailable(Exception):
    """The routing suggestion store cannot be reached or written."""


class RoutingSuggestionStore(Protocol):
    async def add(self, tenant: str, suggestion: RoutingSuggestion) -> RoutingSuggestion: ...
    async def save(self, tenant: str, suggestion: RoutingSuggestion) -> RoutingSuggestion: ...
    async def list(self, tenant: str) -> list[RoutingSuggestion]: ...
    async def get(self, tenant: str, suggestion_id: str) -> RoutingSuggestion | None: ...


class RoutingEvalSetStoreUnavailable(Exception):
    """The routing eval set store cannot be reached or written."""


class RoutingEvalSetStore(Protocol):
    async def save(self, tenant: str, eval_set: RoutingEvalSet) -> RoutingEvalSet: ...
    async def current(self, tenant: str, suite_id: str) -> RoutingEvalSet | None: ...


class RoutingConfigStoreUnavailable(Exception):
    """The routing config store cannot be reached or written."""


class RoutingConfigStore(Protocol):
    async def get(self, tenant: str) -> RoutingConfig: ...
    async def put(self, tenant: str, config: RoutingConfig) -> RoutingConfig: ...


__all__ = [
    "CapabilityBindingStore",
    "CapabilityBindingStoreUnavailable",
    "ConceptSchemeStore",
    "ConceptSchemeStoreUnavailable",
    "RoutingConfigStore",
    "RoutingConfigStoreUnavailable",
    "RoutingEvalSetStore",
    "RoutingEvalSetStoreUnavailable",
    "RoutingFeedbackStore",
    "RoutingFeedbackStoreUnavailable",
    "RoutingSuggestionStore",
    "RoutingSuggestionStoreUnavailable",
]
