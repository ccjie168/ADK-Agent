"""Postgres-backed capability bindings shared across replicas (ADR-0065)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from ..pg import LazyPool, normalize_dsn
from ..semantics import CapabilityBinding
from ..semantics.store import CapabilityBindingStoreUnavailable

_SCHEMA = """
CREATE TABLE IF NOT EXISTS adk_capability_bindings (
    tenant text PRIMARY KEY,
    bindings jsonb NOT NULL,
    updated_at timestamptz NOT NULL
)
"""


async def _ensure_schema(pool: Any) -> None:
    async with pool.acquire() as conn:
        await conn.execute(_SCHEMA)


class PostgresCapabilityBindingStore:
    """One binding list per tenant in ``adk_capability_bindings``."""

    def __init__(self, url: str) -> None:
        self._dsn = normalize_dsn(
            url, what="capability bindings", unavailable=CapabilityBindingStoreUnavailable
        )
        self._pool = LazyPool(
            self._dsn,
            what="capability bindings",
            unavailable=CapabilityBindingStoreUnavailable,
            setup=_ensure_schema,
        )

    async def replace(
        self, tenant: str, bindings: Sequence[CapabilityBinding]
    ) -> list[CapabilityBinding]:
        stored = list(bindings)
        payload = json.dumps([binding.model_dump(mode="json") for binding in stored])
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO adk_capability_bindings (tenant, bindings, updated_at) "
                    "VALUES ($1, $2::jsonb, $3) "
                    "ON CONFLICT (tenant) DO UPDATE SET "
                    "bindings = EXCLUDED.bindings, updated_at = EXCLUDED.updated_at",
                    tenant,
                    payload,
                    datetime.now(timezone.utc),
                )
        except CapabilityBindingStoreUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise CapabilityBindingStoreUnavailable(
                f"capability binding write failed ({type(exc).__name__})"
            ) from exc
        return stored

    async def list(self, tenant: str) -> list[CapabilityBinding]:
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                stored = await conn.fetchval(
                    "SELECT bindings FROM adk_capability_bindings WHERE tenant = $1", tenant
                )
            if stored is None:
                return []
            raw = json.loads(stored)
            if not isinstance(raw, list):
                raise ValueError("bindings must be a JSON array")
            return [CapabilityBinding.model_validate(item) for item in raw]
        except CapabilityBindingStoreUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise CapabilityBindingStoreUnavailable(
                f"capability binding read failed ({type(exc).__name__})"
            ) from exc

    async def get(self, tenant: str, capability_id: str) -> CapabilityBinding | None:
        for binding in await self.list(tenant):
            if binding.capability_id == capability_id:
                return binding
        return None

    async def aclose(self) -> None:
        await self._pool.close()


__all__ = ["PostgresCapabilityBindingStore"]
