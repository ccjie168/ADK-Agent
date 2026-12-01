"""SLICE-351: result validation rules."""

from __future__ import annotations

from adk_agent.core import ResultValidationPolicy, validate_result


def test_result_validation_rejects_an_empty_result():
    report = validate_result("   ", [], ResultValidationPolicy())

    assert report.passed is False
    assert [finding.code for finding in report.findings] == ["empty_result"]


def test_result_validation_requires_citations():
    policy = ResultValidationPolicy(require_citations=True)

    missing = validate_result("the answer", [], policy)
    enough = validate_result("the answer", ["doc-1"], policy)

    assert missing.passed is False
    assert [finding.code for finding in missing.findings] == ["missing_citations"]
    assert enough.passed is True
    assert enough.findings == []


def test_result_validation_passes_with_enough_citations():
    policy = ResultValidationPolicy(min_citations=2)

    short = validate_result("the answer", ["doc-1"], policy)
    ok = validate_result("the answer", ["doc-1", "doc-2"], policy)

    assert short.passed is False
    assert [finding.code for finding in short.findings] == ["missing_citations"]
    assert ok.passed is True


def test_result_validation_ignores_empty_citations():
    policy = ResultValidationPolicy(require_citations=True)

    report = validate_result("the answer", ["", "   "], policy)

    assert report.passed is False
    assert [finding.code for finding in report.findings] == ["missing_citations"]


def test_result_validation_enforces_max_chars():
    policy = ResultValidationPolicy(max_chars=5)

    report = validate_result("too long", [], policy)

    assert report.passed is False
    assert [finding.code for finding in report.findings] == ["result_too_long"]
