"""Routing feedback signals (ADR-0066)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..core import DataClass
from .routing import RouteDecision

FeedbackKind = Literal[
    "clarify_choice",
    "user_correction",
    "manual_escalation",
    "low_success_rate",
    "negative_feedback",
]
FeedbackSource = Literal["console_chat", "ask_ai", "api", "eval"]
FeedbackReviewStatus = Literal["pending", "accepted", "rejected"]

FEEDBACK_RETENTION_DAYS = 90
_SAFE_NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"


class RoutingFeedbackSignal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    signal_id: str = Field(pattern=_SAFE_NAME)
    tenant: str = Field(min_length=1, max_length=128)
    utterance: str = Field(min_length=1, max_length=2000)
    kind: FeedbackKind
    source: FeedbackSource = "api"
    chosen_agent: str | None = Field(default=None, min_length=1, max_length=128)
    expected_agent: str | None = Field(default=None, min_length=1, max_length=128)
    decision_snapshot: RouteDecision | None = None
    data_class: DataClass = "internal"
    created_at: datetime
    review_status: FeedbackReviewStatus = "pending"

    @field_validator("created_at")
    @classmethod
    def _timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value


__all__ = [
    "FEEDBACK_RETENTION_DAYS",
    "FeedbackKind",
    "FeedbackReviewStatus",
    "FeedbackSource",
    "RoutingFeedbackSignal",
]
