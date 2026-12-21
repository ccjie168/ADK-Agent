"""SLICE-411: routing suggestion models and stores (ADR-0066)."""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from adk_agent.registry.routing_eval_sets import FileRoutingEvalSetStore
from adk_agent.registry.routing_suggestions import FileRoutingSuggestionStore
from adk_agent.registry.routing_suggestions_postgres import PostgresRoutingSuggestionStore
from adk_agent.semantics import (
    RoutingEvalCase,
    RoutingEvalSet,
    RoutingSuggestion,
    RoutingSuggestionStoreUnavailable,
)

_NOW = datetime(2026, 12, 22, tzinfo=timezone.utc)


def _suggestion(
    kind: str = "add_eval_case",
    payload: dict | None = None,
    suggestion_id: str = "sug-1",
    tenant: str = "local",
    **extra: object,
) -> RoutingSuggestion:
    if payload is None:
        payload = {
            "id": "fb-sig-1",
            "utterance": "帮我查订单",
            "expected_agent": "order-agent",
        }
    data: dict[str, object] = {
        "suggestion_id": suggestion_id,
        "tenant": tenant,
        "kind": kind,
        "payload": payload,
        "evidence_signal_ids": ["sig-1"],
        "created_at": _NOW,
    }
    data.update(extra)
    return RoutingSuggestion.model_validate(data)


def test_suggestion_model_validates_kinds_and_payloads():
    assert _suggestion().status == "pending"
    assert (
        _suggestion(
            "add_label",
            {"scheme_id": "products", "concept_id": "order", "label": "订货单"},
        ).kind
        == "add_label"
    )
    binding = {
        "capability_id": "order.lookup",
        "concept_id": "order",
        "tool_id": "lookup_order",
        "agent_ref": {"id": "order-agent", "version": "1.0.0", "digest": "sha256:" + "a" * 64},
    }
    assert _suggestion("add_binding", binding).kind == "add_binding"
    assert _suggestion("update_binding", binding).kind == "update_binding"
    with pytest.raises(ValidationError):
        _suggestion("add_label", {"scheme_id": "products"})
    with pytest.raises(ValidationError):
        _suggestion("add_label", {"scheme_id": "s", "concept_id": "c", "label": "x", "extra": 1})
    with pytest.raises(ValidationError):
        _suggestion("add_binding", {"capability_id": "order.lookup"})
    with pytest.raises(ValidationError):
        _suggestion("add_eval_case", {"id": "case-1"})
    with pytest.raises(ValidationError):
        _suggestion(kind="unknown")
    with pytest.raises(ValidationError):
        _suggestion(created_at=datetime(2026, 12, 22, 1, 2, 3))


def test_suggestion_store_roundtrip_and_isolation(tmp_path):
    store = FileRoutingSuggestionStore(tmp_path / "suggestions")
    first = _suggestion(suggestion_id="sug-1")
    second = _suggestion(
        suggestion_id="sug-2",
        payload={
            "id": "fb-sig-2",
            "utterance": "我要退款",
            "expected_agent": "refund-agent",
        },
    )
    other = _suggestion(suggestion_id="sug-3", tenant="other")
    asyncio.run(store.add("local", first))
    asyncio.run(store.add("local", second))
    asyncio.run(store.add("other", other))

    assert [item.suggestion_id for item in asyncio.run(store.list("local"))] == [
        "sug-1",
        "sug-2",
    ]
    assert asyncio.run(store.list("other")) == [other]
    assert asyncio.run(store.get("local", "sug-2")) == second
    accepted = _suggestion(
        suggestion_id="sug-1",
        status="accepted",
        reviewer="admin",
        reviewed_at=_NOW,
    )
    asyncio.run(store.save("local", accepted))
    assert asyncio.run(store.get("local", "sug-1")) == accepted
    with pytest.raises(ValueError):
        asyncio.run(store.add("local", accepted))


def test_suggestion_store_corrupt_file_raises_unavailable(tmp_path):
    root = tmp_path / "suggestions"
    path = root / "local" / "suggestions.json"
    path.parent.mkdir(parents=True)
    path.write_text("{bad", encoding="utf-8")
    store = FileRoutingSuggestionStore(root)

    with pytest.raises(RoutingSuggestionStoreUnavailable):
        asyncio.run(store.list("local"))


def test_eval_set_store_versions_and_rollback(tmp_path):
    store = FileRoutingEvalSetStore(tmp_path / "eval")
    assert asyncio.run(store.current("local", "tenant-feedback")) is None
    case1 = RoutingEvalCase(id="c1", utterance="查订单", expected_agent="order-agent")
    case2 = RoutingEvalCase(id="c2", utterance="退款", expected_agent="refund-agent")
    first = RoutingEvalSet(suite_id="tenant-feedback", version="1", cases=[case1])
    second = RoutingEvalSet(suite_id="tenant-feedback", version="2", cases=[case1, case2])

    asyncio.run(store.save("local", first))
    asyncio.run(store.save("local", second))

    assert asyncio.run(store.current("local", "tenant-feedback")) == second
    assert [item.version for item in asyncio.run(store.list("local"))] == ["1", "2"]
    asyncio.run(store.save("local", first))
    assert [item.version for item in asyncio.run(store.list("local"))] == ["1", "2"]
    assert asyncio.run(store.current("other", "tenant-feedback")) is None


@pytest.mark.skipif(not os.environ.get("TEST_POSTGRES_URL"), reason="TEST_POSTGRES_URL is not set")
def test_postgres_suggestion_store_roundtrip():
    url = os.environ["TEST_POSTGRES_URL"]
    tenant = f"suggestions-{uuid.uuid4().hex[:8]}"
    store = PostgresRoutingSuggestionStore(url)

    async def scenario() -> None:
        try:
            first = _suggestion(suggestion_id="sug-1", tenant=tenant)
            await store.add(tenant, first)
            loaded = await store.list(tenant)
            assert loaded == [first]
            updated = _suggestion(suggestion_id="sug-1", tenant=tenant, status="accepted")
            await store.save(tenant, updated)
            assert await store.get(tenant, "sug-1") == updated
        finally:
            await store.aclose()

    asyncio.run(scenario())
