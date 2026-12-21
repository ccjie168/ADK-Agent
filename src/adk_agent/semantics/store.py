"""Concept scheme and capability binding storage ports (ADR-0038 / ADR-0065)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from .capability import CapabilityBinding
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


__all__ = [
    "CapabilityBindingStore",
    "CapabilityBindingStoreUnavailable",
    "ConceptSchemeStore",
    "ConceptSchemeStoreUnavailable",
]
