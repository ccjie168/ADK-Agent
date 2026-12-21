"""Capability identifiers and their binding to concepts, tools, and agents (ADR-0038 / ADR-0065)."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from ..core import AgentRef, DataClass

CapabilityId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*$")]


class CapabilityBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    capability_id: CapabilityId
    concept_id: str = Field(min_length=1)
    tool_id: str = Field(min_length=1)
    agent_ref: AgentRef | None = None
    data_classes: list[DataClass] | None = None
    required_capability: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_.-]{0,63}$")


def validate_capability_bindings(
    bindings: Sequence[CapabilityBinding],
    *,
    concept_ids: Collection[str],
    tool_ids: Collection[str],
    agent_refs: Collection[str] | None = None,
    require_agent_ref: bool = False,
) -> None:
    """Reject duplicate capability ids or references to missing concepts/tools/agents."""
    seen: set[str] = set()
    for binding in bindings:
        if binding.capability_id in seen:
            raise ValueError(f"duplicate capability id {binding.capability_id!r}")
        seen.add(binding.capability_id)
        if binding.concept_id not in concept_ids:
            raise ValueError(
                f"capability {binding.capability_id!r} references missing concept "
                f"{binding.concept_id!r}"
            )
        if binding.tool_id not in tool_ids:
            raise ValueError(
                f"capability {binding.capability_id!r} references missing tool {binding.tool_id!r}"
            )
        if require_agent_ref and binding.agent_ref is None:
            raise ValueError(f"capability {binding.capability_id!r} requires an agent_ref")
        if agent_refs is not None and binding.agent_ref is not None:
            target = f"{binding.agent_ref.id}@{binding.agent_ref.version}"
            if target not in agent_refs:
                raise ValueError(
                    f"capability {binding.capability_id!r} references missing agent {target!r}"
                )


__all__ = ["CapabilityBinding", "CapabilityId", "validate_capability_bindings"]
