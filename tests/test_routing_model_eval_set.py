"""SLICE-412: extended model-selector eval set (ADR-0066)."""

from __future__ import annotations

import json
from pathlib import Path

from adk_agent.semantics import CapabilityBinding, ConceptScheme, RoutingEvalSet

_ROOT = Path(__file__).resolve().parents[1] / "examples" / "semantics"


def test_model_eval_set_loads_and_covers_scenarios():
    eval_set = RoutingEvalSet.model_validate(
        json.loads((_ROOT / "routing_eval_set_model.json").read_text(encoding="utf-8"))
    )
    scheme = ConceptScheme.model_validate(
        json.loads((_ROOT / "concept_scheme.json").read_text(encoding="utf-8"))
    )
    bindings = [
        CapabilityBinding.model_validate(item)
        for item in json.loads((_ROOT / "bindings.json").read_text(encoding="utf-8"))
    ]

    assert eval_set.suite_id == "enterprise-services-routing-model"
    assert len(eval_set.cases) == 20
    prefixes = {case.id.split("-", 1)[0] for case in eval_set.cases}
    assert {"para", "amb", "none", "neg", "gov"} <= prefixes
    assert len({case.id for case in eval_set.cases}) == len(eval_set.cases)
    agents = {case.expected_agent for case in eval_set.cases}
    assert agents <= {binding.agent_ref.id for binding in bindings if binding.agent_ref}
    concept_ids = {concept.concept_id for concept in scheme.concepts}
    assert {binding.concept_id for binding in bindings} <= concept_ids
    assert any(case.roles for case in eval_set.cases)
    assert any(case.id.startswith("none-") for case in eval_set.cases)
