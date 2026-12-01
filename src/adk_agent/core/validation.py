"""Result validation rules (SLICE-351). Pure checks, no model calls."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ResultValidationPolicy(BaseModel):
    """Caller-declared shape checks applied before a task result is accepted."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    require_citations: bool = False
    min_citations: int = Field(default=0, ge=0, le=50)
    max_chars: int | None = Field(default=None, gt=0, le=100000)

    @property
    def citations_required(self) -> int:
        if self.min_citations > 0:
            return self.min_citations
        return 1 if self.require_citations else 0


ValidationCode = Literal["empty_result", "missing_citations", "result_too_long"]


class ValidationFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: ValidationCode
    message: str


class ValidationReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    passed: bool
    findings: list[ValidationFinding] = Field(default_factory=list)


def validate_result(
    text: str, citations: list[str], policy: ResultValidationPolicy
) -> ValidationReport:
    findings: list[ValidationFinding] = []
    if not text.strip():
        findings.append(ValidationFinding(code="empty_result", message="result text is empty"))
    required = policy.citations_required
    sources = [citation for citation in citations if citation.strip()]
    if len(sources) < required:
        findings.append(
            ValidationFinding(
                code="missing_citations",
                message=f"result needs at least {required} citation(s)",
            )
        )
    if policy.max_chars is not None and len(text) > policy.max_chars:
        findings.append(
            ValidationFinding(
                code="result_too_long",
                message=f"result exceeds {policy.max_chars} characters",
            )
        )
    return ValidationReport(passed=not findings, findings=findings)


__all__ = [
    "ResultValidationPolicy",
    "ValidationCode",
    "ValidationFinding",
    "ValidationReport",
    "validate_result",
]
