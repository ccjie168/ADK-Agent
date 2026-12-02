"""SLICE-356: the tool data-class execution boundary (FR-004)."""

from __future__ import annotations

import asyncio

import pytest

from adk_agent.audit import ListAuditSink
from adk_agent.core import (
    AgentRef,
    DataClass,
    Invocation,
    PolicyDecision,
    Principal,
    ToolExecutionRecord,
    ToolExecutionStatus,
    ToolRequest,
)
from adk_agent.tools import FunctionRegistry, FunctionToolGateway, ToolDenied, ToolSpec


class AllowAll:
    async def decide(self, invocation, action, resource):
        return PolicyDecision(decision="allow", reason="allowed", policy_version="v1")


def _invocation(attributes: dict[str, str]) -> Invocation:
    return Invocation(
        run_id="r1",
        trace_id="tr1",
        principal=Principal(tenant="t1", subject="alice", kind="human", attributes=attributes),
        agent_ref=AgentRef(id="bot", version="1", digest="d" * 64),
        input="hi",
    )


def _gateway(*classes: DataClass, calls: list | None = None):
    calls = calls if calls is not None else []

    def handler(**kwargs):
        calls.append(kwargs)
        return {"ok": True}

    sink = ListAuditSink()
    gateway = FunctionToolGateway(
        FunctionRegistry([ToolSpec(tool_id="crm.read", handler=handler, data_classes=classes)]),
        audit=sink,
    )
    return gateway, sink, calls


def _call(gateway, invocation):
    return asyncio.run(gateway.invoke(invocation, ToolRequest(tool_id="crm.read"), AllowAll()))


def test_tool_within_the_data_scope_is_allowed():
    gateway, _sink, calls = _gateway("internal")
    response = _call(gateway, _invocation({"data_classes": "public, internal"}))

    assert response.output == {"ok": True}
    assert calls == [{}]


def test_tool_above_the_data_scope_is_denied():
    gateway, sink, calls = _gateway("confidential")

    with pytest.raises(ToolDenied):
        _call(gateway, _invocation({"data_classes": "public,internal"}))

    assert calls == []
    [event] = sink.recent(1)
    assert event.status == "denied"
    assert event.error_code == "data_class_denied"


def test_missing_scope_keeps_current_behaviour():
    gateway, _sink, calls = _gateway("restricted")

    response = _call(gateway, _invocation({}))

    assert response.output == {"ok": True}
    assert calls == [{}]


def test_tool_without_classes_is_allowed():
    gateway, _sink, calls = _gateway()

    response = _call(gateway, _invocation({"data_classes": "public"}))

    assert response.output == {"ok": True}


def test_scope_attribute_is_parsed_strictly():
    gateway, _sink, _calls = _gateway("internal")

    response = _call(gateway, _invocation({"data_classes": " public , internal , public "}))

    assert response.output == {"ok": True}
    gateway2, _sink2, _calls2 = _gateway("internal")
    with pytest.raises(ToolDenied):
        _call(gateway2, _invocation({"data_classes": "PUBLIC,INTERNAL"}))


class _RecordingPolicy:
    def __init__(self) -> None:
        self.calls = 0

    async def decide(self, invocation, action, resource):
        self.calls += 1
        return PolicyDecision(decision="allow", reason="allowed", policy_version="v1")


class _RecordingStore:
    def __init__(self) -> None:
        self.claims = 0

    async def claim(self, record: ToolExecutionRecord) -> ToolExecutionRecord:
        self.claims += 1
        raise AssertionError("idempotency claim must not run after a data-class denial")

    async def get(
        self, tenant: str, tool_id: str, idempotency_key: str
    ) -> ToolExecutionRecord | None:
        return None

    async def release(self, tenant: str, tool_id: str, idempotency_key: str) -> None:
        raise AssertionError("unexpected release")

    async def finish(
        self,
        tenant: str,
        tool_id: str,
        idempotency_key: str,
        *,
        status: ToolExecutionStatus,
        output: object = None,
        data_classes: list[DataClass] | None = None,
        error_code: str | None = None,
        finished_at: object = None,
    ) -> ToolExecutionRecord:
        raise AssertionError("unexpected finish")


def test_data_class_denial_runs_before_policy_and_idempotency():
    def handler(**kwargs):
        raise AssertionError("handler must not run")

    store = _RecordingStore()
    gateway = FunctionToolGateway(
        FunctionRegistry(
            [
                ToolSpec(
                    tool_id="crm.write",
                    handler=handler,
                    data_classes=("confidential",),
                    write=True,
                    risk_level="L3",
                )
            ]
        ),
        idempotency=store,
    )
    policy = _RecordingPolicy()

    with pytest.raises(ToolDenied):
        asyncio.run(
            gateway.invoke(
                _invocation({"data_classes": "public"}),
                ToolRequest(tool_id="crm.write", idempotency_key="k1"),
                policy,
            )
        )

    assert policy.calls == 0
    assert store.claims == 0


def test_gateway_service_maps_a_data_class_denial_to_403():
    from fastapi.testclient import TestClient

    from adk_agent.core import ToolGatewayRequest, ToolGrant
    from adk_agent.tools.service import build_tool_gateway_app

    def handler(**kwargs):
        raise AssertionError("handler must not run")

    gateway = FunctionToolGateway(
        FunctionRegistry(
            [ToolSpec(tool_id="crm.read", handler=handler, data_classes=("confidential",))]
        )
    )
    app = build_tool_gateway_app(gateway, auth_token="secret", trust_caller_policy=True)
    payload = ToolGatewayRequest(
        invocation=_invocation({"data_classes": "public"}),
        request=ToolRequest(tool_id="crm.read"),
        grants=[ToolGrant(tool_id="crm.read")],
    ).model_dump(mode="json")

    with TestClient(app) as client:
        response = client.post(
            "/v1/invoke",
            json=payload,
            headers={"Authorization": "Bearer secret"},
        )

    assert response.status_code == 403
    assert response.json() == {"error": "tool_denied"}
