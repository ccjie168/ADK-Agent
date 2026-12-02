"""Standalone tool gateway service (ADR-0004)."""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import ValidationError

from ..auth import (
    BearerAuthMiddleware,
    OidcAuthMiddleware,
    bind_principal,
    resolve_http_auth,
)
from ..core import IdentityProvider, Invocation, ToolGatewayRequest, ToolGrant, ToolGrantStore
from ..metrics import MetricsRegistry
from ..ratelimit import RateLimit, RateLimitMiddleware, build_rate_limiter
from .gateway import (
    FunctionToolGateway,
    ToolDenied,
    ToolIdempotencyInProgress,
    ToolIdempotencyMissing,
    ToolRateLimited,
    ToolResultUnknown,
)
from .policy import GrantPolicyEngine

logger = logging.getLogger(__name__)

# Resolves the server-side manifest tool grants for an invocation (ADR-0028).
# Returning ``None`` means "no record"; raising means the authority is down.
ToolGrantResolver = Callable[[Invocation], Awaitable[list[ToolGrant] | None]]


def build_tool_gateway_app(
    gateway: FunctionToolGateway,
    *,
    host: str = "127.0.0.1",
    auth_token: str | None = None,
    allow_unauthenticated: bool = False,
    oidc: IdentityProvider | None = None,
    metrics: MetricsRegistry | None = None,
    rate_limit: RateLimit | None = None,
    grant_resolver: ToolGrantResolver | None = None,
    tool_grants: ToolGrantStore | None = None,
    trust_caller_policy: bool = False,
) -> FastAPI:
    """Build the tool gateway app. Every path except /healthz needs the token."""
    token = resolve_http_auth(host, auth_token, allow_unauthenticated) if oidc is None else None
    metrics = metrics if metrics is not None else MetricsRegistry()
    app = FastAPI(title="ADK Tool Gateway", docs_url=None, redoc_url=None)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/metrics")
    async def metrics_endpoint() -> PlainTextResponse:
        return PlainTextResponse(
            metrics.render(), media_type="text/plain; version=0.0.4; charset=utf-8"
        )

    @app.post("/v1/invoke")
    async def invoke(request: Request) -> JSONResponse:
        try:
            body: Any = await request.json()
        except ValueError:
            return JSONResponse({"error": "invalid json"}, status_code=400)
        try:
            call = ToolGatewayRequest.model_validate(body)
        except ValidationError:
            return JSONResponse({"error": "invalid request"}, status_code=400)

        invocation = call.invocation
        bound = bind_principal(request, invocation.principal)
        if bound is None:
            return JSONResponse({"error": "principal_mismatch"}, status_code=403)
        invocation = invocation.model_copy(update={"principal": bound})

        if grant_resolver is not None:
            try:
                resolved = await grant_resolver(invocation)
            except Exception:  # noqa: BLE001  # grant authority is down
                logger.exception("tool gateway grant resolution failure")
                return JSONResponse({"error": "grant_store_unavailable"}, status_code=503)
            if resolved is None:
                return JSONResponse({"error": "grant_unavailable"}, status_code=403)
            server_grants = resolved
        elif trust_caller_policy:
            server_grants = list(call.grants)
        elif tool_grants is not None:
            server_grants = []
        else:
            return JSONResponse({"error": "grant_unavailable"}, status_code=403)

        policy = GrantPolicyEngine(server_grants, overlay=tool_grants)
        tool_id = call.request.tool_id
        started = time.perf_counter()
        try:
            response = await gateway.invoke(invocation, call.request, policy)
        except ToolIdempotencyMissing:
            _record_tool_call(metrics, tool_id, "denied", started)
            return JSONResponse({"error": "idempotency_missing"}, status_code=400)
        except ToolIdempotencyInProgress:
            _record_tool_call(metrics, tool_id, "denied", started)
            return JSONResponse({"error": "idempotency_in_progress"}, status_code=409)
        except ToolResultUnknown:
            _record_tool_call(metrics, tool_id, "error", started)
            return JSONResponse({"error": "tool_result_unknown"}, status_code=502)
        except ToolRateLimited as exc:
            _record_tool_call(metrics, tool_id, "denied", started)
            return JSONResponse(
                {"error": "tool_rate_limited"},
                status_code=429,
                headers={"Retry-After": str(max(1, math.ceil(exc.retry_after)))},
            )
        except ToolDenied:
            _record_tool_call(metrics, tool_id, "denied", started)
            return JSONResponse({"error": "tool_denied"}, status_code=403)
        except Exception:  # noqa: BLE001
            _record_tool_call(metrics, tool_id, "error", started)
            logger.exception("tool gateway execution failure")
            return JSONResponse({"error": "tool_call_failed"}, status_code=502)
        _record_tool_call(metrics, tool_id, "ok", started)

        try:
            payload = response.model_dump(mode="json")
        except Exception:  # noqa: BLE001
            logger.exception("tool output is not JSON serializable")
            return JSONResponse({"error": "tool_output_invalid"}, status_code=502)
        return JSONResponse(payload)

    if rate_limit is not None:
        app.add_middleware(
            RateLimitMiddleware,
            limiter=build_rate_limiter(rate_limit, surface="tool_gateway", metrics=metrics),
            surface="tool_gateway",
            exempt=frozenset({"/healthz", "/metrics"}),
            metrics=metrics,
        )
    if oidc is not None:
        app.add_middleware(OidcAuthMiddleware, provider=oidc, open_paths=frozenset({"/healthz"}))
    elif token:
        app.add_middleware(BearerAuthMiddleware, token=token, open_paths=frozenset({"/healthz"}))
    return app


def _record_tool_call(metrics: MetricsRegistry, tool: str, status: str, started: float) -> None:
    metrics.inc("adk_tool_calls_total", {"tool": tool, "status": status})
    metrics.observe(
        "adk_tool_call_duration_seconds",
        time.perf_counter() - started,
        {"tool": tool},
    )


__all__ = ["build_tool_gateway_app"]
