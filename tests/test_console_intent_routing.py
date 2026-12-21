"""SLICE-409: console entry points wired to intent routing and audit (ADR-0065)."""

from __future__ import annotations

import argparse
import asyncio

import pytest
from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent import cli
from adk_agent.console import build_console_app
from adk_agent.core import AgentRef, Principal
from adk_agent.registry.bindings import FileCapabilityBindingStore
from adk_agent.registry.terminology import FileConceptSchemeStore
from adk_agent.semantics import CapabilityBinding, Concept, ConceptScheme, Term

AUTH = {"Authorization": "Bearer secret"}
_DIGEST = "sha256:" + "a" * 64


def _agent(name: str) -> LlmAgent:
    return LlmAgent(name=name, model="gemini-2.5-pro", description=name, instruction="x")


def _agents() -> dict[str, LlmAgent]:
    return {
        "order_agent": _agent("order_agent"),
        "expense_agent": _agent("expense_agent"),
        "invoice_agent": _agent("invoice_agent"),
        "contract_agent": _agent("contract_agent"),
    }


def _ref(agent: str) -> AgentRef:
    return AgentRef(id=agent, version="1.0.0", digest=_DIGEST)


def _scheme() -> ConceptScheme:
    return ConceptScheme(
        scheme_id="services",
        concepts=[
            Concept(
                concept_id="order",
                pref_labels=[Term(value="订单", language="zh")],
            ),
            Concept(
                concept_id="expense",
                pref_labels=[Term(value="报销", language="zh")],
            ),
            Concept(
                concept_id="invoice",
                pref_labels=[Term(value="发票", language="zh")],
            ),
            Concept(
                concept_id="contract",
                pref_labels=[Term(value="合同", language="zh")],
            ),
        ],
    )


def _bindings() -> list[CapabilityBinding]:
    return [
        CapabilityBinding(
            capability_id="order.lookup",
            concept_id="order",
            tool_id="lookup_order",
            agent_ref=_ref("order_agent"),
        ),
        CapabilityBinding(
            capability_id="expense.claim",
            concept_id="expense",
            tool_id="submit_expense",
            agent_ref=_ref("expense_agent"),
        ),
        CapabilityBinding(
            capability_id="invoice.track",
            concept_id="invoice",
            tool_id="track_invoice",
            agent_ref=_ref("invoice_agent"),
        ),
        CapabilityBinding(
            capability_id="contract.review",
            concept_id="contract",
            tool_id="review_contract",
            agent_ref=_ref("contract_agent"),
            data_classes=["confidential"],
            required_capability="ops.read",
        ),
    ]


def _stores(tmp_path):
    terminology = FileConceptSchemeStore(tmp_path / "terminology")
    bindings = FileCapabilityBindingStore(tmp_path / "bindings")
    asyncio.run(terminology.put("local", _scheme()))
    asyncio.run(bindings.replace("local", _bindings()))
    return terminology, bindings


def _app(tmp_path, *, roles: list[str] | None = None):
    terminology, bindings = _stores(tmp_path)
    return build_console_app(
        _agents(),
        auth_token="secret",
        roles=roles or ["admin"],
        terminology=terminology,
        bindings=bindings,
    )


def _patch_runner(monkeypatch) -> None:
    async def run_async(self, **kwargs):
        for _ in ():
            yield

    monkeypatch.setattr("google.adk.runners.Runner.run_async", run_async)


def _audit(client: TestClient) -> list[dict]:
    response = client.get("/api/audit?limit=50", headers=AUTH)
    assert response.status_code == 200
    return response.json()


def test_chat_without_agent_routes_to_bound_agent(tmp_path, monkeypatch):
    _patch_runner(monkeypatch)
    with TestClient(_app(tmp_path)) as client:
        response = client.post(
            "/api/chat",
            json={"message": "帮我查订单"},
            headers={**AUTH, "X-Trace-Id": "trace-route-1"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["agent"] == "order_agent"
        decisions = [e for e in _audit(client) if e["action"] == "routing.decision"]

    assert len(decisions) == 1
    assert decisions[0]["target"] == "single:order_agent"
    assert decisions[0]["trace_id"] == "trace-route-1"
    assert decisions[0]["args_hash"]
    assert decisions[0]["result_hash"]


def test_chat_explicit_agent_skips_routing(tmp_path, monkeypatch):
    _patch_runner(monkeypatch)
    with TestClient(_app(tmp_path)) as client:
        response = client.post(
            "/api/chat",
            json={"agent": "order_agent", "message": "今天天气怎么样"},
            headers=AUTH,
        )
        assert response.status_code == 200
        assert response.json()["agent"] == "order_agent"
        actions = [e["action"] for e in _audit(client)]

    assert "routing.decision" not in actions
    assert "agent.run" in actions


def test_chat_ambiguous_route_returns_candidates(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        response = client.post(
            "/api/chat",
            json={"message": "报销这张发票"},
            headers=AUTH,
        )
        assert response.status_code == 409
        data = response.json()
        decisions = [e for e in _audit(client) if e["action"] == "routing.decision"]

    assert data["error"] == "agent_ambiguous"
    assert data["decision"]["decision"] == "clarify"
    assert {item["agent_ref"]["id"] for item in data["decision"]["candidates"]} == {
        "expense_agent",
        "invoice_agent",
    }
    assert decisions[0]["target"] == "clarify"


def test_chat_no_route_returns_400(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        response = client.post(
            "/api/chat",
            json={"message": "今天天气怎么样"},
            headers=AUTH,
        )

    assert response.status_code == 400
    assert response.json()["error"] == "no_agent_route"
    assert response.json()["decision"]["decision"] == "none"


def test_chat_route_applies_governance_filter(tmp_path):
    with TestClient(_app(tmp_path, roles=["requester"])) as client:
        response = client.post(
            "/api/chat",
            json={"message": "帮我审合同"},
            headers=AUTH,
        )

    assert response.status_code == 400
    assert response.json()["error"] == "no_agent_route"
    assert response.json()["decision"]["decision"] == "fallback"


def test_semantics_decide_endpoint_applies_data_class_filter(tmp_path):
    attributes = {"data_classes": "public"}

    async def inject_principal(request, call_next):
        request.state.principal = Principal(
            tenant="local",
            subject="user-1",
            kind="human",
            roles=["operator"],
            attributes=dict(attributes),
        )
        return await call_next(request)

    app = _app(tmp_path, roles=["operator"])
    app.middleware("http")(inject_principal)
    with TestClient(app) as client:
        denied = client.post(
            "/api/semantics/decide",
            json={"scheme_id": "services", "text": "帮我审合同"},
            headers=AUTH,
        )
        attributes["data_classes"] = "confidential"
        allowed = client.post(
            "/api/semantics/decide",
            json={"scheme_id": "services", "text": "帮我审合同"},
            headers=AUTH,
        )

    assert denied.status_code == 200
    assert denied.json()["decision"] == "fallback"
    assert allowed.status_code == 200
    assert allowed.json()["decision"] == "single"
    assert allowed.json()["selected"]["agent_ref"]["id"] == "contract_agent"


def test_ask_ai_returns_decision_and_uses_stored_bindings(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        response = client.post(
            "/api/ask-ai",
            json={"text": "帮我查订单", "bindings": []},
            headers=AUTH,
        )
        assert response.status_code == 200
        data = response.json()
        decisions = [e for e in _audit(client) if e["action"] == "routing.decision"]

    assert data["scheme_id"] == "services"
    assert len(data["hits"]) == 1
    assert data["hits"][0]["tool_id"] == "lookup_order"
    assert data["decision"]["decision"] == "single"
    assert data["decision"]["selected"]["agent_ref"]["id"] == "order_agent"
    assert decisions[0]["target"] == "single:order_agent"


def test_import_bindings_requires_semantics_write(tmp_path):
    with TestClient(_app(tmp_path, roles=["requester"])) as client:
        response = client.post(
            "/api/import/bindings",
            json=[
                {
                    "capability_id": "order.lookup",
                    "concept_id": "order",
                    "tool_id": "lookup_order",
                    "agent_ref": {
                        "id": "order_agent",
                        "version": "1.0.0",
                        "digest": _DIGEST,
                    },
                }
            ],
            headers=AUTH,
        )

    assert response.status_code == 403
    assert response.json() == {"error": "forbidden"}


def test_import_bindings_validates_agent_ref_and_concept(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        missing_agent = client.post(
            "/api/import/bindings",
            json=[
                {
                    "capability_id": "order.lookup",
                    "concept_id": "order",
                    "tool_id": "lookup_order",
                }
            ],
            headers=AUTH,
        )
        unknown_concept = client.post(
            "/api/import/bindings",
            json=[
                {
                    "capability_id": "order.lookup",
                    "concept_id": "missing",
                    "tool_id": "lookup_order",
                    "agent_ref": {
                        "id": "order_agent",
                        "version": "1.0.0",
                        "digest": _DIGEST,
                    },
                }
            ],
            headers=AUTH,
        )
        valid = client.post(
            "/api/import/bindings",
            json=[
                {
                    "capability_id": "order.lookup",
                    "concept_id": "order",
                    "tool_id": "lookup_order",
                    "agent_ref": {
                        "id": "order_agent",
                        "version": "1.0.0",
                        "digest": _DIGEST,
                    },
                }
            ],
            headers=AUTH,
        )
        actions = [e["action"] for e in _audit(client)]

    assert missing_agent.status_code == 400
    assert missing_agent.json() == {"error": "invalid_binding"}
    assert unknown_concept.status_code == 400
    assert unknown_concept.json() == {"error": "invalid_binding"}
    assert valid.status_code == 200
    assert valid.json()[0]["capability_id"] == "order.lookup"
    assert "bindings.import" in actions


def test_chat_stream_without_agent_routes(tmp_path, monkeypatch):
    _patch_runner(monkeypatch)
    with (
        TestClient(_app(tmp_path)) as client,
        client.stream(
            "POST",
            "/api/chat/stream",
            json={"message": "帮我查订单"},
            headers=AUTH,
        ) as response,
    ):
        assert response.status_code == 200
        body = "".join(response.iter_text())

    assert "event: done" in body
    assert '"agent": "order_agent"' in body


def test_console_parser_accepts_bindings_flags():
    parser = cli._build_parser()

    by_dir = parser.parse_args(["console", "--bindings-dir", "/tmp/bindings"])
    by_db = parser.parse_args(["console", "--bindings-db", "postgresql://x"])

    assert by_dir.bindings_dir == "/tmp/bindings"
    assert by_db.bindings_db == "postgresql://x"


def test_bindings_store_flags_are_mutually_exclusive():
    args = argparse.Namespace(bindings_dir="a", bindings_db="postgresql://x")

    with pytest.raises(SystemExit) as raised:
        cli._bindings_store(args)

    assert raised.value.code == 1


def test_ask_ai_no_scheme_audits_routing_decision(tmp_path):
    terminology = FileConceptSchemeStore(tmp_path / "terminology")
    bindings = FileCapabilityBindingStore(tmp_path / "bindings")
    app = build_console_app(
        _agents(),
        auth_token="secret",
        roles=["admin"],
        terminology=terminology,
        bindings=bindings,
    )
    with TestClient(app) as client:
        response = client.post(
            "/api/ask-ai",
            json={"text": "帮我查订单", "bindings": []},
            headers=AUTH,
        )
        assert response.status_code == 200
        data = response.json()
        decisions = [e for e in _audit(client) if e["action"] == "routing.decision"]

    assert data["hits"] == []
    assert data["scheme_id"] is None
    assert data["decision"]["decision"] == "none"
    assert len(decisions) == 1
    assert decisions[0]["target"] == "none"
