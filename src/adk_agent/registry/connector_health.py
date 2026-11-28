"""Constrained outbound probe that turns a connector spec into a health verdict."""

from __future__ import annotations

import time
from collections.abc import Collection
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from ..core import ConnectorSpec

Status = Literal[
    "healthy",
    "unauthorized",
    "not_found",
    "redirect",
    "server_error",
    "unexpected_status",
    "unreachable",
    "unconfigured",
]
Reason = Literal["timeout", "connect_error", "no_transport", "command_not_allowed"]


class ConnectorHealth(BaseModel):
    model_config = ConfigDict(frozen=True)

    connector_id: str
    status: Status
    status_code: int | None
    latency_ms: int
    checked_at: datetime
    reason: Reason | None = None


def _classify(status_code: int) -> Status:
    if 200 <= status_code < 300:
        return "healthy"
    if 300 <= status_code < 400:
        return "redirect"
    if status_code in (401, 403):
        return "unauthorized"
    if status_code == 404:
        return "not_found"
    if 500 <= status_code < 600:
        return "server_error"
    return "unexpected_status"


def _health(
    spec: ConnectorSpec,
    status: Status,
    *,
    started: float,
    status_code: int | None = None,
    reason: Reason | None = None,
) -> ConnectorHealth:
    elapsed = time.perf_counter() - started
    return ConnectorHealth(
        connector_id=spec.connector_id,
        status=status,
        status_code=status_code,
        latency_ms=max(0, int(elapsed * 1000)),
        checked_at=datetime.now(timezone.utc),
        reason=reason,
    )


async def check_connector(
    spec: ConnectorSpec,
    *,
    client: Any = None,
    max_timeout: float = 5.0,
    allowed_commands: Collection[str] | None = None,
) -> ConnectorHealth:
    import httpx

    if spec.kind == "mcp":
        return await _check_mcp(spec, max_timeout=max_timeout, allowed_commands=allowed_commands)
    url = spec.base_url.rstrip("/") + (spec.path_prefixes[0] if spec.path_prefixes else "/")
    timeout = min(float(spec.timeout_seconds), max_timeout)
    started = time.perf_counter()
    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(follow_redirects=False)
    try:
        async with client.stream("GET", url, timeout=timeout, follow_redirects=False) as response:
            return _health(
                spec,
                _classify(response.status_code),
                started=started,
                status_code=response.status_code,
            )
    except httpx.TimeoutException:
        return _health(spec, "unreachable", started=started, reason="timeout")
    except httpx.HTTPError:
        return _health(spec, "unreachable", started=started, reason="connect_error")
    finally:
        if owns_client:
            await client.aclose()


__all__ = ["ConnectorHealth", "Status", "check_connector"]


async def _check_mcp(
    spec: ConnectorSpec,
    *,
    max_timeout: float = 5.0,
    allowed_commands: Collection[str] | None = None,
) -> ConnectorHealth:
    """An MCP connector is healthy when its server lists tools in time.

    ``stdio`` servers are only started when their command is explicitly allowed;
    the console never passes an allowlist, so probing cannot run local code.
    """
    from ..tools.mcp_connectors import command_allowed, discover_tools

    started = time.perf_counter()
    if spec.mcp_transport is None:
        return _health(spec, "unconfigured", started=started, reason="no_transport")
    if not command_allowed(spec, allowed_commands if allowed_commands is not None else ()):
        return _health(spec, "unconfigured", started=started, reason="command_not_allowed")
    timeout = min(float(spec.timeout_seconds), max_timeout)
    try:
        await discover_tools(spec, timeout=timeout)
    except Exception:  # noqa: BLE001  # any failure means unreachable
        return _health(spec, "unreachable", started=started, reason="connect_error")
    return _health(spec, "healthy", started=started, status_code=200)
