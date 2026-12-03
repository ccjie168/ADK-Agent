"""SLICE-365: file and Postgres release stores."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
from datetime import datetime, timezone

import pytest

from adk_agent.core import (
    AccessPolicy,
    ConfigRelease,
    ReleaseConflict,
    ReleaseIntegrityError,
    ReleaseStoreError,
    ReleaseStoreUnavailable,
    ReleaseTenantError,
    canonical_digest,
)
from adk_agent.registry import FileReleaseStore, PostgresReleaseStore

_HAS_DRIVER = importlib.util.find_spec("asyncpg") is not None
_LIVE_URL = os.environ.get("TEST_POSTGRES_URL")
_live = pytest.mark.skipif(not _LIVE_URL, reason="TEST_POSTGRES_URL is not set")
_needs_driver = pytest.mark.skipif(not _HAS_DRIVER, reason="asyncpg is not installed")


def _record(**overrides) -> ConfigRelease:
    payload = {
        "tenant": overrides.pop("tenant", "local"),
        "release_id": overrides.pop("release_id", "billing"),
        "version": overrides.pop("version", "1"),
        "agent_ref": {
            "id": "billing-bot",
            "version": "1.0.0",
            "digest": "a" * 64,
            "artifact_digest": "sha256:" + "b" * 64,
        },
        "model": {"default_model": "litellm:deepseek/deepseek-v4-pro"},
        "model_policy_digest": "c" * 64,
        "tools": [
            {
                "tool_id": "crm.read",
                "version": "1",
                "source": "function",
                "risk_level": "L2",
                "data_classes": ["internal"],
                "entry_digest": "d" * 64,
                "config_digest": None,
            }
        ],
        "connectors": [],
        "policy": None,
        "policy_digest": None,
        "key_id": "publisher-1",
    }
    payload.update(overrides)
    payload["digest"] = canonical_digest(payload)
    payload.update(
        signature="e" * 128,
        key_id="publisher-1",
        created_at=datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc),
        created_by="alice",
    )
    return ConfigRelease.model_validate(payload)


def _path(tmp_path, tenant="local", release_id="billing", version="1"):
    return tmp_path / "releases" / tenant / release_id / f"{version}.json"


def test_file_release_store_round_trips(tmp_path):
    store = FileReleaseStore(tmp_path / "releases")
    record = _record()

    assert asyncio.run(store.add(record)) == record
    assert asyncio.run(store.get("local", "billing", "1")) == record
    assert asyncio.run(store.get("local", "billing", "2")) is None


def test_file_release_store_is_idempotent(tmp_path):
    store = FileReleaseStore(tmp_path / "releases")
    record = _record()

    assert asyncio.run(store.add(record)) == record
    assert asyncio.run(store.add(record)) == record


def test_file_release_store_conflicts_on_different_content(tmp_path):
    store = FileReleaseStore(tmp_path / "releases")
    asyncio.run(store.add(_record()))
    changed = _record(model={"default_model": "litellm:other"})

    with pytest.raises(ReleaseConflict):
        asyncio.run(store.add(changed))


def test_file_release_store_rejects_tampered_digest(tmp_path):
    store = FileReleaseStore(tmp_path / "releases")
    asyncio.run(store.add(_record()))
    path = _path(tmp_path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["model"]["default_model"] = "litellm:other"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ReleaseIntegrityError):
        asyncio.run(store.get("local", "billing", "1"))


def test_file_release_store_lists_by_tenant(tmp_path):
    store = FileReleaseStore(tmp_path / "releases")
    asyncio.run(store.add(_record()))
    asyncio.run(store.add(_record(tenant="other", release_id="other-rel")))

    listed = asyncio.run(store.list("local"))

    assert [item.release_id for item in listed] == ["billing"]


def test_file_release_store_lists_sorted(tmp_path):
    store = FileReleaseStore(tmp_path / "releases")
    asyncio.run(store.add(_record(release_id="zeta", version="2")))
    asyncio.run(store.add(_record(release_id="alpha", version="1")))

    listed = asyncio.run(store.list("local"))

    assert [(item.release_id, item.version) for item in listed] == [
        ("alpha", "1"),
        ("zeta", "2"),
    ]


def test_file_release_store_rejects_malformed_record(tmp_path):
    store = FileReleaseStore(tmp_path / "releases")
    asyncio.run(store.add(_record()))
    _path(tmp_path).write_text("{not json", encoding="utf-8")

    with pytest.raises(ReleaseStoreError):
        asyncio.run(store.get("local", "billing", "1"))


def test_file_release_store_rejects_mismatched_tenant(tmp_path):
    store = FileReleaseStore(tmp_path / "releases")
    path = _path(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(_record(tenant="other").model_dump_json(), encoding="utf-8")

    with pytest.raises(ReleaseTenantError):
        asyncio.run(store.get("local", "billing", "1"))


def test_postgres_release_store_rejects_non_postgres_dsn():
    with pytest.raises(ReleaseStoreUnavailable):
        PostgresReleaseStore("sqlite:///tmp/releases.db")


def test_file_release_store_rejects_unsafe_paths(tmp_path):
    store = FileReleaseStore(tmp_path / "releases")

    with pytest.raises(ValueError):
        asyncio.run(store.get("../evil", "billing", "1"))


@_live
@_needs_driver
def test_postgres_release_store_round_trips():
    store = PostgresReleaseStore(_LIVE_URL)
    suffix = os.urandom(4).hex()
    record = _record(tenant=f"acme{suffix}", release_id=f"rel{suffix}")

    async def flow() -> None:
        try:
            assert await store.add(record) == record
            assert await store.get(record.tenant, record.release_id, record.version) == record
            assert await store.get(record.tenant, record.release_id, "missing") is None
            listed = await store.list(record.tenant)
            assert [item.release_id for item in listed] == [record.release_id]
        finally:
            await store.aclose()

    asyncio.run(flow())


@_live
@_needs_driver
def test_postgres_release_store_is_idempotent():
    store = PostgresReleaseStore(_LIVE_URL)
    suffix = os.urandom(4).hex()
    record = _record(tenant=f"acme{suffix}", release_id=f"rel{suffix}")

    async def flow() -> None:
        try:
            assert await store.add(record) == record
            assert await store.add(record) == record
        finally:
            await store.aclose()

    asyncio.run(flow())


@_live
@_needs_driver
def test_postgres_release_store_conflicts():
    store = PostgresReleaseStore(_LIVE_URL)
    suffix = os.urandom(4).hex()
    record = _record(tenant=f"acme{suffix}", release_id=f"rel{suffix}")
    changed = _record(
        tenant=record.tenant,
        release_id=record.release_id,
        model={"default_model": "litellm:other"},
    )

    async def flow() -> None:
        try:
            await store.add(record)
            with pytest.raises(ReleaseConflict):
                await store.add(changed)
        finally:
            await store.aclose()

    asyncio.run(flow())


def test_release_store_keeps_policy_snapshot_digest(tmp_path):
    policy = AccessPolicy(version="1", bindings=[])
    snapshot = policy.model_dump(mode="json")
    record = _record(policy=snapshot, policy_digest=canonical_digest(snapshot))
    store = FileReleaseStore(tmp_path / "releases")

    stored = asyncio.run(store.add(record))

    assert stored.policy is not None
    assert stored.policy_digest == canonical_digest(snapshot)
