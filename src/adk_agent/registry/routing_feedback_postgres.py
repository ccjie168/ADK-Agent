"""Postgres-backed routing feedback signals (ADR-0066)."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from ..pg import LazyPool, normalize_dsn
from ..semantics import RoutingFeedbackSignal
from ..semantics.store import RoutingFeedbackStoreUnavailable

_SCHEMA = """
CREATE TABLE IF NOT EXISTS adk_routing_feedback (
    tenant text NOT NULL,
    signal_id text NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (tenant, signal_id)
)
"""


async def _ensure_schema(pool: Any) -> None:
    async with pool.acquire() as conn:
        await conn.execute(_SCHEMA)


class PostgresRoutingFeedbackStore:
    """Tenant-scoped routing feedback rows in ``adk_routing_feedback``."""

    def __init__(self, url: str) -> None:
        self._dsn = normalize_dsn(
            url, what="routing feedback", unavailable=RoutingFeedbackStoreUnavailable
        )
        self._pool = LazyPool(
            self._dsn,
            what="routing feedback",
            unavailable=RoutingFeedbackStoreUnavailable,
            setup=_ensure_schema,
        )

    async def add(self, tenant: str, signal: RoutingFeedbackSignal) -> RoutingFeedbackSignal:
        if signal.tenant != tenant:
            raise ValueError("feedback signal tenant does not match store tenant")
        payload = json.dumps(signal.model_dump(mode="json"))
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO adk_routing_feedback (tenant, signal_id, payload, created_at) "
                    "VALUES ($1, $2, $3::jsonb, $4) "
                    "ON CONFLICT (tenant, signal_id) DO UPDATE SET "
                    "payload = EXCLUDED.payload, created_at = EXCLUDED.created_at",
                    tenant,
                    signal.signal_id,
                    payload,
                    signal.created_at,
                )
        except RoutingFeedbackStoreUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RoutingFeedbackStoreUnavailable(
                f"routing feedback write failed ({type(exc).__name__})"
            ) from exc
        return signal

    async def list(self, tenant: str) -> list[RoutingFeedbackSignal]:
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT payload FROM adk_routing_feedback WHERE tenant = $1 "
                    "ORDER BY created_at ASC, signal_id ASC",
                    tenant,
                )
            return [
                RoutingFeedbackSignal.model_validate(json.loads(row["payload"])) for row in rows
            ]
        except RoutingFeedbackStoreUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RoutingFeedbackStoreUnavailable(
                f"routing feedback read failed ({type(exc).__name__})"
            ) from exc

    async def purge_expired(self, tenant: str, before: datetime) -> int:
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                status = await conn.execute(
                    "DELETE FROM adk_routing_feedback WHERE tenant = $1 AND created_at < $2",
                    tenant,
                    before,
                )
            return int(str(status).rsplit(" ", 1)[-1])
        except RoutingFeedbackStoreUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RoutingFeedbackStoreUnavailable(
                f"routing feedback purge failed ({type(exc).__name__})"
            ) from exc

    async def aclose(self) -> None:
        await self._pool.close()


__all__ = ["PostgresRoutingFeedbackStore"]
