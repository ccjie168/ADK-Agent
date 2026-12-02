"""Asynchronous task API over agent runs (SLICE-350)."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from collections.abc import Awaitable, Callable, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
from typing import Any, Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import ValidationError

from .auth import BearerAuthMiddleware, OidcAuthMiddleware, resolve_http_auth
from .core import (
    TASK_TERMINAL,
    AuditEvent,
    AuditSink,
    FeedbackError,
    FeedbackRecord,
    FeedbackRequest,
    FeedbackStore,
    IdentityProvider,
    Principal,
    TaskError,
    TaskRecord,
    TaskRequest,
    TaskResult,
    TaskStore,
    validate_result,
)
from .metrics import MetricsRegistry
from .ratelimit import RateLimit, RateLimitMiddleware, build_rate_limiter
from .runtime.execution import dev_agent_ref

logger = logging.getLogger(__name__)

_LOCAL_SUBJECT = "task_user"


@dataclass(frozen=True)
class TaskOutcome:
    text: str
    citations: list[str] = field(default_factory=list)


TaskExecutor = Callable[[TaskRecord], Awaitable[TaskOutcome]]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _public(record: TaskRecord) -> dict[str, Any]:
    return {
        "task_id": record.task_id,
        "tenant": record.tenant,
        "agent": record.agent,
        "channel": record.channel,
        "status": record.status,
        "created_at": record.created_at.isoformat(),
        "updated_at": record.updated_at.isoformat(),
        "started_at": record.started_at.isoformat() if record.started_at else None,
        "finished_at": record.finished_at.isoformat() if record.finished_at else None,
        "result": record.result.model_dump(mode="json") if record.result else None,
        "error_code": record.error_code,
    }


def _public_feedback(record: FeedbackRecord) -> dict[str, Any]:
    return {
        "feedback_id": record.feedback_id,
        "task_id": record.task_id,
        "agent": record.agent,
        "channel": record.channel,
        "score": record.score,
        "comment": record.comment,
        "created_at": record.created_at.isoformat(),
    }


def build_task_app(
    executor: TaskExecutor,
    store: TaskStore,
    *,
    agents: Iterable[str],
    host: str = "127.0.0.1",
    auth_token: str | None = None,
    allow_unauthenticated: bool = False,
    oidc: IdentityProvider | None = None,
    roles: Iterable[str] | None = None,
    audit: AuditSink | None = None,
    metrics: MetricsRegistry | None = None,
    rate_limit: RateLimit | None = None,
    feedback: FeedbackStore | None = None,
) -> FastAPI:
    """Build the task API. Callers may only read and cancel their own tasks."""
    token = resolve_http_auth(host, auth_token, allow_unauthenticated) if oidc is None else None
    expose_metrics = metrics is not None
    metrics = metrics if metrics is not None else MetricsRegistry()
    known_agents = frozenset(agents)
    local_principal = Principal(
        tenant="local",
        subject=_LOCAL_SUBJECT,
        kind="service",
        roles=list(roles or ["requester"]),
    )
    running: dict[str, asyncio.Task[None]] = {}

    def _forget(_done: asyncio.Task[None], *, task_id: str) -> None:
        running.pop(task_id, None)

    @asynccontextmanager
    async def _lifespan(_app: FastAPI):
        try:
            yield
        finally:
            for task in list(running.values()):
                task.cancel()
            running.clear()

    app = FastAPI(title="ADK Task API", docs_url=None, redoc_url=None, lifespan=_lifespan)

    def _principal(request: Request) -> Principal:
        found = getattr(request.state, "principal", None)
        return found if found is not None else local_principal

    async def _emit(
        action: str,
        record: TaskRecord,
        status: Literal["ok", "error", "denied"],
        error_code: str | None = None,
    ) -> None:
        if audit is None:
            return
        await audit.emit(
            AuditEvent(
                event_id=uuid.uuid4().hex,
                run_id=record.task_id,
                trace_id=uuid.uuid4().hex,
                tenant=record.tenant,
                principal=record.principal,
                agent_ref=dev_agent_ref(record.agent),
                action=action,
                target=record.task_id,
                args_hash=_hash(record.input),
                status=status,
                error_code=error_code,
                timestamp=_now(),
            )
        )

    async def _fail(record: TaskRecord, code: str) -> None:
        """Write a terminal failure unless the task already reached a terminal state."""
        try:
            fresh = store.get(record.tenant, record.task_id)
        except TaskError:
            logger.exception("task store failed while failing %s", record.task_id)
            return
        if fresh is None or fresh.status in TASK_TERMINAL:
            return
        fresh.status = "FAILED_FINAL"
        fresh.error_code = code
        fresh.finished_at = _now()
        fresh.updated_at = fresh.finished_at
        try:
            store.update(fresh)
        except TaskError:
            logger.exception("task store failed while failing %s", record.task_id)
            return
        await _emit("task.failed", fresh, "error", code)
        metrics.inc("adk_tasks_total", {"status": "failed"})

    async def _execute(record: TaskRecord) -> None:
        try:
            started = _now()
            record.status = "RUNNING"
            record.started_at = started
            record.updated_at = started
            store.update(record)
            if record.deadline is not None and record.deadline <= started:
                await _fail(record, "deadline_exceeded")
                return
            outcome = await executor(record)
            if record.validation is not None:
                report = validate_result(outcome.text, outcome.citations, record.validation)
                if not report.passed:
                    await _fail(record, "validation_failed")
                    return
        except asyncio.CancelledError:
            try:
                fresh = store.get(record.tenant, record.task_id)
                if fresh is not None and fresh.status not in TASK_TERMINAL:
                    fresh.status = "CANCELLED"
                    fresh.finished_at = _now()
                    fresh.updated_at = fresh.finished_at
                    store.update(fresh)
            except TaskError:
                logger.exception("task store failed while cancelling %s", record.task_id)
            raise
        except TaskError:
            logger.exception("task store failed while running %s", record.task_id)
            return
        except Exception:  # noqa: BLE001  # fixed code; details stay in logs
            logger.exception("task execution failed for %s", record.task_id)
            await _fail(record, "execution_failed")
            return
        try:
            fresh = store.get(record.tenant, record.task_id)
        except TaskError:
            logger.exception("task store failed while completing %s", record.task_id)
            return
        if fresh is None or fresh.status in TASK_TERMINAL:
            return
        fresh.result = TaskResult(text=outcome.text, citations=list(outcome.citations))
        fresh.status = "COMPLETED"
        fresh.finished_at = _now()
        fresh.updated_at = fresh.finished_at
        try:
            store.update(fresh)
        except TaskError:
            logger.exception("task store failed while completing %s", record.task_id)
            return
        await _emit("task.completed", fresh, "ok")
        metrics.inc("adk_tasks_total", {"status": "completed"})

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    if expose_metrics:

        @app.get("/metrics")
        async def metrics_endpoint() -> PlainTextResponse:
            return PlainTextResponse(
                metrics.render(), media_type="text/plain; version=0.0.4; charset=utf-8"
            )

    @app.post("/v1/tasks")
    async def create_task(request: Request) -> JSONResponse:
        try:
            body: Any = await request.json()
        except ValueError:
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        try:
            payload = TaskRequest.model_validate(body)
        except ValidationError:
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        if payload.agent not in known_agents:
            return JSONResponse({"error": "unknown_agent"}, status_code=400)
        caller = _principal(request)
        if payload.idempotency_key is not None:
            try:
                existing = store.find_by_idempotency(caller.tenant, payload.idempotency_key)
            except TaskError:
                return JSONResponse({"error": "task_store_unavailable"}, status_code=503)
            if existing is not None:
                if (
                    existing.agent != payload.agent
                    or existing.input != payload.input
                    or existing.channel != payload.channel
                    or existing.deadline != payload.deadline
                    or existing.validation != payload.validation
                ):
                    return JSONResponse({"error": "idempotency_conflict"}, status_code=409)
                return JSONResponse(_public(existing), status_code=200)
        now = _now()
        record = TaskRecord(
            task_id=uuid.uuid4().hex,
            tenant=caller.tenant,
            principal=caller,
            agent=payload.agent,
            channel=payload.channel,
            input=payload.input,
            idempotency_key=payload.idempotency_key,
            deadline=payload.deadline,
            validation=payload.validation,
            created_at=now,
            updated_at=now,
        )
        try:
            store.create(record)
        except TaskError:
            logger.exception("task store failed while creating a task")
            return JSONResponse({"error": "task_store_unavailable"}, status_code=503)
        await _emit("task.created", record, "ok")
        metrics.inc("adk_tasks_total", {"status": "created"})
        task = asyncio.create_task(_execute(record))
        running[record.task_id] = task
        task.add_done_callback(partial(_forget, task_id=record.task_id))
        return JSONResponse(
            {
                "task_id": record.task_id,
                "status": record.status,
                "created_at": record.created_at.isoformat(),
            },
            status_code=202,
        )

    @app.get("/v1/tasks/{task_id}")
    async def get_task(task_id: str, request: Request) -> JSONResponse:
        caller = _principal(request)
        try:
            record = store.get(caller.tenant, task_id)
        except TaskError:
            return JSONResponse({"error": "task_store_unavailable"}, status_code=503)
        if record is None:
            return JSONResponse({"error": "task_not_found"}, status_code=404)
        return JSONResponse(_public(record), status_code=200)

    @app.post("/v1/tasks/{task_id}/cancel")
    async def cancel_task(task_id: str, request: Request) -> JSONResponse:
        caller = _principal(request)
        try:
            record = store.get(caller.tenant, task_id)
        except TaskError:
            return JSONResponse({"error": "task_store_unavailable"}, status_code=503)
        if record is None:
            return JSONResponse({"error": "task_not_found"}, status_code=404)
        if record.status in TASK_TERMINAL:
            return JSONResponse({"error": "task_terminal"}, status_code=409)
        record.status = "CANCELLED"
        record.finished_at = _now()
        record.updated_at = record.finished_at
        try:
            store.update(record)
        except TaskError:
            return JSONResponse({"error": "task_store_unavailable"}, status_code=503)
        task = running.pop(task_id, None)
        if task is not None and not task.done():
            task.cancel()
        await _emit("task.cancelled", record, "ok")
        metrics.inc("adk_tasks_total", {"status": "cancelled"})
        return JSONResponse(_public(record), status_code=200)

    async def _emit_feedback(record: TaskRecord, item: FeedbackRecord, caller: Principal) -> None:
        if audit is None:
            return
        await audit.emit(
            AuditEvent(
                event_id=uuid.uuid4().hex,
                run_id=record.task_id,
                trace_id=uuid.uuid4().hex,
                tenant=caller.tenant,
                principal=caller,
                agent_ref=dev_agent_ref(record.agent),
                action="feedback.recorded",
                target=record.task_id,
                args_hash=_hash(f"{item.score}:{item.comment}"),
                status="ok",
                error_code=None,
                timestamp=_now(),
            )
        )

    @app.post("/v1/tasks/{task_id}/feedback")
    async def add_feedback(task_id: str, request: Request) -> JSONResponse:
        if feedback is None:
            return JSONResponse({"error": "feedback_not_configured"}, status_code=404)
        try:
            body: Any = await request.json()
        except ValueError:
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        try:
            payload = FeedbackRequest.model_validate(body)
        except ValidationError:
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        caller = _principal(request)
        try:
            record = store.get(caller.tenant, task_id)
        except TaskError:
            return JSONResponse({"error": "task_store_unavailable"}, status_code=503)
        if record is None:
            return JSONResponse({"error": "task_not_found"}, status_code=404)
        if record.status != "COMPLETED":
            return JSONResponse({"error": "task_not_completed"}, status_code=409)
        item = FeedbackRecord(
            feedback_id=uuid.uuid4().hex,
            tenant=caller.tenant,
            task_id=record.task_id,
            agent=record.agent,
            channel=record.channel,
            score=payload.score,
            comment=payload.comment,
            created_at=_now(),
        )
        try:
            feedback.add(item)
        except FeedbackError:
            logger.exception("feedback store failed while adding feedback")
            return JSONResponse({"error": "feedback_store_unavailable"}, status_code=503)
        await _emit_feedback(record, item, caller)
        return JSONResponse(_public_feedback(item), status_code=201)

    @app.get("/v1/feedback")
    async def list_feedback(
        request: Request, agent: str | None = None, limit: str = "100"
    ) -> JSONResponse:
        if feedback is None:
            return JSONResponse({"error": "feedback_not_configured"}, status_code=404)
        try:
            value = int(limit)
        except ValueError:
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        if value < 1 or value > 1000:
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        caller = _principal(request)
        try:
            items = feedback.list(caller.tenant, agent=agent, limit=value)
        except FeedbackError:
            logger.exception("feedback store failed while listing feedback")
            return JSONResponse({"error": "feedback_store_unavailable"}, status_code=503)
        return JSONResponse([_public_feedback(item) for item in items], status_code=200)

    if rate_limit is not None:
        app.add_middleware(
            RateLimitMiddleware,
            limiter=build_rate_limiter(rate_limit, surface="tasks", metrics=metrics),
            surface="tasks",
            exempt=frozenset({"/healthz", "/metrics"}),
            metrics=metrics,
        )
    if oidc is not None:
        app.add_middleware(OidcAuthMiddleware, provider=oidc, open_paths=frozenset({"/healthz"}))
    elif token:
        app.add_middleware(BearerAuthMiddleware, token=token, open_paths=frozenset({"/healthz"}))
    return app


__all__ = ["TaskExecutor", "TaskOutcome", "build_task_app"]
