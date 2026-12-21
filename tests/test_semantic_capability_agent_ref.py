"""SLICE-406: capability binding agent_ref and governance fields (ADR-0065)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from adk_agent.core import AgentRef
from adk_agent.semantics import CapabilityBinding, validate_capability_bindings


def _agent_ref(agent_id: str = "support-bot", version: str = "1.0.0") -> AgentRef:
    return AgentRef(id=agent_id, version=version, digest="sha256:" + "a" * 64)


def test_binding_accepts_agent_ref_and_governance_fields():
    binding = CapabilityBinding(
        capability_id="order.lookup",
        concept_id="order",
        tool_id="lookup_order",
        agent_ref=_agent_ref(),
        data_classes=["internal"],
        required_capability="chat.run",
    )

    validate_capability_bindings(
        [binding],
        concept_ids={"order"},
        tool_ids={"lookup_order"},
        agent_refs={"support-bot@1.0.0"},
        require_agent_ref=True,
    )

    assert binding.agent_ref == _agent_ref()
    assert binding.data_classes == ["internal"]
    assert binding.required_capability == "chat.run"


def test_binding_requires_agent_ref_when_required():
    binding = CapabilityBinding(
        capability_id="order.lookup", concept_id="order", tool_id="lookup_order"
    )

    with pytest.raises(ValueError, match="agent_ref"):
        validate_capability_bindings(
            [binding],
            concept_ids={"order"},
            tool_ids={"lookup_order"},
            agent_refs={"support-bot@1.0.0"},
            require_agent_ref=True,
        )


def test_binding_rejects_dangling_agent_ref():
    binding = CapabilityBinding(
        capability_id="order.lookup",
        concept_id="order",
        tool_id="lookup_order",
        agent_ref=_agent_ref(),
    )

    with pytest.raises(ValueError, match="agent"):
        validate_capability_bindings(
            [binding],
            concept_ids={"order"},
            tool_ids={"lookup_order"},
            agent_refs={"other-bot@1.0.0"},
        )


def test_binding_rejects_bad_required_capability():
    with pytest.raises(ValidationError):
        CapabilityBinding(
            capability_id="order.lookup",
            concept_id="order",
            tool_id="lookup_order",
            required_capability="Chat.Run",
        )


def test_binding_rejects_unknown_data_class():
    with pytest.raises(ValidationError):
        CapabilityBinding(
            capability_id="order.lookup",
            concept_id="order",
            tool_id="lookup_order",
            data_classes=["secret"],
        )
