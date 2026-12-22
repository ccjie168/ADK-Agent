"""Tenant routing configuration (ADR-0066)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

SelectorMode = Literal["off", "clarify_only"]


class RoutingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    selector: SelectorMode = "off"


__all__ = ["RoutingConfig", "SelectorMode"]
