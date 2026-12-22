"""SLICE-412: console routing config and selector integration (ADR-0066)."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent.console import build_console_app
from adk_agent.core import AgentRef
from adk_agent.registry.bindings import FileCapabilityBindingStore
from adk_agent.registry.routing_config import FileRoutingConfigStore
from adk_agent.registry.terminology import FileConceptSchemeStore
from adk_agent.semantics import (
    CapabilityBinding,
    Concept,
    ConceptScheme,
    RouteDecision,
    RouteSelection,
    RoutingConfig,
    Term,
)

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
            Concept(concept_id="order", pref_labels=[Term(value="订单", language="zh")]),
            Concept(concept_id="expense", pref_labels=[Term(value="报销", language="zh")]),
            Concept(concept_id="invoice", pref_labels=[Term(value="发票", language="zh")]),
            Concept(concept_id="contract", pref_labels=[Term(value="合同", language="zh")]),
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
        ),
    ]


def _stores(tmp_path, selector: str | None = None):
    terminology = FileConceptSchemeStore(tmp_path / "terminology")
    bindings = FileCapabilityBindingStore(tmp_path / "bindings")
    config = FileRoutingConfigStore(tmp_path / "routing-config")
    asyncio.run(terminology.put("local", _scheme()))
    asyncio.run(bindings.replace("local", _bindings()))
    if selector is not None:
        asyncio.run(config.put("local", RoutingConfig(selector=selector)))
    return terminology, bindings, config


def _app(
    tmp_path,
    *,
    roles: list[str] | None = None,
    selector: str | None = None,
    fake_selector=None,
    with_config: bool = True,
):
    terminology, bindings, config = _stores(tmp_path, selector=selector)
    return build_console_app(
        _agents(),
        auth_token="secret",
        roles=roles or ["admin"],
        terminology=terminology,
        bindings=bindings,
        routing_config=config if with_config else None,
        route_selector=fake_selector,
    )


def _patch_runner(monkeypatch) -> None:
    async def run_async(self, **kwargs):
        for _ in ():
            yield

    monkeypatch.setattr("google.adk.runners.Runner.run_async", run_async)


def _audit(client: TestClient) -> list[dict]:
    response = client.get("/api/audit?limit=100", headers=AUTH)
    assert response.status_code == 200
    return response.json()


class FakeSelector:
    def __init__(self, *, mode: str = "pick_expense", alias: str = "fake-selector") -> None:
        self.mode = mode
        self.alias = alias
        self.calls: list[str] = []

    async def select(
        self,
        text,
        scheme,
        bindings,
        deterministic,
        *,
        capabilities=None,
        data_classes=None,
        domains=(),
        invocation=None,
    ):
        self.calls.append(text)
        if self.mode == "raise":
            raise AssertionError("selector must not be called")
        if self.mode == "fallback":
            return RouteSelection(
                decision=deterministic,
                selector_attempted=True,
                fallback=True,
                model_alias=self.alias,
                cost_usd=0.01,
                latency_ms=3.0,
            )
        selected = next(
            item for item in deterministic.candidates if item.capability_id == "expense.claim"
        )
        return RouteSelection(
            decision=RouteDecision(
                decision="single",
                candidates=list(deterministic.candidates),
                selected=selected,
                reason="model picked",
                selector="model",
                model_alias=self.alias,
            ),
            selector_attempted=True,
            model_alias=self.alias,
            input_tokens=10,
            output_tokens=4,
            cost_usd=0.02,
            latency_ms=5.0,
        )


def test_put_and_get_routing_config_requires_caps_and_audits(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        initial = client.get("/api/routing/config", headers=AUTH)
        saved = client.put("/api/routing/config", json={"selector": "clarify_only"}, headers=AUTH)
        updated = client.get("/api/routing/config", headers=AUTH)
        audits = [e for e in _audit(client) if e["action"] == "routing.config.update"]

    assert initial.status_code == 200
    assert initial.json() == {"selector": "off"}
    assert saved.status_code == 200
    assert saved.json() == {"selector": "clarify_only"}
    assert updated.json() == {"selector": "clarify_only"}
    assert len(audits) == 1
    assert audits[0]["target"] == "selector:clarify_only"
    assert audits[0]["args_hash"]
    assert audits[0]["result_hash"]

    with TestClient(_app(tmp_path, roles=["publisher"])) as client:
        get_ok = client.get("/api/routing/config", headers=AUTH)
        put_denied = client.put("/api/routing/config", json={"selector": "off"}, headers=AUTH)
    assert get_ok.status_code == 200
    assert put_denied.status_code == 403

    with TestClient(_app(tmp_path, roles=["requester"])) as client:
        get_denied = client.get("/api/routing/config", headers=AUTH)
        put_denied = client.put("/api/routing/config", json={"selector": "off"}, headers=AUTH)
    assert get_denied.status_code == 403
    assert put_denied.status_code == 403


def test_routing_config_invalid_body_and_unavailable(tmp_path):
    with TestClient(_app(tmp_path, with_config=False)) as client:
        missing_get = client.get("/api/routing/config", headers=AUTH)
        missing_put = client.put("/api/routing/config", json={"selector": "off"}, headers=AUTH)
    assert missing_get.status_code == 404
    assert missing_get.json()["error"] == "routing_config_not_configured"
    assert missing_put.status_code == 404
    assert missing_put.json()["error"] == "routing_config_not_configured"

    with TestClient(_app(tmp_path)) as client:
        bad_value = client.put("/api/routing/config", json={"selector": "always"}, headers=AUTH)
        extra = client.put(
            "/api/routing/config",
            json={"selector": "off", "extra": 1},
            headers=AUTH,
        )
        not_object = client.put("/api/routing/config", json=["off"], headers=AUTH)
    assert bad_value.status_code == 400
    assert bad_value.json()["error"] == "invalid_routing_config"
    assert extra.status_code == 400
    assert extra.json()["error"] == "invalid_request"
    assert not_object.status_code == 400
    assert not_object.json()["error"] == "invalid_request"

    corrupt = tmp_path / "corrupt"
    path = corrupt / "local" / "routing_config.json"
    path.parent.mkdir(parents=True)
    path.write_text("{bad", encoding="utf-8")

    terminology, bindings, _ = _stores(tmp_path)
    corrupt_app = build_console_app(
        _agents(),
        auth_token="secret",
        roles=["admin"],
        terminology=terminology,
        bindings=bindings,
        routing_config=FileRoutingConfigStore(corrupt),
    )
    with TestClient(corrupt_app) as client:
        broken_get = client.get("/api/routing/config", headers=AUTH)
    assert broken_get.status_code == 503
    assert broken_get.json()["error"] == "routing_config_unavailable"

    blocked = tmp_path / "blocked-root"
    blocked.write_text("not a directory", encoding="utf-8")
    blocked_app = build_console_app(
        _agents(),
        auth_token="secret",
        roles=["admin"],
        terminology=terminology,
        bindings=bindings,
        routing_config=FileRoutingConfigStore(blocked),
    )
    with TestClient(blocked_app) as client:
        broken_put = client.put("/api/routing/config", json={"selector": "off"}, headers=AUTH)
    assert broken_put.status_code == 503
    assert broken_put.json()["error"] == "routing_config_unavailable"


def test_chat_clarify_only_uses_selector_and_audits_model_fields(tmp_path, monkeypatch):
    _patch_runner(monkeypatch)
    selector = FakeSelector()
    app = _app(tmp_path, selector="clarify_only", fake_selector=selector)
    with TestClient(app) as client:
        response = client.post(
            "/api/chat",
            json={"message": "报销这张合同"},
            headers={**AUTH, "X-Trace-Id": "trace-selector-1"},
        )
        decisions = [e for e in _audit(client) if e["action"] == "routing.decision"]

    assert response.status_code == 200
    assert response.json()["agent"] == "expense_agent"
    assert selector.calls == ["报销这张合同"]
    assert decisions[0]["target"] == "single:expense_agent"
    assert decisions[0]["model_alias"] == "fake-selector"
    assert decisions[0]["fallback_count"] == 0


def test_chat_selector_fallback_audits_fallback_count(tmp_path):
    selector = FakeSelector(mode="fallback")
    app = _app(tmp_path, selector="clarify_only", fake_selector=selector)
    with TestClient(app) as client:
        response = client.post(
            "/api/chat",
            json={"message": "报销这张合同"},
            headers=AUTH,
        )
        decisions = [e for e in _audit(client) if e["action"] == "routing.decision"]

    assert response.status_code == 409
    data = response.json()
    assert data["error"] == "agent_ambiguous"
    assert data["decision"]["decision"] == "clarify"
    assert data["decision"]["selector"] == "deterministic"
    assert data["decision"]["model_alias"] is None
    assert selector.calls == ["报销这张合同"]
    assert decisions[0]["model_alias"] == "fake-selector"
    assert decisions[0]["fallback_count"] == 1


def test_chat_off_config_does_not_call_selector(tmp_path):
    selector = FakeSelector(mode="raise")
    app = _app(tmp_path, selector=None, fake_selector=selector)
    with TestClient(app) as client:
        response = client.post(
            "/api/chat",
            json={"message": "报销这张合同"},
            headers=AUTH,
        )
    assert response.status_code == 409
    assert response.json()["error"] == "agent_ambiguous"
    assert selector.calls == []


def test_decide_and_ask_ai_use_selector_when_enabled(tmp_path):
    selector = FakeSelector()
    app = _app(tmp_path, selector="clarify_only", fake_selector=selector)
    with TestClient(app) as client:
        decided = client.post(
            "/api/semantics/decide",
            json={"scheme_id": "services", "text": "报销这张合同"},
            headers=AUTH,
        )
        asked = client.post(
            "/api/ask-ai",
            json={"text": "报销这张合同", "bindings": []},
            headers=AUTH,
        )
        decisions = [e for e in _audit(client) if e["action"] == "routing.decision"]

    assert decided.status_code == 200
    assert decided.json()["decision"] == "single"
    assert decided.json()["selector"] == "model"
    assert decided.json()["model_alias"] == "fake-selector"
    assert decided.json()["selected"]["agent_ref"]["id"] == "expense_agent"
    assert asked.status_code == 200
    assert asked.json()["decision"]["decision"] == "single"
    assert asked.json()["decision"]["selector"] == "model"
    assert selector.calls == ["报销这张合同", "报销这张合同"]
    assert len(decisions) == 2
    assert all(event["model_alias"] == "fake-selector" for event in decisions)


def test_ask_ai_reports_selector_fallback_flag(tmp_path):
    fallback = FakeSelector(mode="fallback")
    fallback_app = _app(tmp_path / "fallback", selector="clarify_only", fake_selector=fallback)
    with TestClient(fallback_app) as client:
        failed_over = client.post(
            "/api/ask-ai",
            json={"text": "报销这张合同", "bindings": []},
            headers=AUTH,
        )
    assert failed_over.status_code == 200
    assert failed_over.json()["decision"]["selector"] == "deterministic"
    assert failed_over.json()["selector_fallback"] is True

    picked = FakeSelector()
    picked_app = _app(tmp_path / "picked", selector="clarify_only", fake_selector=picked)
    with TestClient(picked_app) as client:
        selected = client.post(
            "/api/ask-ai",
            json={"text": "报销这张合同", "bindings": []},
            headers=AUTH,
        )
    assert selected.status_code == 200
    assert selected.json()["decision"]["selector"] == "model"
    assert selected.json()["selector_fallback"] is False
