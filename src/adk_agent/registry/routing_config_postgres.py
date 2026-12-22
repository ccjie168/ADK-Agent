"""Postgres-backed tenant routing configuration (ADR-0066)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from ..pg import LazyPool, normalize_dsn
from ..semantics import RoutingConfig
from ..semantics.store import RoutingConfigStoreUnavailable

_SCHEMA = """
CREATE TABLE IF NOT EXISTS adk_routing_config (
    tenant text PRIMARY KEY,
    payload jsonb NOT NULL,
    updated_at timestamptz NOT NULL
)
"""


async def _ensure_schema(pool: Any) -> None:
    async with pool.acquire() as conn:
        await conn.execute(_SCHEMA)


class PostgresRoutingConfigStore:
    """One routing config per tenant in ``adk_routing_config``."""

    def __init__(self, url: str) -> None:
        self._dsn = normalize_dsn(
            url, what="routing config", unavailable=RoutingConfigStoreUnavailable
        )
        self._pool = LazyPool(
            self._dsn,
            what="routing config",
            unavailable=RoutingConfigStoreUnavailable,
            setup=_ensure_schema,
        )

    async def get(self, tenant: str) -> RoutingConfig:
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                stored = await conn.fetchval(
                    "SELECT payload FROM adk_routing_config WHERE tenant = $1", tenant
                )
            if stored is None:
                return RoutingConfig()
            return RoutingConfig.model_validate(json.loads(stored))
        except RoutingConfigStoreUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RoutingConfigStoreUnavailable(
                f"routing config read failed ({type(exc).__name__})"
            ) from exc

    async def put(self, tenant: str, config: RoutingConfig) -> RoutingConfig:
        payload = json.dumps(config.model_dump(mode="json"))
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO adk_routing_config (tenant, payload, updated_at) "
                    "VALUES ($1, $2::jsonb, $3) "
                    "ON CONFLICT (tenant) DO UPDATE SET "
                    "payload = EXCLUDED.payload, updated_at = EXCLUDED.updated_at",
                    tenant,
                    payload,
                    datetime.now(timezone.utc),
                )
        except RoutingConfigStoreUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RoutingConfigStoreUnavailable(
                f"routing config write failed ({type(exc).__name__})"
            ) from exc
        return config

    async def aclose(self) -> None:
        await self._pool.close()


__all__ = ["PostgresRoutingConfigStore"]
