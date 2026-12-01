"""Runtime execution with trace metadata."""

from __future__ import annotations

from .execution import AgentRuntime, dev_agent_ref
from .kill_switch import KillSwitch, RunBlocked
from .quota import InMemoryQuotaManager
from .quota_postgres import PostgresQuotaManager, QuotaStoreUnavailable, build_quota_manager
from .sessions import (
    SessionStoreUnavailable,
    build_session_service,
    configured_session_service,
)

__all__ = [
    "AgentRuntime",
    "InMemoryQuotaManager",
    "KillSwitch",
    "PostgresQuotaManager",
    "QuotaStoreUnavailable",
    "RunBlocked",
    "SessionStoreUnavailable",
    "build_quota_manager",
    "build_session_service",
    "configured_session_service",
    "dev_agent_ref",
]
