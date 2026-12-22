"""SLICE-411: console routing suggestion aggregation and review (ADR-0066)."""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent import cli
from adk_agent.console import build_console_app
from adk_agent.registry.bindings import FileCapabilityBindingStore
from adk_agent.registry.routing_eval_sets import FileRoutingEvalSetStore
from adk_agent.registry.routing_feedback import FileRoutingFeedbackStore
from adk_agent.registry.routing_suggestions import FileRoutingSuggestionStore
from adk_agent.registry.terminology import FileConceptSchemeStore
from adk_agent.semantics import (
    Concept,
    ConceptScheme,
    RoutingFeedbackSignal,
    RoutingSuggestion,
    Term,
)

AUTH = {"Authorization": "Bearer secret"}
_DIGEST = "sha256:" + "a" * 64
_NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)


def _agents() -> dict[str, LlmAgent]:
    return {
        "probe": LlmAgent(
            name="probe", model="gemini-2.5-pro", description="probe", instruction="x"
        )
    }


def _signal(signal_id: str, kind: str, **extra: object) -> RoutingFeedbackSignal:
    return RoutingFeedbackSignal.model_validate(
        {
            "signal_id": signal_id,
            "tenant": "local",
            "utterance": f"请求 {signal_id}",
            "kind": kind,
            "created_at": _NOW,
            **extra,
        }
    )


def _binding(capability_id: str = "order.lookup", tool_id: str = "lookup_order") -> dict:
    return {
        "capability_id": capability_id,
        "concept_id": "order",
        "tool_id": tool_id,
        "agent_ref": {"id": "probe", "version": "1.0.0", "digest": _DIGEST},
    }


def _stores(tmp_path):
    terminology = FileConceptSchemeStore(tmp_path / "terminology")
    scheme = ConceptScheme(
        scheme_id="products",
        concepts=[
            Concept(
                concept_id="order",
                pref_labels=[Term(value="订单", language="zh")],
                alt_labels=[Term(value="查订单", language="zh")],
            )
        ],
    )
    asyncio.run(terminology.put("local", scheme))
    bindings = FileCapabilityBindingStore(tmp_path / "bindings")
    asyncio.run(bindings.replace("local", []))
    feedback = FileRoutingFeedbackStore(tmp_path / "feedback")
    suggestions = FileRoutingSuggestionStore(tmp_path / "suggestions")
    routing_eval = FileRoutingEvalSetStore(tmp_path / "eval")
    return terminology, bindings, feedback, suggestions, routing_eval


def _app(tmp_path, *, roles: list[str] | None = None, with_stores: bool = True):
    terminology, bindings, feedback, suggestions, routing_eval = _stores(tmp_path)
    return build_console_app(
        _agents(),
        auth_token="secret",
        roles=roles or ["admin"],
        terminology=terminology if with_stores else None,
        bindings=bindings if with_stores else None,
        routing_feedback=feedback if with_stores else None,
        routing_suggestions=suggestions if with_stores else None,
        routing_eval=routing_eval if with_stores else None,
    )


def _audit(client: TestClient) -> list[dict]:
    response = client.get("/api/audit?limit=100", headers=AUTH)
    assert response.status_code == 200
    return response.json()


def _suggestion(
    suggestion_id: str,
    kind: str,
    payload: dict,
    tenant: str = "local",
    **extra: object,
) -> RoutingSuggestion:
    data: dict[str, object] = {
        "suggestion_id": suggestion_id,
        "tenant": tenant,
        "kind": kind,
        "payload": payload,
        "evidence_signal_ids": ["sig-x"],
        "created_at": _NOW,
    }
    data.update(extra)
    return RoutingSuggestion.model_validate(data)


def test_aggregate_creates_deduped_eval_suggestions(tmp_path):
    terminology, bindings, feedback, suggestions, routing_eval = _stores(tmp_path)
    asyncio.run(
        feedback.add(
            "local",
            _signal("sig-1", "clarify_choice", chosen_agent="order-agent"),
        )
    )
    asyncio.run(
        feedback.add(
            "local",
            _signal(
                "sig-2",
                "user_correction",
                chosen_agent="refund-agent",
                expected_agent="refund-agent",
            ),
        )
    )
    asyncio.run(feedback.add("local", _signal("sig-3", "negative_feedback")))
    app = build_console_app(
        _agents(),
        auth_token="secret",
        roles=["admin"],
        terminology=terminology,
        bindings=bindings,
        routing_feedback=feedback,
        routing_suggestions=suggestions,
        routing_eval=routing_eval,
    )
    with TestClient(app) as client:
        first = client.post("/api/routing/suggestions/aggregate", headers=AUTH)
        second = client.post("/api/routing/suggestions/aggregate", headers=AUTH)

    assert first.status_code == 200
    items = first.json()
    assert len(items) == 2
    assert {item["kind"] for item in items} == {"add_eval_case"}
    assert {item["payload"]["id"] for item in items} == {"fb-sig-1", "fb-sig-2"}
    assert {item["payload"]["expected_agent"] for item in items} == {
        "order-agent",
        "refund-agent",
    }
    assert second.status_code == 200
    assert len(second.json()) == 2
    assert asyncio.run(feedback.list("local"))
    assert asyncio.run(bindings.list("local")) == []


def test_suggestions_require_semantics_write_and_filter(tmp_path):
    routing_suggestions = FileRoutingSuggestionStore(tmp_path / "suggestions")
    asyncio.run(
        routing_suggestions.add(
            "local",
            _suggestion(
                "sug-1",
                "add_label",
                {
                    "scheme_id": "products",
                    "concept_id": "order",
                    "label": "订货单",
                },
            ),
        )
    )
    asyncio.run(
        routing_suggestions.add(
            "local",
            _suggestion(
                "sug-2",
                "add_label",
                {"scheme_id": "products", "concept_id": "order", "label": "货单"},
                status="accepted",
            ),
        )
    )
    denied = build_console_app(
        _agents(),
        auth_token="secret",
        roles=["requester"],
        routing_suggestions=routing_suggestions,
    )
    with TestClient(denied) as client:
        assert client.get("/api/routing/suggestions", headers=AUTH).status_code == 403
        assert client.post("/api/routing/suggestions/aggregate", headers=AUTH).status_code == 403
    app = build_console_app(
        _agents(),
        auth_token="secret",
        roles=["admin"],
        routing_suggestions=routing_suggestions,
    )
    with TestClient(app) as client:
        pending = client.get("/api/routing/suggestions?status=pending", headers=AUTH)
        accepted = client.get("/api/routing/suggestions?status=accepted", headers=AUTH)
        invalid = client.get("/api/routing/suggestions?status=bogus", headers=AUTH)

    assert [item["suggestion_id"] for item in pending.json()] == ["sug-1"]
    assert [item["suggestion_id"] for item in accepted.json()] == ["sug-2"]
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "invalid_request"}


def test_decide_errors_and_not_pending(tmp_path):
    routing_suggestions = FileRoutingSuggestionStore(tmp_path / "suggestions")
    asyncio.run(
        routing_suggestions.add(
            "local",
            _suggestion(
                "sug-done",
                "add_label",
                {"scheme_id": "products", "concept_id": "order", "label": "x"},
                status="accepted",
            ),
        )
    )
    app = build_console_app(
        _agents(),
        auth_token="secret",
        roles=["admin"],
        routing_suggestions=routing_suggestions,
    )
    no_store = build_console_app(_agents(), auth_token="secret", roles=["admin"])
    with TestClient(app) as client:
        missing = client.post(
            "/api/routing/suggestions/nope/decide",
            json={"decision": "accept"},
            headers=AUTH,
        )
        invalid = client.post(
            "/api/routing/suggestions/sug-done/decide",
            json={"decision": "maybe"},
            headers=AUTH,
        )
        extra = client.post(
            "/api/routing/suggestions/sug-done/decide",
            json={"decision": "accept", "extra": 1},
            headers=AUTH,
        )
        not_pending = client.post(
            "/api/routing/suggestions/sug-done/decide",
            json={"decision": "accept"},
            headers=AUTH,
        )
        bad_path = client.post(
            "/api/routing/suggestions/bad%21id/decide",
            json={"decision": "accept"},
            headers=AUTH,
        )
    with TestClient(no_store) as client:
        unconfigured = client.get("/api/routing/suggestions", headers=AUTH)

    assert missing.status_code == 404
    assert missing.json() == {"error": "suggestion_not_found"}
    assert invalid.status_code == 400
    assert extra.status_code == 400
    assert not_pending.status_code == 409
    assert not_pending.json() == {"error": "suggestion_not_pending"}
    assert bad_path.status_code == 404
    assert unconfigured.status_code == 404
    assert unconfigured.json() == {"error": "routing_suggestions_not_configured"}


def test_accept_eval_case_writes_new_version_and_audits(tmp_path):
    terminology, bindings, feedback, suggestions, routing_eval = _stores(tmp_path)
    asyncio.run(
        feedback.add(
            "local",
            _signal("sig-1", "clarify_choice", chosen_agent="order-agent"),
        )
    )
    app = build_console_app(
        _agents(),
        auth_token="secret",
        roles=["admin"],
        terminology=terminology,
        bindings=bindings,
        routing_feedback=feedback,
        routing_suggestions=suggestions,
        routing_eval=routing_eval,
    )
    with TestClient(app) as client:
        created = client.post("/api/routing/suggestions/aggregate", headers=AUTH).json()
        suggestion_id = created[0]["suggestion_id"]
        accepted = client.post(
            f"/api/routing/suggestions/{suggestion_id}/decide",
            json={"decision": "accept"},
            headers=AUTH,
        )
        events = [e for e in _audit(client) if e["action"] == "routing.suggestion.review"]

    assert accepted.status_code == 200
    data = accepted.json()
    assert data["status"] == "accepted"
    assert data["reviewer"] == "console_user"
    assert data["reviewed_at"]
    current = asyncio.run(routing_eval.current("local", "tenant-feedback"))
    assert current is not None
    assert current.version == "1"
    assert [case.id for case in current.cases] == ["fb-sig-1"]
    assert len(events) == 1
    assert events[0]["target"] == "accept:add_eval_case"
    assert events[0]["args_hash"]
    assert events[0]["result_hash"]


def test_reject_suggestion_records_note_and_audit(tmp_path):
    terminology, bindings, feedback, suggestions, routing_eval = _stores(tmp_path)
    asyncio.run(
        feedback.add(
            "local",
            _signal("sig-1", "clarify_choice", chosen_agent="order-agent"),
        )
    )
    app = build_console_app(
        _agents(),
        auth_token="secret",
        roles=["admin"],
        terminology=terminology,
        bindings=bindings,
        routing_feedback=feedback,
        routing_suggestions=suggestions,
        routing_eval=routing_eval,
    )
    with TestClient(app) as client:
        created = client.post("/api/routing/suggestions/aggregate", headers=AUTH).json()
        rejected = client.post(
            f"/api/routing/suggestions/{created[0]['suggestion_id']}/decide",
            json={"decision": "reject", "note": "样本不清晰"},
            headers=AUTH,
        )
        events = [e for e in _audit(client) if e["action"] == "routing.suggestion.review"]

    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["review_note"] == "样本不清晰"
    assert asyncio.run(routing_eval.current("local", "tenant-feedback")) is None
    assert events[0]["target"] == "reject:add_eval_case"


def test_accept_label_and_binding_suggestions(tmp_path):
    terminology, bindings, _feedback, suggestions, routing_eval = _stores(tmp_path)
    asyncio.run(
        suggestions.add(
            "local",
            _suggestion(
                "sug-label",
                "add_label",
                {
                    "scheme_id": "products",
                    "concept_id": "order",
                    "label": "订货单",
                    "label_kind": "alt",
                },
            ),
        )
    )
    asyncio.run(
        suggestions.add(
            "local",
            _suggestion(
                "sug-dup-label",
                "add_label",
                {
                    "scheme_id": "products",
                    "concept_id": "order",
                    "label": "订货单",
                },
            ),
        )
    )
    asyncio.run(suggestions.add("local", _suggestion("sug-bind", "add_binding", _binding())))
    asyncio.run(
        suggestions.add(
            "local",
            _suggestion("sug-dup-bind", "add_binding", _binding(tool_id="other_tool")),
        )
    )
    asyncio.run(
        suggestions.add(
            "local",
            _suggestion(
                "sug-update",
                "update_binding",
                _binding(tool_id="lookup_order_v2"),
            ),
        )
    )
    asyncio.run(
        suggestions.add(
            "local",
            _suggestion("sug-missing", "update_binding", _binding("missing.cap")),
        )
    )
    app = build_console_app(
        _agents(),
        auth_token="secret",
        roles=["admin"],
        terminology=terminology,
        bindings=bindings,
        routing_suggestions=suggestions,
        routing_eval=routing_eval,
    )
    with TestClient(app) as client:
        assert (
            client.post(
                "/api/routing/suggestions/sug-label/decide",
                json={"decision": "accept"},
                headers=AUTH,
            ).status_code
            == 200
        )
        duplicate_label = client.post(
            "/api/routing/suggestions/sug-dup-label/decide",
            json={"decision": "accept"},
            headers=AUTH,
        )
        assert (
            client.post(
                "/api/routing/suggestions/sug-bind/decide",
                json={"decision": "accept"},
                headers=AUTH,
            ).status_code
            == 200
        )
        duplicate_binding = client.post(
            "/api/routing/suggestions/sug-dup-bind/decide",
            json={"decision": "accept"},
            headers=AUTH,
        )
        assert (
            client.post(
                "/api/routing/suggestions/sug-update/decide",
                json={"decision": "accept"},
                headers=AUTH,
            ).status_code
            == 200
        )
        missing_binding = client.post(
            "/api/routing/suggestions/sug-missing/decide",
            json={"decision": "accept"},
            headers=AUTH,
        )

    scheme = asyncio.run(terminology.get("local", "products"))
    assert scheme is not None
    order = next(concept for concept in scheme.concepts if concept.concept_id == "order")
    assert any(label.value == "订货单" for label in order.alt_labels)
    stored_bindings = asyncio.run(bindings.list("local"))
    assert len(stored_bindings) == 1
    assert stored_bindings[0].tool_id == "lookup_order_v2"
    assert duplicate_label.status_code == 409
    assert duplicate_label.json() == {"error": "label_exists"}
    assert duplicate_binding.status_code == 409
    assert duplicate_binding.json() == {"error": "binding_exists"}
    assert missing_binding.status_code == 404
    assert missing_binding.json() == {"error": "binding_not_found"}


def test_decide_invalid_note_does_not_mutate_assets(tmp_path):
    terminology, bindings, feedback, suggestions, routing_eval = _stores(tmp_path)
    asyncio.run(
        suggestions.add(
            "local",
            _suggestion(
                "sug-label",
                "add_label",
                {
                    "scheme_id": "products",
                    "concept_id": "order",
                    "label": "订货单",
                },
            ),
        )
    )
    app = build_console_app(
        _agents(),
        auth_token="secret",
        roles=["admin"],
        terminology=terminology,
        bindings=bindings,
        routing_feedback=feedback,
        routing_suggestions=suggestions,
        routing_eval=routing_eval,
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/routing/suggestions/sug-label/decide",
            json={"decision": "accept", "note": "x" * 501},
            headers=AUTH,
        )

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_request"}
    scheme = asyncio.run(terminology.get("local", "products"))
    assert scheme is not None
    order = next(concept for concept in scheme.concepts if concept.concept_id == "order")
    assert all(label.value != "订货单" for label in order.alt_labels)
    stored = asyncio.run(suggestions.get("local", "sug-label"))
    assert stored is not None
    assert stored.status == "pending"


def test_aggregate_long_signal_id_uses_safe_case_id(tmp_path):
    terminology, bindings, feedback, suggestions, routing_eval = _stores(tmp_path)
    asyncio.run(
        feedback.add(
            "local",
            _signal("s" * 62, "clarify_choice", chosen_agent="order-agent"),
        )
    )
    app = build_console_app(
        _agents(),
        auth_token="secret",
        roles=["admin"],
        terminology=terminology,
        bindings=bindings,
        routing_feedback=feedback,
        routing_suggestions=suggestions,
        routing_eval=routing_eval,
    )
    with TestClient(app) as client:
        aggregated = client.post("/api/routing/suggestions/aggregate", headers=AUTH)
        assert aggregated.status_code == 200
        items = aggregated.json()
        assert len(items) == 1
        case_id = items[0]["payload"]["id"]
        assert case_id.startswith("fb-")
        assert len(case_id) <= 64
        accepted = client.post(
            f"/api/routing/suggestions/{items[0]['suggestion_id']}/decide",
            json={"decision": "accept"},
            headers=AUTH,
        )
        assert accepted.status_code == 200

    current = asyncio.run(routing_eval.current("local", "tenant-feedback"))
    assert current is not None
    assert current.cases[0].id == case_id


def test_console_parser_accepts_suggestion_flags():
    parser = cli._build_parser()

    args = parser.parse_args(
        [
            "console",
            "--routing-suggestions-dir",
            "/tmp/suggestions",
            "--routing-eval-dir",
            "/tmp/eval",
        ]
    )
    by_db = parser.parse_args(["console", "--routing-suggestions-db", "postgresql://x"])

    assert args.routing_suggestions_dir == "/tmp/suggestions"
    assert args.routing_eval_dir == "/tmp/eval"
    assert by_db.routing_suggestions_db == "postgresql://x"


def test_suggestion_store_flags_are_mutually_exclusive():
    args = argparse.Namespace(routing_suggestions_dir="a", routing_suggestions_db="postgresql://x")

    with pytest.raises(SystemExit) as raised:
        cli._routing_suggestions_store(args)

    assert raised.value.code == 1
