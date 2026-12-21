"""SLICE-406: capability binding store (file and Postgres) (ADR-0065)."""

from __future__ import annotations

import asyncio
import importlib.util
import os

import pytest

from adk_agent.core import AgentRef
from adk_agent.registry.bindings import FileCapabilityBindingStore
from adk_agent.semantics import (
    CapabilityBinding,
    CapabilityBindingStoreUnavailable,
)

_HAS_DRIVER = importlib.util.find_spec("asyncpg") is not None
_LIVE_URL = os.environ.get("TEST_POSTGRES_URL")
_live = pytest.mark.skipif(not _LIVE_URL, reason="TEST_POSTGRES_URL is not set")
_needs_driver = pytest.mark.skipif(not _HAS_DRIVER, reason="asyncpg is not installed")


def _binding(
    capability_id: str = "order.lookup", tool_id: str = "lookup_order"
) -> CapabilityBinding:
    return CapabilityBinding(
        capability_id=capability_id,
        concept_id="order",
        tool_id=tool_id,
        agent_ref=AgentRef(id="order-bot", version="1.0.0", digest="sha256:" + "c" * 64),
        data_classes=["internal"],
        required_capability="chat.run",
    )


def test_binding_store_replace_and_get(tmp_path):
    store = FileCapabilityBindingStore(tmp_path)
    bindings = [_binding(), _binding("order.cancel", "cancel_order")]

    asyncio.run(store.replace("acme", bindings))

    assert asyncio.run(store.list("acme")) == bindings
    assert asyncio.run(store.get("acme", "order.cancel")) == bindings[1]
    assert asyncio.run(store.get("acme", "missing")) is None
    assert asyncio.run(store.list("globex")) == []
    assert asyncio.run(store.get("globex", "order.lookup")) is None


def test_binding_store_missing_tenant_returns_empty(tmp_path):
    store = FileCapabilityBindingStore(tmp_path)

    assert asyncio.run(store.list("never-seen")) == []


def test_binding_store_roundtrip_preserves_new_fields(tmp_path):
    store = FileCapabilityBindingStore(tmp_path)
    binding = _binding()

    asyncio.run(store.replace("acme", [binding]))
    loaded = asyncio.run(store.get("acme", "order.lookup"))

    assert loaded == binding
    assert loaded is not None
    assert loaded.agent_ref is not None
    assert loaded.agent_ref.id == "order-bot"
    assert loaded.data_classes == ["internal"]
    assert loaded.required_capability == "chat.run"


def test_binding_store_replace_drops_previous_entries(tmp_path):
    store = FileCapabilityBindingStore(tmp_path)
    asyncio.run(store.replace("acme", [_binding()]))

    asyncio.run(store.replace("acme", [_binding("order.cancel", "cancel_order")]))

    assert [b.capability_id for b in asyncio.run(store.list("acme"))] == ["order.cancel"]


def test_binding_store_corrupt_file_raises_unavailable(tmp_path):
    store = FileCapabilityBindingStore(tmp_path)
    path = tmp_path / "acme" / "bindings.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(CapabilityBindingStoreUnavailable):
        asyncio.run(store.list("acme"))
    with pytest.raises(CapabilityBindingStoreUnavailable):
        asyncio.run(store.get("acme", "order.lookup"))


@_live
@_needs_driver
def test_postgres_binding_store_roundtrip():
    from adk_agent.registry.bindings_postgres import PostgresCapabilityBindingStore

    async def run():
        store = PostgresCapabilityBindingStore(_LIVE_URL)
        try:
            await store.replace("bindings-test", [_binding()])
            loaded = await store.get("bindings-test", "order.lookup")
            listed = await store.list("bindings-test")
            await store.replace("bindings-test", [_binding("order.cancel", "cancel_order")])
            replaced = await store.list("bindings-test")
            return loaded, listed, replaced
        finally:
            await store.aclose()

    loaded, listed, replaced = asyncio.run(run())
    assert loaded == _binding()
    assert listed == [_binding()]
    assert [b.capability_id for b in replaced] == ["order.cancel"]
