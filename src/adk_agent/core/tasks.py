"""Asynchronous task records for the task API (SLICE-350)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .identity import Principal
from .validation import ResultValidationPolicy

TaskStatus = Literal["CREATED", "RUNNING", "COMPLETED", "FAILED_FINAL", "CANCELLED"]
TASK_TERMINAL: frozenset[str] = frozenset({"COMPLETED", "FAILED_FINAL", "CANCELLED"})


class TaskError(Exception):
    """A task record cannot be stored or read."""


class TaskConflict(TaskError):
    """A task id already exists with different content."""


class TaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    agent: str = Field(min_length=1, max_length=128)
    input: str = Field(min_length=1, max_length=8000)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
    channel: str = Field(default="api", min_length=1, max_length=32)
    deadline: datetime | None = None
    validation: ResultValidationPolicy | None = None

    @field_validator("deadline")
    @classmethod
    def _timezone_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("deadline must be timezone-aware")
        return value


class TaskResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    text: str
    citations: list[str] = Field(default_factory=list)


class TaskRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_id: str = Field(min_length=1, max_length=128)
    tenant: str = Field(min_length=1)
    principal: Principal
    agent: str = Field(min_length=1, max_length=128)
    channel: str = Field(default="api", min_length=1, max_length=32)
    input: str = Field(min_length=1, max_length=8000)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
    deadline: datetime | None = None
    validation: ResultValidationPolicy | None = None
    status: TaskStatus = "CREATED"
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: TaskResult | None = None
    error_code: str | None = None


class TaskStore(Protocol):
    """Persist task records; implementations scope every read by tenant."""

    def create(self, record: TaskRecord) -> TaskRecord: ...

    def get(self, tenant: str, task_id: str) -> TaskRecord | None: ...

    def update(self, record: TaskRecord) -> TaskRecord: ...

    def find_by_idempotency(self, tenant: str, key: str) -> TaskRecord | None: ...
