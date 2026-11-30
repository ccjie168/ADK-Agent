"""SLICE-034: shared session stores for horizontally scaled workers."""

from __future__ import annotations

import asyncio
import os
import sys

import pytest
from google.adk.sessions import InMemorySessionService
from google.adk.sessions.sqlite_session_service import SqliteSessionService

import adk_agent.runtime.sessions as sessions_module
from adk_agent.runtime.sessions import (
    SessionStoreUnavailable,
    build_session_service,
    configured_session_service,
)

_LIVE_URL = os.environ.get("TEST_POSTGRES_URL")


def _missing_import(name: str) -> None:
    raise ImportError(name)


def test_default_is_memory():
    assert isinstance(build_session_service(), InMemorySessionService)


def test_memory_scheme():
    assert isinstance(build_session_service(url="memory://"), InMemorySessionService)


def test_sqlite_path(tmp_path):
    service = build_session_service(sqlite_path=str(tmp_path / "sessions.db"))
    assert isinstance(service, SqliteSessionService)


def test_invalid_url_rejected():
    for url in ("sqlite:///tmp/demo.db", "mysql://db/adk", "postgres://db/adk"):
        with pytest.raises(ValueError):
            build_session_service(url=url)


def test_missing_driver_hint(monkeypatch):
    monkeypatch.setattr(sessions_module, "_import_module", _missing_import)
    with pytest.raises(SessionStoreUnavailable) as exc:
        build_session_service(url="postgresql+asyncpg://u:p@db:5432/adk")
    assert "asyncpg" in str(exc.value)


def test_url_wins_over_sqlite(tmp_path, monkeypatch):
    monkeypatch.setenv("SESSION_URL", "memory://")
    service = configured_session_service(str(tmp_path / "demo.db"))
    assert isinstance(service, InMemorySessionService)


def test_no_external_store_returns_none(monkeypatch):
    monkeypatch.delenv("SESSION_URL", raising=False)
    assert configured_session_service(None) is None


def test_missing_asyncpg_maps_to_unavailable(monkeypatch):
    class _BlockAsyncpg:
        def find_spec(self, fullname, path=None, target=None):
            if fullname == "asyncpg" or fullname.startswith("asyncpg."):
                raise ModuleNotFoundError("No module named 'asyncpg'")
            return None

    saved = {
        name: module
        for name, module in sys.modules.items()
        if name == "asyncpg" or name.startswith("asyncpg.") or "asyncpg" in name
    }
    for name in saved:
        sys.modules.pop(name, None)
    monkeypatch.setattr(sys, "meta_path", [_BlockAsyncpg(), *sys.meta_path])
    try:
        with pytest.raises(SessionStoreUnavailable) as exc:
            build_session_service(url="postgresql+asyncpg://u:p@127.0.0.1:1/adk")
    finally:
        sys.modules.update(saved)

    assert "asyncpg" in str(exc.value)


def test_non_import_value_error_is_not_mapped(monkeypatch):
    def _boom(url, *, importer):
        raise ValueError("bad url") from KeyError("x")

    monkeypatch.setattr(sessions_module.adk_sessions, "database_session_service", _boom)
    with pytest.raises(ValueError) as exc:
        build_session_service(url="postgresql+asyncpg://u:p@h/adk")

    assert not isinstance(exc.value, SessionStoreUnavailable)


def test_wrapped_import_error_is_mapped(monkeypatch):
    def _boom(url, *, importer):
        raise ValueError("wrapped") from ModuleNotFoundError("asyncpg")

    monkeypatch.setattr(sessions_module.adk_sessions, "database_session_service", _boom)
    with pytest.raises(SessionStoreUnavailable) as exc:
        build_session_service(url="postgresql+asyncpg://u:p@h/adk")

    assert "asyncpg" in str(exc.value)


@pytest.mark.skipif(not _LIVE_URL, reason="TEST_POSTGRES_URL is not set")
def test_two_workers_share_a_session():
    async def scenario() -> None:
        worker_a = build_session_service(url=_LIVE_URL)
        worker_b = build_session_service(url=_LIVE_URL)
        created = await worker_a.create_session(app_name="workers", user_id="u1")

        found = await worker_b.get_session(app_name="workers", user_id="u1", session_id=created.id)

        assert found is not None
        assert found.id == created.id

    asyncio.run(scenario())
