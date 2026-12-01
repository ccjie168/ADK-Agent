"""SLICE-350: the asynchronous task API."""

from __future__ import annotations

import asyncio
import json
import time

from fastapi.testclient import TestClient

from adk_agent import cli
from adk_agent.audit import ListAuditSink
from adk_agent.core import Principal
from adk_agent.registry import FileTaskStore
from adk_agent.tasks_service import TaskOutcome, build_task_app


class EchoExecutor:
    def __init__(self) -> None:
        self.seen: list[str] = []

    async def __call__(self, record) -> TaskOutcome:
        self.seen.append(record.task_id)
        return TaskOutcome(text=f"echo:{record.input}", citations=["doc-1"])


class BlockingExecutor:
    async def __call__(self, record):
        await asyncio.Event().wait()


class FakeProvider:
    async def resolve(self, credential: str) -> Principal:
        return Principal(tenant=credential, subject="user", kind="human")


def _client(tmp_path, executor, *, oidc=None, token=None, sink=None):
    app = build_task_app(
        executor,
        FileTaskStore(tmp_path / "tasks"),
        agents=["demo"],
        host="127.0.0.1",
        auth_token=token,
        allow_unauthenticated=token is None and oidc is None,
        oidc=oidc,
        roles=["requester"],
        audit=sink,
    )
    return TestClient(app)


def _wait(client, task_id: str, statuses=("COMPLETED", "FAILED_FINAL", "CANCELLED"), timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f"/v1/tasks/{task_id}")
        assert response.status_code == 200
        payload = response.json()
        if payload["status"] in statuses:
            return payload
        time.sleep(0.02)
    raise AssertionError(f"task {task_id} did not reach {statuses}")


def test_create_task_runs_to_completion(tmp_path):
    sink = ListAuditSink()
    executor = EchoExecutor()
    with _client(tmp_path, executor, sink=sink) as client:
        response = client.post("/v1/tasks", json={"agent": "demo", "input": "hello"})

        assert response.status_code == 202
        task_id = response.json()["task_id"]
        payload = _wait(client, task_id)

    assert payload["status"] == "COMPLETED"
    assert payload["result"] == {"text": "echo:hello", "citations": ["doc-1"]}
    assert payload["tenant"] == "local"
    assert executor.seen == [task_id]
    assert [event.action for event in sink.recent(10)] == ["task.created", "task.completed"]


def test_idempotency_key_returns_the_same_task(tmp_path):
    executor = EchoExecutor()
    with _client(tmp_path, executor) as client:
        first = client.post(
            "/v1/tasks", json={"agent": "demo", "input": "hello", "idempotency_key": "k1"}
        )
        second = client.post(
            "/v1/tasks", json={"agent": "demo", "input": "hello", "idempotency_key": "k1"}
        )
        conflict = client.post(
            "/v1/tasks", json={"agent": "demo", "input": "other", "idempotency_key": "k1"}
        )

    assert first.status_code == 202
    assert second.status_code == 200
    assert second.json()["task_id"] == first.json()["task_id"]
    assert conflict.status_code == 409
    assert conflict.json() == {"error": "idempotency_conflict"}


def test_idempotency_conflicts_on_a_different_deadline(tmp_path):
    with _client(tmp_path, EchoExecutor()) as client:
        first = client.post(
            "/v1/tasks",
            json={
                "agent": "demo",
                "input": "hello",
                "idempotency_key": "k2",
                "deadline": "2030-01-01T00:00:00Z",
            },
        )
        same = client.post(
            "/v1/tasks",
            json={
                "agent": "demo",
                "input": "hello",
                "idempotency_key": "k2",
                "deadline": "2030-01-01T00:00:00Z",
            },
        )
        conflict = client.post(
            "/v1/tasks",
            json={
                "agent": "demo",
                "input": "hello",
                "idempotency_key": "k2",
                "deadline": "2031-01-01T00:00:00Z",
            },
        )

    assert first.status_code == 202
    assert same.status_code == 200
    assert same.json()["task_id"] == first.json()["task_id"]
    assert conflict.status_code == 409
    assert conflict.json() == {"error": "idempotency_conflict"}


def test_serve_tasks_exposes_oidc_config(tmp_path, monkeypatch):
    config = tmp_path / "oidc.json"
    config.write_text(
        json.dumps(
            {
                "issuer": "https://issuer.example",
                "audience": "adk",
                "jwks_url": "https://issuer.example/jwks",
            }
        ),
        encoding="utf-8",
    )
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
            "--oidc-config",
            str(config),
        ]
    )

    assert captured["oidc"] is not None


def test_cancel_moves_a_running_task_to_cancelled(tmp_path):
    with _client(tmp_path, BlockingExecutor()) as client:
        created = client.post("/v1/tasks", json={"agent": "demo", "input": "wait"})
        task_id = created.json()["task_id"]
        _wait(client, task_id, statuses=("RUNNING",))

        cancelled = client.post(f"/v1/tasks/{task_id}/cancel")
        final = _wait(client, task_id, statuses=("CANCELLED",))
        again = client.post(f"/v1/tasks/{task_id}/cancel")

    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert final["status"] == "CANCELLED"
    assert again.status_code == 409
    assert again.json() == {"error": "task_terminal"}


def test_tenant_cannot_read_another_tenants_task(tmp_path):
    with _client(tmp_path, EchoExecutor(), oidc=FakeProvider()) as client:
        created = client.post(
            "/v1/tasks",
            json={"agent": "demo", "input": "hello"},
            headers={"Authorization": "Bearer acme"},
        )
        task_id = created.json()["task_id"]

        own = client.get(f"/v1/tasks/{task_id}", headers={"Authorization": "Bearer acme"})
        other = client.get(f"/v1/tasks/{task_id}", headers={"Authorization": "Bearer other"})

    assert own.status_code == 200
    assert other.status_code == 404
    assert other.json() == {"error": "task_not_found"}


def test_validation_and_auth_errors(tmp_path):
    with _client(tmp_path, EchoExecutor(), token="secret") as client:
        unauthorized = client.get("/v1/tasks/x")
        bad_body = client.post("/v1/tasks", json={"agent": "demo"}, headers=_auth("secret"))
        unknown = client.post(
            "/v1/tasks", json={"agent": "missing", "input": "hi"}, headers=_auth("secret")
        )
        missing = client.get("/v1/tasks/nope", headers=_auth("secret"))

    assert unauthorized.status_code == 401
    assert bad_body.status_code == 400
    assert bad_body.json() == {"error": "invalid_request"}
    assert unknown.status_code == 400
    assert unknown.json() == {"error": "unknown_agent"}
    assert missing.status_code == 404


def test_expired_deadline_fails_without_running(tmp_path):
    executor = EchoExecutor()
    with _client(tmp_path, executor) as client:
        created = client.post(
            "/v1/tasks",
            json={"agent": "demo", "input": "late", "deadline": "2020-01-01T00:00:00Z"},
        )
        payload = _wait(client, created.json()["task_id"])

    assert payload["status"] == "FAILED_FINAL"
    assert payload["error_code"] == "deadline_exceeded"
    assert executor.seen == []


def test_task_fails_when_validation_rejects_the_result(tmp_path):
    class NoCitations:
        async def __call__(self, record):
            return TaskOutcome(text="unsourced conclusion")

    sink = ListAuditSink()
    with _client(tmp_path, NoCitations(), sink=sink) as client:
        created = client.post(
            "/v1/tasks",
            json={
                "agent": "demo",
                "input": "hello",
                "validation": {"require_citations": True},
            },
        )
        payload = _wait(client, created.json()["task_id"])

    assert payload["status"] == "FAILED_FINAL"
    assert payload["error_code"] == "validation_failed"
    assert payload["result"] is None
    assert [event.action for event in sink.recent(10)] == ["task.created", "task.failed"]


def test_cancel_is_not_overwritten_by_validation_failure(tmp_path):
    class StubbornInvalid:
        async def __call__(self, record):
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                return TaskOutcome(text="unsourced conclusion")

    sink = ListAuditSink()
    with _client(tmp_path, StubbornInvalid(), sink=sink) as client:
        created = client.post(
            "/v1/tasks",
            json={
                "agent": "demo",
                "input": "wait",
                "validation": {"require_citations": True},
            },
        )
        task_id = created.json()["task_id"]
        _wait(client, task_id, statuses=("RUNNING",))
        cancelled = client.post(f"/v1/tasks/{task_id}/cancel")
        payload = _wait(client, task_id, statuses=("CANCELLED",))
        time.sleep(0.05)

    assert cancelled.status_code == 200
    assert payload["status"] == "CANCELLED"
    assert [event.action for event in sink.recent(10)] == ["task.created", "task.cancelled"]


def test_task_completes_when_validation_passes(tmp_path):
    with _client(tmp_path, EchoExecutor()) as client:
        created = client.post(
            "/v1/tasks",
            json={
                "agent": "demo",
                "input": "hello",
                "validation": {"require_citations": True, "min_citations": 1},
            },
        )
        payload = _wait(client, created.json()["task_id"])

    assert payload["status"] == "COMPLETED"
    assert payload["result"] == {"text": "echo:hello", "citations": ["doc-1"]}


def test_idempotency_conflicts_on_a_different_validation(tmp_path):
    with _client(tmp_path, EchoExecutor()) as client:
        first = client.post(
            "/v1/tasks",
            json={
                "agent": "demo",
                "input": "hello",
                "idempotency_key": "k3",
                "validation": {"require_citations": True},
            },
        )
        conflict = client.post(
            "/v1/tasks",
            json={
                "agent": "demo",
                "input": "hello",
                "idempotency_key": "k3",
                "validation": {"max_chars": 10},
            },
        )

    assert first.status_code == 202
    assert conflict.status_code == 409
    assert conflict.json() == {"error": "idempotency_conflict"}


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
