"""Postgres-backed routing suggestions (ADR-0066)."""

from __future__ import annotations

import json
from typing import Any

from ..pg import LazyPool, normalize_dsn
from ..semantics import RoutingSuggestion
from ..semantics.store import RoutingSuggestionStoreUnavailable

_SCHEMA = """
CREATE TABLE IF NOT EXISTS adk_routing_suggestions (
    tenant text NOT NULL,
    suggestion_id text NOT NULL,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (tenant, suggestion_id)
)
"""


async def _ensure_schema(pool: Any) -> None:
    async with pool.acquire() as conn:
        await conn.execute(_SCHEMA)


class PostgresRoutingSuggestionStore:
    """Tenant-scoped routing suggestions in ``adk_routing_suggestions``."""

    def __init__(self, url: str) -> None:
        self._dsn = normalize_dsn(
            url, what="routing suggestions", unavailable=RoutingSuggestionStoreUnavailable
        )
        self._pool = LazyPool(
            self._dsn,
            what="routing suggestions",
            unavailable=RoutingSuggestionStoreUnavailable,
            setup=_ensure_schema,
        )

    async def add(self, tenant: str, suggestion: RoutingSuggestion) -> RoutingSuggestion:
        if suggestion.tenant != tenant:
            raise ValueError("suggestion tenant does not match store tenant")
        payload = json.dumps(suggestion.model_dump(mode="json"))
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO adk_routing_suggestions "
                    "(tenant, suggestion_id, payload, created_at) VALUES ($1, $2, $3::jsonb, $4)",
                    tenant,
                    suggestion.suggestion_id,
                    payload,
                    suggestion.created_at,
                )
        except RoutingSuggestionStoreUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RoutingSuggestionStoreUnavailable(
                f"routing suggestion write failed ({type(exc).__name__})"
            ) from exc
        return suggestion

    async def save(self, tenant: str, suggestion: RoutingSuggestion) -> RoutingSuggestion:
        if suggestion.tenant != tenant:
            raise ValueError("suggestion tenant does not match store tenant")
        payload = json.dumps(suggestion.model_dump(mode="json"))
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                await conn.execute(
                    "INSERT INTO adk_routing_suggestions "
                    "(tenant, suggestion_id, payload, created_at) VALUES ($1, $2, $3::jsonb, $4) "
                    "ON CONFLICT (tenant, suggestion_id) DO UPDATE SET payload = EXCLUDED.payload",
                    tenant,
                    suggestion.suggestion_id,
                    payload,
                    suggestion.created_at,
                )
        except RoutingSuggestionStoreUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RoutingSuggestionStoreUnavailable(
                f"routing suggestion write failed ({type(exc).__name__})"
            ) from exc
        return suggestion

    async def list(self, tenant: str) -> list[RoutingSuggestion]:
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT payload FROM adk_routing_suggestions WHERE tenant = $1 "
                    "ORDER BY created_at ASC, suggestion_id ASC",
                    tenant,
                )
            return [RoutingSuggestion.model_validate(json.loads(row["payload"])) for row in rows]
        except RoutingSuggestionStoreUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RoutingSuggestionStoreUnavailable(
                f"routing suggestion read failed ({type(exc).__name__})"
            ) from exc

    async def get(self, tenant: str, suggestion_id: str) -> RoutingSuggestion | None:
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                row = await conn.fetchval(
                    "SELECT payload FROM adk_routing_suggestions "
                    "WHERE tenant = $1 AND suggestion_id = $2",
                    tenant,
                    suggestion_id,
                )
            if row is None:
                return None
            return RoutingSuggestion.model_validate(json.loads(row))
        except RoutingSuggestionStoreUnavailable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise RoutingSuggestionStoreUnavailable(
                f"routing suggestion read failed ({type(exc).__name__})"
            ) from exc

    async def aclose(self) -> None:
        await self._pool.close()


__all__ = ["PostgresRoutingSuggestionStore"]
