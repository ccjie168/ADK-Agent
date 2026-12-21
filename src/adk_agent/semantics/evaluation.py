"""Routing evaluation set models (ADR-0065)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..core import DataClass

_SAFE_NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"


class RoutingEvalCase(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=_SAFE_NAME)
    utterance: str = Field(min_length=1)
    expected_agent: str = Field(min_length=1)
    expected_version: str | None = Field(default=None, pattern=_SAFE_NAME)
    acceptable_agents: list[str] = Field(default_factory=list)
    roles: list[str] = Field(default_factory=list)
    data_classes: list[DataClass] | None = None


class RoutingEvalSet(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    suite_id: str = Field(pattern=_SAFE_NAME)
    version: str = Field(pattern=_SAFE_NAME)
    cases: list[RoutingEvalCase] = Field(min_length=1)

    @model_validator(mode="after")
    def _valid_cases(self) -> RoutingEvalSet:
        ids = {case.id for case in self.cases}
        if len(ids) != len(self.cases):
            raise ValueError("case ids must be unique within a routing eval set")
        return self


__all__ = ["RoutingEvalCase", "RoutingEvalSet"]
