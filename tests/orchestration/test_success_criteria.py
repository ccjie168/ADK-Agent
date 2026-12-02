"""SLICE-357: plan steps declare success criteria that the executor enforces (FR-003)."""

from __future__ import annotations

import asyncio
import hashlib
import json
from typing import Any

import pytest
from pydantic import ValidationError

from adk_agent.core import (
    AgentRef,
    Invocation,
    InvocationResult,
    OrchestrationPlan,
    PlanStep,
    Principal,
    RouteWhen,
    SuccessCriteria,
    plan_digest,
)
from adk_agent.orchestration import (
    AgentGrantPolicyEngine,
    PlanExecutionError,
    PlanExecutor,
)

_DIGEST = "d" * 64


class FakeAudit:
    def __init__(self) -> None:
        self.events: list[Any] = []

    async def emit(self, event: Any) -> None:
        self.events.append(event)


class Scripted:
    def __init__(self, texts: list[str]) -> None:
        self.texts = texts
        self.calls = 0

    async def call(self, invocation: Invocation) -> InvocationResult:
        text = self.texts[min(self.calls, len(self.texts) - 1)]
        self.calls += 1
        return InvocationResult(
            run_id=invocation.run_id,
            trace_id=invocation.trace_id,
            agent_ref=invocation.agent_ref,
            text=text,
        )


def _ref(name: str = "worker") -> AgentRef:
    return AgentRef(id=name, version="1.0.0", digest=_DIGEST)


def _parent(text: str = "root input") -> Invocation:
    return Invocation(
        run_id="parent-run",
        trace_id="trace-1",
        principal=Principal(tenant="t1", subject="alice", kind="human"),
        agent_ref=_ref("flow"),
        input=text,
    )


def _step(step_id: str = "a", **overrides: Any) -> PlanStep:
    data: dict[str, Any] = {"id": step_id, "agent_ref": _ref()}
    data.update(overrides)
    return PlanStep(**data)


def _plan(steps: list[PlanStep], strategy: str = "single") -> OrchestrationPlan:
    return OrchestrationPlan(plan_id="flow", version="1.0.0", strategy=strategy, steps=steps)


def _executor(
    recorder: Scripted, agents: list[str], audit: FakeAudit | None = None
) -> PlanExecutor:
    return PlanExecutor(
        {name: recorder.call for name in agents},
        policy=AgentGrantPolicyEngine(agents),
        audit=audit,
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"must_contain": [" "]},
        {"must_contain": ["ok", " ok "]},
        {"must_contain": ["x" * 201]},
        {"must_contain": [f"t{index}" for index in range(11)]},
        {"min_chars": 0},
        {"min_chars": 100001},
    ],
)
def test_success_criteria_reject_invalid_shapes(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SuccessCriteria(**kwargs)


def test_success_criteria_accept_the_boundary_values() -> None:
    criteria = SuccessCriteria(
        must_contain=["x" * 200],
        must_not_contain=[f"t{index}" for index in range(10)],
        min_chars=100000,
    )

    assert criteria.must_contain == ["x" * 200]
    assert len(criteria.must_not_contain) == 10
    assert criteria.min_chars == 100000
    assert SuccessCriteria(min_chars=1).min_chars == 1


def test_success_criteria_check_reports_the_failed_rule() -> None:
    criteria = SuccessCriteria(must_contain=["APPROVED"], must_not_contain=["ERROR"])
    limited = SuccessCriteria(min_chars=20)

    assert criteria.check("APPROVED ticket 42") is None
    assert criteria.check("pending") == "missing_required_text"
    assert criteria.check("APPROVED with ERROR") == "contains_forbidden_text"
    assert limited.check("APPROVED") == "output_too_short"
    assert limited.check("  " + "x" * 20 + "  ") is None


def test_plan_digest_ignores_absent_success_criteria() -> None:
    plan = _plan([_step()])
    payload = plan.model_dump(mode="json")
    for step in payload["steps"]:
        step.pop("success_criteria", None)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    expected = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    assert plan_digest(plan) == expected
    # Digest computed by the pre-slice code at 9e9e993 for this exact plan.
    assert plan_digest(plan) == "c87c9dc388da186f07781bfa8a1d48bc75190138a95e5dfb13e9236053c455d3"  # fmt: skip  # pragma: allowlist secret

    with_criteria = _plan([_step(success_criteria=SuccessCriteria(must_contain=["OK"]))])
    changed = _plan([_step(success_criteria=SuccessCriteria(must_contain=["DONE"]))])
    assert plan_digest(with_criteria) != plan_digest(plan)
    assert plan_digest(changed) != plan_digest(with_criteria)


def test_executor_accepts_output_that_meets_its_criteria() -> None:
    recorder = Scripted(["APPROVED ticket 42"])
    audit = FakeAudit()
    plan = _plan(
        [
            _step(
                success_criteria=SuccessCriteria(
                    must_contain=["APPROVED"], must_not_contain=["ERROR"], min_chars=10
                )
            )
        ]
    )

    result = asyncio.run(_executor(recorder, ["worker"], audit).run(plan, _parent()))

    assert result.outputs == {"a": "APPROVED ticket 42"}
    [event] = [item for item in audit.events if item.action == "orchestration.step"]
    assert event.status == "ok"


def test_executor_rejects_output_that_misses_its_criteria() -> None:
    recorder = Scripted(["pending"])
    audit = FakeAudit()
    plan = _plan([_step(success_criteria=SuccessCriteria(must_contain=["APPROVED"]))])

    with pytest.raises(PlanExecutionError) as info:
        asyncio.run(_executor(recorder, ["worker"], audit).run(plan, _parent()))

    assert info.value.error.error_code == "success_criteria_failed"
    [event] = [item for item in audit.events if item.action == "orchestration.step"]
    assert event.status == "error"
    assert event.error_code == "success_criteria_failed"


def test_criteria_failure_is_retried_within_max_attempts() -> None:
    recorder = Scripted(["pending", "APPROVED ticket 42"])
    audit = FakeAudit()
    plan = _plan(
        [
            _step(
                max_attempts=2,
                success_criteria=SuccessCriteria(must_contain=["APPROVED"]),
            )
        ]
    )

    result = asyncio.run(_executor(recorder, ["worker"], audit).run(plan, _parent()))

    assert recorder.calls == 2
    assert result.outputs == {"a": "APPROVED ticket 42"}
    [retry] = [item for item in audit.events if item.action == "orchestration.retry"]
    assert retry.error_code == "success_criteria_failed"


def test_routing_plan_enforces_step_criteria() -> None:
    recorder = Scripted(["pending"])
    plan = _plan(
        [
            _step(
                "refund",
                route_when=RouteWhen(contains="refund"),
                success_criteria=SuccessCriteria(must_contain=["REFUNDED"]),
            ),
            _step("answer"),
        ],
        strategy="routing",
    )

    with pytest.raises(PlanExecutionError) as info:
        asyncio.run(_executor(recorder, ["worker"]).run(plan, _parent("please refund")))

    assert info.value.error.error_code == "success_criteria_failed"
