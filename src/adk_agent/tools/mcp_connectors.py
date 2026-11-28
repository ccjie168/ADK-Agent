"""MCP servers as governed connectors (ADR-0047 decision 2).

Every call opens its own session: no state is shared between tool calls, and a
crashed server cannot wedge the gateway.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Collection
from contextlib import asynccontextmanager
from typing import Any

from ..core import ConnectorSpec, SecretProvider
from ..secretstore import SecretNotFound
from .connectors import ConnectorDenied
from .registry import ToolSpec

__all__ = ["build_mcp_tools", "call_tool", "command_allowed", "discover_tools"]

_DISCOVERY_TIMEOUT = 10.0
_CALL_TIMEOUT = 30.0


@asynccontextmanager
async def _connect(
    spec: ConnectorSpec, *, secrets: SecretProvider | None = None
) -> AsyncIterator[Any]:
    from mcp import ClientSession, StdioServerParameters

    if spec.mcp_transport == "stdio":
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(
            command=spec.mcp_command or "", args=list(spec.mcp_args), env=None
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            yield session
        return

    from mcp.client.streamable_http import streamable_http_client

    headers: dict[str, str] = {}
    if spec.auth_ref is not None:
        if secrets is None:
            raise ConnectorDenied("secret_unavailable")
        try:
            token = await secrets.resolve(spec.auth_ref)
        except SecretNotFound:
            raise ConnectorDenied("secret_unavailable") from None
        headers["Authorization"] = f"Bearer {token}"
    from mcp.client.streamable_http import create_mcp_http_client

    client = create_mcp_http_client(headers=headers or None)
    try:
        async with (
            streamable_http_client(spec.base_url, http_client=client) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            yield session
    finally:
        await client.aclose()


async def discover_tools(
    spec: ConnectorSpec,
    *,
    secrets: SecretProvider | None = None,
    timeout: float | None = None,
) -> list[tuple[str, str]]:
    """The server's tools as ``(name, description)`` pairs."""
    limit = timeout if timeout is not None else _DISCOVERY_TIMEOUT

    async def _run() -> list[tuple[str, str]]:
        async with _connect(spec, secrets=secrets) as session:
            result = await session.list_tools()
        return [(tool.name, tool.description or "") for tool in result.tools]

    try:
        return await asyncio.wait_for(_run(), limit)
    except ConnectorDenied:
        raise
    except Exception:  # noqa: BLE001  # every failure is the same to the caller
        raise ConnectorDenied("connector_unavailable") from None


def _result_payload(result: Any) -> Any:
    structured = getattr(result, "structuredContent", None)
    if structured is None:
        structured = getattr(result, "structured_content", None)
    if structured is not None:
        return structured
    texts = [
        getattr(item, "text", "")
        for item in getattr(result, "content", None) or ()
        if getattr(item, "text", None)
    ]
    return {"text": "\n".join(texts)} if texts else {}


async def call_tool(
    spec: ConnectorSpec,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    *,
    secrets: SecretProvider | None = None,
    timeout: float | None = None,
) -> Any:
    limit = min(timeout if timeout is not None else _CALL_TIMEOUT, float(spec.timeout_seconds))

    async def _run() -> Any:
        async with _connect(spec, secrets=secrets) as session:
            return await session.call_tool(tool_name, arguments or {})

    try:
        result = await asyncio.wait_for(_run(), limit)
    except ConnectorDenied:
        raise
    except Exception:  # noqa: BLE001
        raise ConnectorDenied("connector_unavailable") from None
    if getattr(result, "isError", False) or getattr(result, "is_error", False):
        raise ConnectorDenied("tool_error")
    payload = _result_payload(result)
    if len(json.dumps(payload, default=str)) > spec.max_response_bytes:
        raise ConnectorDenied("response_too_large")
    return payload


def _handler(
    spec: ConnectorSpec, tool_name: str, secrets: SecretProvider | None
) -> Callable[..., Any]:
    async def call(**kwargs: Any) -> Any:
        arguments = kwargs.get("arguments")
        if arguments is None:
            arguments = dict(kwargs)
        return await call_tool(spec, tool_name, arguments, secrets=secrets)

    return call


def command_allowed(spec: ConnectorSpec, allowed: Collection[str] | None) -> bool:
    """Whether this connector may start its stdio command in this process.

    ``None`` means unrestricted, for library callers and tests; every production
    caller (the gateway, the health check) passes an explicit collection, and an
    empty one allows no stdio command.
    """
    if spec.mcp_transport != "stdio":
        return True
    if allowed is None:
        return True
    return spec.mcp_command in allowed


async def build_mcp_tools(
    specs: list[ConnectorSpec],
    *,
    secrets: SecretProvider | None = None,
    allowed_commands: Collection[str] | None = None,
) -> list[ToolSpec]:
    """One tool per server tool, named ``<connector-id>.<tool>``.

    A discovery failure raises :class:`ConnectorDenied` so the caller can skip
    that one connector; tool names are globally unique, so a clash raises.
    """
    tools: list[ToolSpec] = []
    seen: set[str] = set()
    for spec in specs:
        if not spec.enabled or spec.kind != "mcp" or spec.mcp_transport is None:
            continue
        if not command_allowed(spec, allowed_commands):
            raise ConnectorDenied("command_not_allowed")
        discovered = await discover_tools(spec, secrets=secrets)
        risk = spec.risk_level or "L2"
        for name, _description in discovered:
            tool_id = f"{spec.connector_id}.{name}"
            if tool_id in seen:
                raise ValueError(f"duplicate tool_id {tool_id!r}")
            seen.add(tool_id)
            tools.append(
                ToolSpec(
                    tool_id=tool_id,
                    handler=_handler(spec, name, secrets),
                    data_classes=tuple(spec.data_classes),
                    requires_approval=risk in ("L3", "L4"),
                    egress="third_party",
                    write=True,
                    risk_level=risk,
                    delegation=spec.delegation,
                )
            )
    return tools
