"""SLICE-360: task feedback storage and export for the evaluation loop (FR-015)."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from adk_agent import cli
from adk_agent.audit import ListAuditSink
from adk_agent.core import FeedbackRecord, Principal
from adk_agent.registry import FileFeedbackStore, FileTaskStore
from adk_agent.tasks_service import TaskOutcome, build_task_app

AUTH_T1 = {"Authorization": "Bearer t1"}
AUTH_T2 = {"Authorization": "Bearer t2"}


class EchoExecutor:
    async def __call__(self, record) -> TaskOutcome:
        return TaskOutcome(text=f"echo:{record.input}")


class BlockingExecutor:
    async def __call__(self, record):
        await asyncio.Event().wait()


class FakeProvider:
    async def resolve(self, credential: str) -> Principal:
        return Principal(tenant=credential, subject="user", kind="human")


class SubjectProvider:
    async def resolve(self, credential: str) -> Principal:
        return Principal(tenant="t1", subject=credential, kind="human")


def _client(tmp_path, executor=None, *, oidc=None, sink=None, feedback=True):
    app = build_task_app(
        executor or EchoExecutor(),
        FileTaskStore(tmp_path / "tasks"),
        agents=["demo"],
        host="127.0.0.1",
        allow_unauthenticated=oidc is None,
        oidc=oidc,
        roles=["requester"],
        audit=sink,
        feedback=FileFeedbackStore(tmp_path / "feedback") if feedback else None,
    )
    return TestClient(app)


def _wait(client, task_id, headers=None, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        payload = client.get(f"/v1/tasks/{task_id}", headers=headers).json()
        if payload["status"] in ("COMPLETED", "FAILED_FINAL", "CANCELLED"):
            return payload
        time.sleep(0.02)
    raise AssertionError(f"task {task_id} did not finish")


def _completed(client, headers=None) -> str:
    created = client.post("/v1/tasks", json={"agent": "demo", "input": "hello"}, headers=headers)
    task_id = created.json()["task_id"]
    assert _wait(client, task_id, headers)["status"] == "COMPLETED"
    return task_id


def _feedback(client, task_id, body, headers=None):
    return client.post(f"/v1/tasks/{task_id}/feedback", json=body, headers=headers)


def test_feedback_requires_an_associated_task(tmp_path):
    with _client(tmp_path, oidc=FakeProvider()) as client:
        missing = _feedback(client, "missing", {"score": 5}, AUTH_T1)
        task_id = _completed(client, AUTH_T1)
        cross_tenant = _feedback(client, task_id, {"score": 5}, AUTH_T2)

    assert missing.status_code == 404
    assert missing.json() == {"error": "task_not_found"}
    assert cross_tenant.status_code == 404
    assert cross_tenant.json() == {"error": "task_not_found"}


def test_feedback_rejects_a_task_without_a_result(tmp_path):
    with _client(tmp_path, BlockingExecutor()) as client:
        created = client.post("/v1/tasks", json={"agent": "demo", "input": "wait"})
        task_id = created.json()["task_id"]

        response = _feedback(client, task_id, {"score": 5})

    assert response.status_code == 409
    assert response.json() == {"error": "task_not_completed"}


def test_feedback_is_stored_and_listed_for_the_agent(tmp_path):
    with _client(tmp_path, oidc=FakeProvider()) as client:
        task_id = _completed(client, AUTH_T1)
        posted = _feedback(client, task_id, {"score": 4, "comment": "useful"}, AUTH_T1)
        listed = client.get("/v1/feedback?agent=demo", headers=AUTH_T1)
        other_tenant = client.get("/v1/feedback?agent=demo", headers=AUTH_T2)
        other_agent = client.get("/v1/feedback?agent=other", headers=AUTH_T1)

    assert posted.status_code == 201
    body = posted.json()
    assert body["task_id"] == task_id
    assert body["agent"] == "demo"
    assert body["channel"] == "api"
    assert body["score"] == 4
    assert body["comment"] == "useful"
    assert body["feedback_id"]

    [record] = listed.json()
    assert record == body
    assert other_tenant.json() == []
    assert other_agent.json() == []


def test_feedback_validates_score_and_comment(tmp_path):
    with _client(tmp_path) as client:
        task_id = _completed(client)

        invalid = [
            _feedback(client, task_id, {"score": 0}),
            _feedback(client, task_id, {"score": 6}),
            _feedback(client, task_id, {"score": True}),
            _feedback(client, task_id, {"score": "3"}),
            _feedback(client, task_id, {"score": 3.0}),
            _feedback(client, task_id, {"score": 5, "comment": "x" * 2001}),
            _feedback(client, task_id, {}),
        ]
        low = _feedback(client, task_id, {"score": 1})
        high = _feedback(client, task_id, {"score": 5, "comment": "x" * 2000})

    assert [response.status_code for response in invalid] == [400] * len(invalid)
    assert all(response.json() == {"error": "invalid_request"} for response in invalid)
    assert low.status_code == 201
    assert high.status_code == 201
    assert len(high.json()["comment"]) == 2000


def test_feedback_requires_a_configured_store(tmp_path):
    with _client(tmp_path, feedback=False) as client:
        task_id = _completed(client)

        posted = _feedback(client, task_id, {"score": 5})
        listed = client.get("/v1/feedback")

    assert posted.status_code == 404
    assert posted.json() == {"error": "feedback_not_configured"}
    assert listed.status_code == 404
    assert listed.json() == {"error": "feedback_not_configured"}


def test_feedback_list_limit_is_bounded(tmp_path):
    with _client(tmp_path) as client:
        responses = [client.get(f"/v1/feedback?limit={value}") for value in ("0", "1001", "abc")]
        lowest = client.get("/v1/feedback?limit=1")
        highest = client.get("/v1/feedback?limit=1000")

    assert [response.status_code for response in responses] == [400, 400, 400]
    assert all(response.json() == {"error": "invalid_request"} for response in responses)
    assert lowest.status_code == 200
    assert highest.status_code == 200


def test_feedback_audit_does_not_record_the_comment(tmp_path):
    sink = ListAuditSink()
    comment = "customer SSN 123-45-6789"
    alice = {"Authorization": "Bearer alice"}
    bob = {"Authorization": "Bearer bob"}
    with _client(tmp_path, oidc=SubjectProvider(), sink=sink) as client:
        task_id = _completed(client, alice)
        first = _feedback(client, task_id, {"score": 3, "comment": comment}, bob)
        second = _feedback(client, task_id, {"score": 1, "comment": comment}, bob)

    assert first.status_code == 201
    assert second.status_code == 201
    events = [item for item in sink.recent(10) if item.action == "feedback.recorded"]
    assert len(events) == 2
    assert all(event.target == task_id for event in events)
    assert all(event.principal.subject == "bob" for event in events)
    assert len({event.args_hash for event in events}) == 2
    dumped = json.dumps([event.model_dump(mode="json") for event in events])
    assert comment not in dumped
    assert "123-45-6789" not in dumped


def test_file_feedback_store_round_trips_and_scopes_tenants(tmp_path):
    store = FileFeedbackStore(tmp_path / "feedback")
    now = datetime.now(timezone.utc)

    def record(tenant, agent, feedback_id, *, created):
        return FeedbackRecord(
            feedback_id=feedback_id,
            tenant=tenant,
            task_id="task-1",
            agent=agent,
            channel="api",
            score=5,
            comment="c",
            created_at=created,
        )

    store.add(record("t1", "a", "f1", created=now - timedelta(minutes=1)))
    store.add(record("t1", "b", "f2", created=now))
    store.add(record("t2", "a", "f3", created=now))

    assert [item.feedback_id for item in store.list("t1")] == ["f2", "f1"]
    assert [item.feedback_id for item in store.list("t1", agent="a")] == ["f1"]
    assert [item.feedback_id for item in store.list("t2")] == ["f3"]
    assert [item.feedback_id for item in store.list("t1", limit=1)] == ["f2"]

    foreign = record("t2", "a", "f4", created=now)
    (tmp_path / "feedback" / "t1" / "f4.json").write_text(
        foreign.model_dump_json(), encoding="utf-8"
    )
    assert [item.feedback_id for item in store.list("t1")] == ["f2", "f1"]


def test_serve_tasks_wires_the_feedback_store(tmp_path, monkeypatch):
    captured: dict = {}

    class DummyAgent:
        name = "demo"

    monkeypatch.setattr(cli, "_load_agent", lambda path: DummyAgent())
    monkeypatch.setattr("adk_agent.tools.install_declared_guards", lambda agent, audit: None)
    monkeypatch.setattr(
        "adk_agent.runtime.sessions.configured_session_service", lambda path: object()
    )
    monkeypatch.setattr("adk_agent.adapters.adk.make_runner", lambda **kwargs: object())

    def fake_build(executor, store, **kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr("adk_agent.tasks_service.build_task_app", fake_build)
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: None)

    cli.main(
        [
            "serve-tasks",
            "--agent",
            "x.py",
            "--tasks-dir",
            str(tmp_path / "tasks"),
            "--feedback-dir",
            str(tmp_path / "feedback"),
        ]
    )

    assert isinstance(captured["feedback"], FileFeedbackStore)
    assert captured["feedback"].root == tmp_path / "feedback"
