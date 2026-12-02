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
