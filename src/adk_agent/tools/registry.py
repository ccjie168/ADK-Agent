"""Function tool registration."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from ..core import DataClass, DelegationMode, RiskLevel


@dataclass(frozen=True)
class ToolOutcome:
    """A handler result plus execution metadata for ``tool.call`` audit."""

    output: Any
    tool_kind: Literal["cli"] | None = None
    exit_code: int | None = None
    truncated: bool | None = None


@dataclass(frozen=True)
class ToolSpec:
    tool_id: str
    handler: Callable[..., Any]
    data_classes: tuple[DataClass, ...] = ()
    requires_approval: bool = False
    egress: Literal["none", "third_party"] = "none"
    write: bool = False
    idempotency_required: bool | None = None
    risk_level: RiskLevel | None = None
    delegation: DelegationMode = "service"
    max_calls_per_window: int | None = None
    rate_window_seconds: float = 60.0

    def __post_init__(self) -> None:
        max_calls = self.max_calls_per_window
        if max_calls is not None and (
            isinstance(max_calls, bool) or not isinstance(max_calls, int) or max_calls < 1
        ):
            raise ValueError("max_calls_per_window must be a positive integer")
        window = self.rate_window_seconds
        try:
            finite = math.isfinite(window)
        except (TypeError, OverflowError):
            finite = False
        if (
            isinstance(window, bool)
            or not isinstance(window, int | float)
            or not finite
            or window <= 0
        ):
            raise ValueError("rate_window_seconds must be a positive finite number")

    @property
    def requires_idempotency(self) -> bool:
        """L3/L4 force idempotency, otherwise default to write (ADR-0034)."""
        if self.risk_level in ("L3", "L4"):
            return True
        if self.idempotency_required is not None:
            return self.idempotency_required
        return self.write

    @property
    def needs_approval(self) -> bool:
        """True when the tool requires HITL, from the flag or L3/L4 risk (ADR-0031)."""
        return self.requires_approval or self.risk_level in ("L3", "L4")


class FunctionRegistry:
    def __init__(self, tools: list[ToolSpec]) -> None:
        if any(not tool.tool_id for tool in tools):
            raise ValueError("tool_id must be non-empty")
        self._tools = {tool.tool_id: tool for tool in tools}
        if len(self._tools) != len(tools):
            raise ValueError("duplicate tool_id")

    def get(self, tool_id: str) -> ToolSpec | None:
        return self._tools.get(tool_id)

    def specs(self) -> list[ToolSpec]:
        return list(self._tools.values())
