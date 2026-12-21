"""SLICE-408: seed routing eval set meets ADR-0065 thresholds."""

from __future__ import annotations

import json
from pathlib import Path

from adk_agent import cli
from adk_agent.semantics import (
    CapabilityBinding,
    ConceptScheme,
    RoutingEvalSet,
    evaluate_routing,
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


def test_seed_eval_set_meets_thresholds():
    scheme, bindings, eval_set = _load()

    report = evaluate_routing(eval_set, scheme, bindings)

    assert report.passed is True
    assert report.failures == []
    assert report.top1_rate >= report.thresholds.min_top1
    assert report.topk_recall >= report.thresholds.min_topk_recall
    assert report.misroute_rate <= report.thresholds.max_misroute
    assert report.clarify_rate <= report.thresholds.max_clarify
    assert report.nomatch_rate <= report.thresholds.max_nomatch


def test_seed_eval_set_passes_route_eval_cli(capsys):
    cli.main(
        [
            "route-eval",
            str(_SEED_DIR / "routing_eval_set.json"),
            "--scheme",
            str(_SEED_DIR / "concept_scheme.json"),
            "--bindings",
            str(_SEED_DIR / "bindings.json"),
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is True
    assert payload["total"] == 60
    assert payload["misroutes"] == 0
