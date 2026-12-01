"""SLICE-352: the in-process kill switch."""

from __future__ import annotations

import asyncio

import pytest

from adk_agent.audit import ListAuditSink
from adk_agent.core import Invocation, Principal
from adk_agent.runtime import AgentRuntime, dev_agent_ref
from adk_agent.runtime.kill_switch import KillSwitch, RunBlocked


def _invocation() -> Invocation:
    return Invocation(
        run_id="run-1",
        trace_id="trace-1",
        principal=Principal(tenant="local", subject="user", kind="human", roles=["admin"]),
        agent_ref=dev_agent_ref("probe"),
        input="hello",
    )


def test_kill_switch_blocks_new_runs():
    switch = KillSwitch()
    switch.check()

    assert switch.trip("drill") == 0
    with pytest.raises(RunBlocked):
        switch.check()

    switch.reset()
    switch.check()
    assert switch.active is False


def test_kill_switch_cancels_tracked_tasks():
    async def scenario() -> None:
        switch = KillSwitch()
        started = asyncio.Event()

        async def work() -> None:
            async with switch.track():
                started.set()
                await asyncio.Event().wait()

        task = asyncio.create_task(work())
        await started.wait()
        assert switch.in_flight == 1

        assert switch.trip("drill") == 1
        with pytest.raises(asyncio.CancelledError):
            await task

        assert switch.in_flight == 0

    asyncio.run(scenario())


def test_runtime_audits_a_kill_switch_denial():
    class NeverRunner:
        async def run_async(self, **kwargs):
            raise AssertionError("runner must not be called")
            yield

    sink = ListAuditSink()
    switch = KillSwitch()
    switch.trip("drill")
    runtime = AgentRuntime(NeverRunner(), audit=sink, kill_switch=switch)

    async def scenario() -> None:
        with pytest.raises(RunBlocked):
            await runtime.run(_invocation(), user_id="user", session_id="s1")

    asyncio.run(scenario())

    [event] = sink.recent(1)
    assert event.action == "agent.run"
    assert event.status == "denied"
    assert event.error_code == "kill_switch"


def test_runtime_audits_a_cancellation_after_an_immediate_reset():
    class BlockingRunner:
        def __init__(self) -> None:
            self.started = asyncio.Event()

        async def run_async(self, **kwargs):
            self.started.set()
            await asyncio.Event().wait()
            yield

    sink = ListAuditSink()
    switch = KillSwitch()
    runner = BlockingRunner()
    runtime = AgentRuntime(runner, audit=sink, kill_switch=switch)

    async def scenario() -> None:
        task = asyncio.create_task(runtime.run(_invocation(), user_id="user", session_id="s1"))
        await runner.started.wait()

        switch.trip("drill")
        switch.reset()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    [event] = sink.recent(1)
    assert event.status == "denied"
    assert event.error_code == "kill_switch"


def test_runtime_cancels_and_audits_in_flight_runs():
    class BlockingRunner:
        def __init__(self) -> None:
            self.started = asyncio.Event()

        async def run_async(self, **kwargs):
            self.started.set()
            await asyncio.Event().wait()
            yield

    sink = ListAuditSink()
    switch = KillSwitch()
    runner = BlockingRunner()
    runtime = AgentRuntime(runner, audit=sink, kill_switch=switch)

    async def scenario() -> None:
        task = asyncio.create_task(runtime.run(_invocation(), user_id="user", session_id="s1"))
        await runner.started.wait()

        switch.trip("drill")
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    [event] = sink.recent(1)
    assert event.status == "denied"
    assert event.error_code == "kill_switch"
