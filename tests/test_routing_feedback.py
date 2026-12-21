"""SLICE-410: routing feedback model and stores (ADR-0066)."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from adk_agent.registry.routing_feedback import FileRoutingFeedbackStore
from adk_agent.registry.routing_feedback_postgres import PostgresRoutingFeedbackStore
from adk_agent.semantics import (
    RouteDecision,
    RoutingFeedbackSignal,
    RoutingFeedbackStoreUnavailable,
)


def _signal(
    signal_id: str = "sig-1",
    tenant: str = "local",
    created_at: datetime | None = None,
    **extra: object,
) -> RoutingFeedbackSignal:
    payload: dict[str, object] = {
        "signal_id": signal_id,
        "tenant": tenant,
        "utterance": "帮我查订单",
        "kind": "clarify_choice",
        "created_at": created_at or datetime(2026, 12, 22, tzinfo=timezone.utc),
    }
    payload.update(extra)
    return RoutingFeedbackSignal.model_validate(payload)


def test_feedback_signal_roundtrip_and_defaults():
    snapshot = RouteDecision(decision="none", reason="no concept scheme configured")
    signal = _signal(
        chosen_agent="order-agent",
        expected_agent="order-agent",
        decision_snapshot=snapshot,
    )

    assert signal.source == "api"
    assert signal.review_status == "pending"
    assert signal.data_class == "internal"
    restored = RoutingFeedbackSignal.model_validate_json(signal.model_dump_json())

    assert restored == signal
    assert restored.decision_snapshot == snapshot


def test_feedback_signal_rejects_bad_kind_and_naive_time():
    with pytest.raises(ValidationError):
        _signal(kind="like")
    with pytest.raises(ValidationError):
        _signal(created_at=datetime(2026, 12, 22, 1, 2, 3))
    with pytest.raises(ValidationError):
        _signal(utterance="x" * 2001)
    with pytest.raises(ValidationError):
        _signal(signal_id="../bad")


def test_feedback_store_add_list_tenant_isolation(tmp_path):
    store = FileRoutingFeedbackStore(tmp_path / "feedback")
    other = FileRoutingFeedbackStore(tmp_path / "feedback")
    asyncio.run(store.add("local", _signal("sig-1")))
    asyncio.run(store.add("local", _signal("sig-2", kind="user_correction")))
    asyncio.run(other.add("other", _signal("sig-3", tenant="other")))

    local = asyncio.run(store.list("local"))
    remote = asyncio.run(other.list("other"))

    assert [item.signal_id for item in local] == ["sig-1", "sig-2"]
    assert [item.signal_id for item in remote] == ["sig-3"]
    assert asyncio.run(store.list("missing")) == []
    with pytest.raises(ValueError):
        asyncio.run(store.add("local", _signal("sig-4", tenant="other")))


def test_feedback_store_purge_expired(tmp_path):
    store = FileRoutingFeedbackStore(tmp_path / "feedback")
    old = _signal("sig-old", created_at=datetime(2026, 9, 1, tzinfo=timezone.utc))
    new = _signal("sig-new", created_at=datetime(2026, 12, 1, tzinfo=timezone.utc))
    asyncio.run(store.add("local", old))
    asyncio.run(store.add("local", new))

    removed = asyncio.run(store.purge_expired("local", datetime(2026, 10, 1, tzinfo=timezone.utc)))

    assert removed == 1
    assert [item.signal_id for item in asyncio.run(store.list("local"))] == ["sig-new"]
    assert (
        asyncio.run(store.purge_expired("local", datetime(2026, 10, 1, tzinfo=timezone.utc))) == 0
    )


def test_feedback_store_corrupt_file_raises_unavailable(tmp_path):
    root = tmp_path / "feedback"
    path = root / "local" / "feedback.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    store = FileRoutingFeedbackStore(root)

    with pytest.raises(RoutingFeedbackStoreUnavailable):
        asyncio.run(store.list("local"))
    with pytest.raises(RoutingFeedbackStoreUnavailable):
        asyncio.run(store.add("local", _signal("sig-2")))


@pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="TEST_POSTGRES_URL is not set")
def test_postgres_feedback_store_roundtrip():
    url = os.environ["TEST_POSTGRES_URL"]
    tenant = f"feedback-{uuid.uuid4().hex[:8]}"
    store = PostgresRoutingFeedbackStore(url)

    async def scenario() -> None:
        try:
            first = _signal("sig-1", tenant=tenant)
            second = _signal("sig-2", tenant=tenant, kind="negative_feedback")
            await store.add(tenant, first)
            await store.add(tenant, second)
            loaded = await store.list(tenant)
            assert [item.signal_id for item in loaded] == ["sig-1", "sig-2"]
            removed = await store.purge_expired(tenant, datetime(2027, 1, 1, tzinfo=timezone.utc))
            assert removed == 2
            assert await store.list(tenant) == []
        finally:
            await store.aclose()

    asyncio.run(scenario())


def test_feedback_store_path_rejects_escape(tmp_path):
    store = FileRoutingFeedbackStore(tmp_path / "feedback")

    with pytest.raises(ValueError):
        asyncio.run(store.list("../escape"))
