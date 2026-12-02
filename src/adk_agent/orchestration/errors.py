"""Plan execution failures."""

from __future__ import annotations

from datetime import datetime


class PlanError(Exception):
    """Base class for orchestration failures."""


class PlanDenied(PlanError):
    """The policy engine denied an agent invocation."""


class UnknownAgent(PlanError):
    """The plan references an agent the executor cannot resolve."""


class NoRoute(PlanError):
    """No routing step matched the input and there is no default."""


class ApprovalRequired(PlanError):
    error_code = "approval_required"


class ApprovalDeferred(PlanError):
    """The run stopped so a human can decide later (ADR-0049)."""

    error_code = "approval_deferred"

    def __init__(self, step_id: str, request_id: str, expires_at: datetime | None = None) -> None:
        super().__init__(f"step {step_id!r} is waiting for approval {request_id!r}")
        self.step_id = step_id
        self.request_id = request_id
        self.expires_at = expires_at


class ApprovalDenied(PlanError):
    error_code = "approval_denied"


class ApprovalTimeout(PlanError):
    error_code = "approval_timeout"


class ApprovalProtocolError(PlanError):
    error_code = "approval_protocol"


class SupervisorProtocolError(PlanError):
    error_code = "supervisor_protocol"


class SupervisorLimit(PlanError):
    error_code = "round_limit"


class PlanCancelled(PlanError):
    """The caller cancelled the plan."""


class PlanTimeout(PlanError):
    """The plan deadline expired."""


class StepTimeout(PlanError):
    def __init__(self, step_id: str, timeout_seconds: float) -> None:
        self.step_id = step_id
        self.timeout_seconds = timeout_seconds
        super().__init__(f"step {step_id!r} exceeded {timeout_seconds}s")


class BudgetExceeded(PlanError):
    def __init__(self, message: str, step_id: str | None = None) -> None:
        self.step_id = step_id
        super().__init__(message)


class StepCriteriaFailed(PlanError):
    """A step output did not meet its declared success criteria (FR-003)."""

    error_code = "success_criteria_failed"

    def __init__(self, step_id: str, rule: str) -> None:
        self.step_id = step_id
        self.rule = rule
        super().__init__(f"step {step_id!r} failed its success criteria ({rule})")


class PlanExecutionError(PlanError):
    def __init__(self, step_id: str, error: Exception) -> None:
        self.step_id = step_id
        self.error = error
        super().__init__(f"step {step_id!r} failed: {error}")
