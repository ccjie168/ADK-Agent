"""SLICE-410: console routing feedback and bindings inspection (ADR-0066)."""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent import cli
from adk_agent.console import build_console_app
from adk_agent.core import AgentRef
from adk_agent.registry.bindings import FileCapabilityBindingStore
from adk_agent.registry.routing_feedback import FileRoutingFeedbackStore
from adk_agent.semantics import CapabilityBinding, RoutingFeedbackSignal

AUTH = {"Authorization": "Bearer secret"}
_DIGEST = "sha256:" + "a" * 64


def _agents() -> dict[str, LlmAgent]:
    return {
        "probe": LlmAgent(
            name="probe", model="gemini-2.5-pro", description="probe", instruction="x"
        )
    }


def _signal(
    signal_id: str = "sig-old",
    created_at: datetime | None = None,
    **extra: object,
) -> RoutingFeedbackSignal:
    payload: dict[str, object] = {
        "signal_id": signal_id,
        "tenant": "local",
        "utterance": "帮我查订单",
        "kind": "clarify_choice",
        "created_at": created_at or datetime(2026, 9, 1, tzinfo=timezone.utc),
    }
    payload.update(extra)
    return RoutingFeedbackSignal.model_validate(payload)


def _app(tmp_path, *, roles: list[str] | None = None, feedback: bool = True):
    store = FileRoutingFeedbackStore(tmp_path / "feedback") if feedback else None
    return build_console_app(
        _agents(),
        auth_token="secret",
        roles=roles or ["admin"],
        routing_feedback=store,
    )


def _audit(client: TestClient) -> list[dict]:
    response = client.get("/api/audit?limit=50", headers=AUTH)
    assert response.status_code == 200
    return response.json()


def test_post_feedback_uses_caller_tenant_and_audits(tmp_path):
    store = FileRoutingFeedbackStore(tmp_path / "feedback")
    asyncio.run(store.add("local", _signal("sig-old", tenant="local")))
    app = build_console_app(_agents(), auth_token="secret", roles=["admin"], routing_feedback=store)
    with TestClient(app) as client:
        response = client.post(
            "/api/routing/feedback",
            json={
                "utterance": "我要查订单退款",
                "kind": "user_correction",
                "chosen_agent": "refund-agent",
                "expected_agent": "refund-agent",
                "source": "console_chat",
            },
            headers=AUTH,
        )
        assert response.status_code == 200
        data = response.json()
        events = [e for e in _audit(client) if e["action"] == "routing.feedback"]
        stored = asyncio.run(store.list("local"))

    assert data["tenant"] == "local"
    assert data["review_status"] == "pending"
    assert data["kind"] == "user_correction"
    assert data["chosen_agent"] == "refund-agent"
    assert data["created_at"]
    assert [item.signal_id for item in stored] == [data["signal_id"]]
    assert len(events) == 1
    assert events[0]["target"] == "user_correction"
    assert events[0]["args_hash"]
    assert events[0]["result_hash"]


def test_post_feedback_rejects_unknown_fields_and_bad_kind(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        tenant_injection = client.post(
            "/api/routing/feedback",
            json={"utterance": "hi", "kind": "clarify_choice", "tenant": "other"},
            headers=AUTH,
        )
        bad_kind = client.post(
            "/api/routing/feedback",
            json={"utterance": "hi", "kind": "like"},
            headers=AUTH,
        )
        missing_text = client.post(
            "/api/routing/feedback",
            json={"kind": "clarify_choice"},
            headers=AUTH,
        )
        bad_body = client.post("/api/routing/feedback", json=["x"], headers=AUTH)

    assert tenant_injection.status_code == 400
    assert tenant_injection.json() == {"error": "invalid_request"}
    assert bad_kind.status_code == 400
    assert bad_kind.json() == {"error": "invalid_feedback"}
    assert missing_text.status_code == 400
    assert missing_text.json() == {"error": "invalid_feedback"}
    assert bad_body.status_code == 400
    assert bad_body.json() == {"error": "invalid_request"}


def test_post_feedback_requires_store(tmp_path):
    with TestClient(_app(tmp_path, feedback=False)) as client:
        response = client.post(
            "/api/routing/feedback",
            json={"utterance": "hi", "kind": "clarify_choice"},
            headers=AUTH,
        )

    assert response.status_code == 404
    assert response.json() == {"error": "routing_feedback_not_configured"}


def test_get_feedback_requires_semantics_write_and_filters(tmp_path):
    store = FileRoutingFeedbackStore(tmp_path / "feedback")
    asyncio.run(store.add("local", _signal("sig-pending")))
    asyncio.run(
        store.add(
            "local",
            _signal(
                "sig-accepted",
                created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
                review_status="accepted",
            ),
        )
    )
    denied_app = build_console_app(
        _agents(), auth_token="secret", roles=["requester"], routing_feedback=store
    )
    with TestClient(denied_app) as client:
        denied = client.get("/api/routing/feedback", headers=AUTH)
    app = build_console_app(_agents(), auth_token="secret", roles=["admin"], routing_feedback=store)
    with TestClient(app) as client:
        pending = client.get("/api/routing/feedback?status=pending", headers=AUTH)
        accepted = client.get("/api/routing/feedback?status=accepted", headers=AUTH)
        invalid = client.get("/api/routing/feedback?status=bogus", headers=AUTH)
    no_store = build_console_app(_agents(), auth_token="secret", roles=["admin"])
    with TestClient(no_store) as client:
        missing = client.get("/api/routing/feedback", headers=AUTH)

    assert denied.status_code == 403
    assert pending.status_code == 200
    assert [item["signal_id"] for item in pending.json()] == ["sig-pending"]
    assert [item["signal_id"] for item in accepted.json()] == ["sig-accepted"]
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "invalid_request"}
    assert missing.status_code == 404
    assert missing.json() == {"error": "routing_feedback_not_configured"}


def _binding(capability_id: str, concept_id: str) -> CapabilityBinding:
    return CapabilityBinding(
        capability_id=capability_id,
        concept_id=concept_id,
        tool_id=f"tool_{capability_id}",
        agent_ref=AgentRef(id="probe", version="1.0.0", digest=_DIGEST),
    )


def test_get_bindings_lists_tenant_bindings(tmp_path):
    store = FileCapabilityBindingStore(tmp_path / "bindings")
    asyncio.run(store.replace("local", [_binding("order.lookup", "order")]))
    asyncio.run(store.replace("other", [_binding("other.lookup", "other")]))
    app = build_console_app(_agents(), auth_token="secret", roles=["admin"], bindings=store)
    with TestClient(app) as client:
        response = client.get("/api/bindings", headers=AUTH)
    requester_app = build_console_app(
        _agents(), auth_token="secret", roles=["requester"], bindings=store
    )
    with TestClient(requester_app) as client:
        denied = client.get("/api/bindings", headers=AUTH)
    no_store = build_console_app(_agents(), auth_token="secret", roles=["admin"])
    with TestClient(no_store) as client:
        missing = client.get("/api/bindings", headers=AUTH)
    corrupt = FileCapabilityBindingStore(tmp_path / "corrupt")
    bad_path = tmp_path / "corrupt" / "local" / "bindings.json"
    bad_path.parent.mkdir(parents=True)
    bad_path.write_text("{bad", encoding="utf-8")
    broken = build_console_app(_agents(), auth_token="secret", roles=["admin"], bindings=corrupt)
    with TestClient(broken) as client:
        unavailable = client.get("/api/bindings", headers=AUTH)

    assert response.status_code == 200
    assert [item["capability_id"] for item in response.json()] == ["order.lookup"]
    assert denied.status_code == 403
    assert missing.status_code == 404
    assert missing.json() == {"error": "bindings_not_configured"}
    assert unavailable.status_code == 503
    assert unavailable.json() == {"error": "bindings_unavailable"}


def test_get_bindings_requires_ops_read(tmp_path):
    with TestClient(_app(tmp_path, roles=["requester"])) as client:
        response = client.get("/api/bindings", headers=AUTH)

    assert response.status_code == 403
    assert response.json() == {"error": "forbidden"}


def test_console_parser_accepts_routing_feedback_flags():
    parser = cli._build_parser()

    by_dir = parser.parse_args(["console", "--routing-feedback-dir", "/tmp/feedback"])
    by_db = parser.parse_args(["console", "--routing-feedback-db", "postgresql://x"])

    assert by_dir.routing_feedback_dir == "/tmp/feedback"
    assert by_db.routing_feedback_db == "postgresql://x"


def test_routing_feedback_store_flags_are_mutually_exclusive():
    args = argparse.Namespace(routing_feedback_dir="a", routing_feedback_db="postgresql://x")

    with pytest.raises(SystemExit) as raised:
        cli._routing_feedback_store(args)

    assert raised.value.code == 1
