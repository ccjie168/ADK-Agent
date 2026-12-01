"""SLICE-350: file-backed task records."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from adk_agent.core import Principal, TaskConflict, TaskRecord
from adk_agent.registry import FileTaskStore


def _record(task_id: str, tenant: str, **overrides) -> TaskRecord:
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    payload = {
        "task_id": task_id,
        "tenant": tenant,
        "principal": Principal(tenant=tenant, subject="u", kind="human"),
        "agent": "demo",
        "input": "hello",
        "created_at": now,
        "updated_at": now,
    }
    payload.update(overrides)
    return TaskRecord(**payload)


def test_file_task_store_round_trips_and_scopes_tenants(tmp_path):
    store = FileTaskStore(tmp_path / "tasks")
    record = _record("t1", "acme")

    store.create(record)

    assert store.get("acme", "t1") == record
    assert store.get("other", "t1") is None
    assert store.get("acme", "../../etc") is None


def test_file_task_store_survives_a_restart(tmp_path):
    FileTaskStore(tmp_path / "tasks").create(_record("t1", "acme"))

    reopened = FileTaskStore(tmp_path / "tasks")

    assert reopened.get("acme", "t1") is not None


def test_file_task_store_rejects_duplicate_ids(tmp_path):
    store = FileTaskStore(tmp_path / "tasks")
    store.create(_record("t1", "acme"))

    with pytest.raises(TaskConflict):
        store.create(_record("t1", "acme", input="different"))


def test_file_task_store_finds_by_idempotency_key(tmp_path):
    store = FileTaskStore(tmp_path / "tasks")
    store.create(_record("t1", "acme", idempotency_key="k1"))
    store.create(_record("t2", "other", idempotency_key="k1"))

    found = store.find_by_idempotency("acme", "k1")

    assert found is not None
    assert found.task_id == "t1"
    assert store.find_by_idempotency("acme", "missing") is None
