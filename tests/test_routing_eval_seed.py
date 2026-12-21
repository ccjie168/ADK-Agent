"""SLICE-407: hand-labelled seed routing evaluation set (ADR-0065)."""

from __future__ import annotations

import json
from pathlib import Path

from adk_agent.semantics import (
    CapabilityBinding,
    ConceptScheme,
    RoutingEvalSet,
    validate_capability_bindings,
)

_SEED_DIR = Path(__file__).resolve().parents[1] / "examples" / "semantics"


def _load() -> tuple[ConceptScheme, list[CapabilityBinding], RoutingEvalSet]:
    scheme = ConceptScheme.model_validate_json(
        (_SEED_DIR / "concept_scheme.json").read_text(encoding="utf-8")
    )
    raw_bindings = json.loads((_SEED_DIR / "bindings.json").read_text(encoding="utf-8"))
    bindings = [CapabilityBinding.model_validate(item) for item in raw_bindings]
    eval_set = RoutingEvalSet.model_validate_json(
        (_SEED_DIR / "routing_eval_set.json").read_text(encoding="utf-8")
    )
    return scheme, bindings, eval_set


def test_seed_scheme_and_bindings_validate():
    scheme, bindings, eval_set = _load()
    concept_ids = {concept.concept_id for concept in scheme.concepts}
    tool_ids = {binding.tool_id for binding in bindings}
    agent_refs = {
        f"{binding.agent_ref.id}@{binding.agent_ref.version}"
        for binding in bindings
        if binding.agent_ref is not None
    }

    validate_capability_bindings(
        bindings,
        concept_ids=concept_ids,
        tool_ids=tool_ids,
        agent_refs=agent_refs,
        require_agent_ref=True,
    )

    expected_agents = {case.expected_agent for case in eval_set.cases}
    assert expected_agents <= {binding.agent_ref.id for binding in bindings if binding.agent_ref}


def test_seed_eval_set_loads_and_covers_five_scenarios():
    _, _, eval_set = _load()

    assert len(eval_set.cases) >= 50
    prefixes = {case.id.split("-", 1)[0] for case in eval_set.cases}
    assert prefixes == {"cs", "ct", "ex", "on", "pr"}
    assert len({case.id for case in eval_set.cases}) == len(eval_set.cases)
