"""SLICE-352: the console kill switch API."""

from __future__ import annotations

from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent.audit import ListAuditSink
from adk_agent.console import build_console_app
from adk_agent.runtime.kill_switch import KillSwitch

AUTH = {"Authorization": "Bearer secret"}


def _agents() -> dict[str, LlmAgent]:
    return {
        "probe": LlmAgent(
            name="probe",
            model="gemini-2.5-pro",
            description="probe agent",
            instruction="x",
        )
    }


def _client(*, roles=("admin",), switch=None, sink=None) -> TestClient:
    return TestClient(
        build_console_app(
            _agents(),
            auth_token="secret",
            roles=list(roles),
            kill_switch=switch,
            audit_sink=sink,
        )
    )


def test_kill_switch_requires_capabilities():
    switch = KillSwitch()
    with _client(roles=["base"], switch=switch) as client:
        read = client.get("/api/ops/killswitch", headers=AUTH)
        write = client.post("/api/ops/killswitch", json={"active": True}, headers=AUTH)
    with _client(roles=["ops"], switch=switch) as client:
        read_only = client.get("/api/ops/killswitch", headers=AUTH)
        denied_write = client.post("/api/ops/killswitch", json={"active": True}, headers=AUTH)

    assert read.status_code == 403
    assert write.status_code == 403
    assert read_only.status_code == 200
    assert denied_write.status_code == 403


def test_trip_and_reset_the_kill_switch():
    sink = ListAuditSink()
    switch = KillSwitch()
    with _client(switch=switch, sink=sink) as client:
        initial = client.get("/api/ops/killswitch", headers=AUTH)
        tripped = client.post(
            "/api/ops/killswitch", json={"active": True, "reason": "drill"}, headers=AUTH
        )
        again = client.post("/api/ops/killswitch", json={"active": True}, headers=AUTH)
        reset = client.post("/api/ops/killswitch", json={"active": False}, headers=AUTH)
        invalid = client.post("/api/ops/killswitch", json={"active": "yes"}, headers=AUTH)

    assert initial.json() == {"active": False, "reason": "", "in_flight": 0}
    assert tripped.status_code == 200
    assert tripped.json() == {"active": True, "reason": "drill", "in_flight": 0, "cancelled": 0}
    assert again.status_code == 200
    assert again.json()["reason"] == "drill"
    assert reset.json() == {"active": False, "reason": "", "in_flight": 0, "cancelled": 0}
    assert invalid.status_code == 400
    assert invalid.json() == {"error": "invalid_request"}
    assert [event.action for event in sink.recent(10)] == [
        "ops.kill_switch",
        "ops.kill_switch",
        "ops.kill_switch",
    ]
    assert [event.target for event in sink.recent(10)] == ["tripped", "tripped", "reset"]


def test_chat_is_refused_while_tripped():
    switch = KillSwitch()
    with _client(switch=switch) as client:
        assert (
            client.post("/api/ops/killswitch", json={"active": True}, headers=AUTH).status_code
            == 200
        )

        response = client.post(
            "/api/chat", json={"agent": "probe", "message": "hello"}, headers=AUTH
        )

    assert response.status_code == 503
    assert response.json() == {"error": "kill_switch_active"}
