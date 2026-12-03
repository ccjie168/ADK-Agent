"""Console release-mode state (ADR-0057)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class ReleaseBinding:
    """The invariants a console started from ``--release-ref`` must keep."""

    #: Non-null model pins. Empty means every release left the model unpinned.
    models: frozenset[str]
    #: The shared policy digest, or None when every release has no policy.
    policy_digest: str | None
    #: ``(tenant, agent_id, version)`` -> ``(record digest, artifact digest)``.
    pinned: Mapping[tuple[str, str, str], tuple[str, str]]

    def pinned_digests(self, tenant: str, agent_id: str, version: str) -> tuple[str, str] | None:
        return self.pinned.get((tenant, agent_id, version))


__all__ = ["ReleaseBinding"]
