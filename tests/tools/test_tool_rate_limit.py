"""SLICE-359: per-tenant tool call rate limits in the function gateway (FR-006)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from adk_agent.core import AgentRef, Invocation, Principal, ToolRequest
from adk_agent.tools import (
    FunctionRegistry,
    FunctionToolGateway,
    GrantPolicyEngine,
    ToolRateLimited,
    ToolSpec,
)

_DIGEST = "d" * 64


class FakeAudit:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def emit(self, event: Any) -> None:
        self.events.append(event)


class Clock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def _invocation(tenant: str = "t1") -> Invocation:
    return Invocation(
        run_id="r1",
        trace_id="tr1",
        principal=Principal(tenant=tenant, subject="alice", kind="human"),
        agent_ref=AgentRef(id="bot", version="1", digest=_DIGEST),
        input="hi",
    )


def _request(tool_id: str = "echo") -> ToolRequest:
    return ToolRequest(tool_id=tool_id)


def _policy(tool_id: str = "echo") -> GrantPolicyEngine:
    from adk_agent.core import ToolGrant

    return GrantPolicyEngine([ToolGrant(tool_id=tool_id)])


def _gateway(spec: ToolSpec, audit: FakeAudit, clock: Clock) -> FunctionToolGateway:
    return FunctionToolGateway(FunctionRegistry([spec]), audit=audit, clock=clock)


def _call(gateway: FunctionToolGateway, tenant: str = "t1") -> Any:
    return asyncio.run(gateway.invoke(_invocation(tenant), _request(), _policy()))


def test_tool_rate_limit_allows_up_to_the_limit() -> None:
    calls: list[int] = []

    def echo(**kwargs: Any) -> dict[str, bool]:
        calls.append(1)
        return {"ok": True}

    clock = Clock()
    gateway = _gateway(
        ToolSpec("echo", echo, max_calls_per_window=2, rate_window_seconds=60),
        FakeAudit(),
        clock,
    )

    first = _call(gateway)
    second = _call(gateway)

    assert first.output == {"ok": True}
    assert second.output == {"ok": True}
    assert len(calls) == 2


def test_tool_rate_limit_denies_the_next_call() -> None:
    calls: list[int] = []
    audit = FakeAudit()

    def echo(**kwargs: Any) -> dict[str, bool]:
        calls.append(1)
        return {"ok": True}

    gateway = _gateway(
        ToolSpec("echo", echo, max_calls_per_window=2, rate_window_seconds=60),
        audit,
        Clock(),
    )
    _call(gateway)
    _call(gateway)

    with pytest.raises(ToolRateLimited) as info:
        _call(gateway)

    assert info.value.retry_after > 0
    assert len(calls) == 2
    event = audit.events[-1]
    assert event.status == "denied"
    assert event.error_code == "tool_rate_limited"


def test_tool_rate_limit_window_rolls_over() -> None:
    clock = Clock()
    gateway = _gateway(
        ToolSpec("echo", lambda **kwargs: "ok", max_calls_per_window=1, rate_window_seconds=30),
        FakeAudit(),
        clock,
    )
    assert _call(gateway).output == "ok"

    with pytest.raises(ToolRateLimited):
        _call(gateway)

    clock.now += 31
    assert _call(gateway).output == "ok"


def test_tool_rate_limit_is_per_tenant() -> None:
    gateway = _gateway(
        ToolSpec("echo", lambda **kwargs: "ok", max_calls_per_window=1, rate_window_seconds=60),
        FakeAudit(),
        Clock(),
    )
    assert _call(gateway, "t1").output == "ok"

    with pytest.raises(ToolRateLimited):
        _call(gateway, "t1")

    assert _call(gateway, "t2").output == "ok"


def test_tools_without_a_limit_are_unaffected() -> None:
    gateway = _gateway(ToolSpec("echo", lambda **kwargs: "ok"), FakeAudit(), Clock())

    for _ in range(10):
        assert _call(gateway).output == "ok"


def test_rate_limit_denial_maps_to_429() -> None:
    from fastapi.testclient import TestClient

    from adk_agent.core import ToolGatewayRequest, ToolGrant
    from adk_agent.tools.service import build_tool_gateway_app

    gateway = FunctionToolGateway(
        FunctionRegistry([ToolSpec("echo", lambda **kwargs: "ok", max_calls_per_window=1)]),
        clock=Clock(),
    )
    app = build_tool_gateway_app(gateway, auth_token="secret", trust_caller_policy=True)
    payload = ToolGatewayRequest(
        invocation=_invocation(),
        request=_request(),
        grants=[ToolGrant(tool_id="echo")],
    ).model_dump(mode="json")

    with TestClient(app) as client:
        first = client.post("/v1/invoke", json=payload, headers={"Authorization": "Bearer secret"})
        second = client.post("/v1/invoke", json=payload, headers={"Authorization": "Bearer secret"})

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json() == {"error": "tool_rate_limited"}
    assert int(second.headers["Retry-After"]) >= 1


def test_tool_spec_rejects_invalid_rate_limits() -> None:
    handler = lambda **kwargs: "ok"  # noqa: E731
    with pytest.raises(ValueError):
        ToolSpec("echo", handler, max_calls_per_window=0)
    with pytest.raises(ValueError):
        ToolSpec("echo", handler, max_calls_per_window=-1)
    with pytest.raises(ValueError):
        ToolSpec("echo", handler, max_calls_per_window=1.5)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        ToolSpec("echo", handler, max_calls_per_window=True)
    with pytest.raises(ValueError):
        ToolSpec("echo", handler, rate_window_seconds=0)
    with pytest.raises(ValueError):
        ToolSpec("echo", handler, rate_window_seconds=-1)
    with pytest.raises(ValueError):
        ToolSpec("echo", handler, rate_window_seconds=float("inf"))
    with pytest.raises(ValueError):
        ToolSpec("echo", handler, rate_window_seconds=float("nan"))
    with pytest.raises(ValueError):
        ToolSpec("echo", handler, rate_window_seconds=10**400)  # type: ignore[arg-type]
    assert ToolSpec("echo", handler, max_calls_per_window=1, rate_window_seconds=0.5)
