"""Immutable signed config release stores (ADR-0057, SLICE-365)."""

from __future__ import annotations

import builtins
import json
import os
import re
import tempfile
import threading
from pathlib import Path
from typing import Any

from ..core import (
    ConfigRelease,
    ReleaseConflict,
    ReleaseIntegrityError,
    ReleaseStoreError,
    ReleaseStoreUnavailable,
    ReleaseTenantError,
    release_digest,
)
from ..pg import LazyPool, normalize_dsn
from .paths import safe_join

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")


def _checked(record: ConfigRelease) -> ConfigRelease:
    if release_digest(record) != record.digest:
        raise ReleaseIntegrityError("release digest does not match its content")
    return record


def _parse(raw: str) -> ConfigRelease:
    try:
        record = ConfigRelease.model_validate_json(raw)
    except ValueError as exc:
        raise ReleaseStoreError("release record is unreadable") from exc
    return _checked(record)


def _tenant_checked(record: ConfigRelease, tenant: str) -> ConfigRelease:
    if record.tenant != tenant:
        raise ReleaseTenantError("release tenant does not match its store location")
    return record


class FileReleaseStore:
    """One immutable release per tenant/release_id/version under a directory."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._lock = threading.Lock()

    def _path(self, tenant: str, release_id: str, version: str) -> Path:
        return safe_join(
            self.root,
            tenant,
            release_id,
            f"{version}.json",
            pattern=_NAME.pattern,
        )

    async def add(self, release: ConfigRelease) -> ConfigRelease:
        stored = _checked(release)
        path = self._path(stored.tenant, stored.release_id, stored.version)
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            if path.is_file():
                return self._resolve(path, stored)
            payload = json.dumps(stored.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, delete=False
            ) as tmp:
                tmp.write(payload)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp_path = Path(tmp.name)
            try:
                os.link(tmp_path, path)
            except FileExistsError:
                return self._resolve(path, stored)
            finally:
                tmp_path.unlink(missing_ok=True)
        return stored

    def _resolve(self, path: Path, incoming: ConfigRelease) -> ConfigRelease:
        try:
            existing = _tenant_checked(_parse(path.read_text(encoding="utf-8")), incoming.tenant)
        except OSError as exc:
            raise ReleaseStoreError("release record is unreadable") from exc
        if existing.digest != incoming.digest:
            raise ReleaseConflict(
                f"release {incoming.tenant}/{incoming.release_id}@{incoming.version} "
                "already exists with different content"
            )
        return existing

    async def get(self, tenant: str, release_id: str, version: str) -> ConfigRelease | None:
        path = self._path(tenant, release_id, version)
        if not path.is_file():
            return None
        try:
            return _tenant_checked(_parse(path.read_text(encoding="utf-8")), tenant)
        except OSError as exc:
            raise ReleaseStoreError("release record is unreadable") from exc

    async def list(self, tenant: str) -> builtins.list[ConfigRelease]:
        tenant_dir = safe_join(self.root, tenant, pattern=_NAME.pattern)
        if not tenant_dir.is_dir():
            return []
        records: list[ConfigRelease] = []
        for path in tenant_dir.glob("*/*.json"):
            if not path.is_file():
                continue
            try:
                records.append(_tenant_checked(_parse(path.read_text(encoding="utf-8")), tenant))
            except OSError as exc:
                raise ReleaseStoreError("release record is unreadable") from exc
        records.sort(key=lambda record: (record.release_id, record.version))
        return records


_SCHEMA = """
CREATE TABLE IF NOT EXISTS adk_releases (
    tenant text NOT NULL,
    release_id text NOT NULL,
    version text NOT NULL,
    definition jsonb NOT NULL,
    digest text NOT NULL,
    signature text NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (tenant, release_id, version)
)
"""

_SELECT = (
    "SELECT definition FROM adk_releases WHERE tenant = $1 AND release_id = $2 AND version = $3"
)

_SELECT_TENANT = (
    "SELECT definition FROM adk_releases WHERE tenant = $1 ORDER BY release_id, version"
)

_INSERT = (
    "INSERT INTO adk_releases (tenant, release_id, version, definition, digest, signature, "
    "created_at) VALUES ($1, $2, $3, $4::jsonb, $5, $6, $7) "
    "ON CONFLICT (tenant, release_id, version) DO NOTHING"
)


async def _ensure_schema(pool: Any) -> None:
    async with pool.acquire() as conn:
        await conn.execute(_SCHEMA)


class PostgresReleaseStore:
    """One row per release in ``adk_releases``."""

    def __init__(self, url: str) -> None:
        self._dsn = normalize_dsn(url, what="release store", unavailable=ReleaseStoreUnavailable)
        self._pool = LazyPool(
            self._dsn,
            what="release store",
            unavailable=ReleaseStoreUnavailable,
            setup=_ensure_schema,
        )

    async def add(self, release: ConfigRelease) -> ConfigRelease:
        stored = _checked(release)
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                await conn.execute(
                    _INSERT,
                    stored.tenant,
                    stored.release_id,
                    stored.version,
                    stored.model_dump_json(),
                    stored.digest,
                    stored.signature,
                    stored.created_at,
                )
                raw = await conn.fetchval(_SELECT, stored.tenant, stored.release_id, stored.version)
        except ReleaseStoreError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ReleaseStoreUnavailable(
                f"release store write failed ({type(exc).__name__})"
            ) from exc
        if raw is None:
            raise ReleaseStoreUnavailable("release disappeared during write")
        existing = _tenant_checked(_parse(raw), stored.tenant)
        if existing.digest != stored.digest:
            raise ReleaseConflict(
                f"release {stored.tenant}/{stored.release_id}@{stored.version} "
                "already exists with different content"
            )
        return existing

    async def get(self, tenant: str, release_id: str, version: str) -> ConfigRelease | None:
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                raw = await conn.fetchval(_SELECT, tenant, release_id, version)
        except ReleaseStoreError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ReleaseStoreUnavailable(
                f"release store read failed ({type(exc).__name__})"
            ) from exc
        return None if raw is None else _tenant_checked(_parse(raw), tenant)

    async def list(self, tenant: str) -> builtins.list[ConfigRelease]:
        try:
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                rows = await conn.fetch(_SELECT_TENANT, tenant)
        except ReleaseStoreError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ReleaseStoreUnavailable(
                f"release store read failed ({type(exc).__name__})"
            ) from exc
        return [_tenant_checked(_parse(row["definition"]), tenant) for row in rows]

    async def aclose(self) -> None:
        await self._pool.close()


__all__ = ["FileReleaseStore", "PostgresReleaseStore"]
