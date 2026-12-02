"""Task feedback records for the evaluation loop (FR-015)."""

from __future__ import annotations

from datetime import datetime
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field


class FeedbackError(Exception):
    """A feedback record cannot be stored or read."""


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    score: int = Field(ge=1, le=5, strict=True)
    comment: str = Field(default="", max_length=2000)


class FeedbackRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    feedback_id: str = Field(min_length=1, max_length=128)
    tenant: str = Field(min_length=1)
    task_id: str = Field(min_length=1, max_length=128)
    agent: str = Field(min_length=1, max_length=128)
    channel: str = Field(default="api", min_length=1, max_length=32)
    score: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=2000)
    created_at: datetime


class FeedbackStore(Protocol):
    """Persist feedback records; every read is scoped by tenant."""

    def add(self, record: FeedbackRecord) -> FeedbackRecord: ...

    def list(
        self, tenant: str, *, agent: str | None = None, limit: int = 100
    ) -> list[FeedbackRecord]: ...


__all__ = ["FeedbackError", "FeedbackRecord", "FeedbackRequest", "FeedbackStore"]
