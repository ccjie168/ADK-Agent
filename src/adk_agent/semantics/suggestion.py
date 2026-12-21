"""Routing suggestions derived from feedback signals (ADR-0066)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .capability import CapabilityBinding
from .evaluation import RoutingEvalCase

SuggestionKind = Literal["add_label", "add_binding", "update_binding", "add_eval_case"]
SuggestionStatus = Literal["pending", "accepted", "rejected"]
_LABEL_KEYS = frozenset({"scheme_id", "concept_id", "label", "label_kind", "language"})
_SAFE_NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"


class RoutingSuggestion(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    suggestion_id: str = Field(pattern=_SAFE_NAME)
    tenant: str = Field(min_length=1, max_length=128)
    kind: SuggestionKind
    payload: dict[str, Any]
    evidence_signal_ids: list[str] = Field(default_factory=list)
    status: SuggestionStatus = "pending"
    reviewer: str | None = Field(default=None, min_length=1, max_length=128)
    created_at: datetime
    reviewed_at: datetime | None = None
    review_note: str | None = Field(default=None, max_length=500)

    @field_validator("created_at")
    @classmethod
    def _created_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value

    @field_validator("reviewed_at")
    @classmethod
    def _reviewed_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("reviewed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _valid_payload(self) -> RoutingSuggestion:
        if self.kind == "add_label":
            if not set(self.payload) <= _LABEL_KEYS:
                raise ValueError("add_label payload has unknown fields")
            for key in ("scheme_id", "concept_id", "label"):
                value = self.payload.get(key)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"add_label payload requires {key}")
            if self.payload.get("label_kind", "alt") not in {"pref", "alt", "hidden"}:
                raise ValueError("label_kind must be pref, alt or hidden")
            language = self.payload.get("language", "zh")
            if not isinstance(language, str) or not language.strip():
                raise ValueError("language must be a non-empty string")
        elif self.kind in {"add_binding", "update_binding"}:
            CapabilityBinding.model_validate(self.payload)
        else:
            RoutingEvalCase.model_validate(self.payload)
        return self


__all__ = ["RoutingSuggestion", "SuggestionKind", "SuggestionStatus"]
