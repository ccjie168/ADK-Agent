#!/usr/bin/env python3
"""Require threat-model and evidence sections on active slices, and real test references."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPECS = ROOT / "docs" / "specs"
TESTS = ROOT / "tests"

REQUIRED = (
    ("## 意图", "intent"),
    ("## 完成判据", "acceptance"),
    ("## 反例", "counterexamples"),
    ("## 5 问威胁建模", "threat-model"),
    ("## 证据", "evidence"),
)
STATUS = re.compile(r"^状态:\s*(\w+)", re.MULTILINE)
SLICE_NUMBER = re.compile(r"SLICE-(\d+)")
CONTRACTS = ROOT / "docs" / "contracts"
# SLICE-146 introduced the reference check; earlier specs are historical records and keep their citations.
REFERENCE_FLOOR = 146
TEST_NAME = "test_[A-Za-z0-9_]+"
TEST_REF = re.compile(rf"`(?:[A-Za-z0-9_./-]+::)?({TEST_NAME})(?:\(\))?`")


def missing_sections(text: str) -> list[str]:
    return [label for header, label in REQUIRED if header not in text]


def _test_functions(nodes: list[ast.stmt]) -> list[str]:
    return [
        node.name
        for node in nodes
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
        and node.name.startswith("test_")
    ]


def defined_tests(directory: Path = TESTS) -> set[str]:
    names: set[str] = set()
    for path in directory.rglob("*.py"):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        names.update(_test_functions(tree.body))
        for node in tree.body:
            if isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
                names.update(_test_functions(node.body))
    return names


def check_file(path: Path, known_tests: set[str] | None = None) -> list[str]:
    text = path.read_text(encoding="utf-8")
    match = STATUS.search(text)
    if match and match.group(1) == "merged":
        return []
    problems = missing_sections(text)
    number = SLICE_NUMBER.search(path.name)
    if known_tests is not None and number is not None and int(number.group(1)) >= REFERENCE_FLOOR:
        unknown = sorted(set(TEST_REF.findall(text)) - known_tests)
        problems.extend(f"unknown-test:{name}" for name in unknown)
    return problems


def check_dir(directory: Path, known_tests: set[str] | None = None) -> list[tuple[Path, list[str]]]:
    failures = []
    for path in sorted(directory.glob("SLICE-*.md")):
        problems = check_file(path, known_tests)
        if problems:
            failures.append((path, problems))
    return failures


def guard_body(text: str) -> str | None:
    """Return the body of the first `## 守护用例` section, ignoring fenced headings."""
    fence = False
    body: list[str] | None = None
    for line in text.splitlines():
        if line.strip().startswith("```"):
            fence = not fence
            if body is not None:
                body.append(line)
            continue
        if not fence and line.startswith("## "):
            if body is not None:
                break
            if line.strip() == "## 守护用例":
                body = []
            continue
        if body is not None:
            body.append(line)
    return None if body is None else "\n".join(body)


def check_contract(path: Path, known_tests: set[str]) -> list[str]:
    body = guard_body(path.read_text(encoding="utf-8"))
    if body is None:
        return ["missing-guards"]
    names = set(TEST_REF.findall(body))
    if not names:
        return ["no-guards"]
    return sorted(f"unknown-test:{name}" for name in names - known_tests)


def check_contract_dir(directory: Path, known_tests: set[str]) -> list[tuple[Path, list[str]]]:
    failures = []
    for path in sorted(directory.glob("*.md")):
        if path.name == "README.md":
            continue
        problems = check_contract(path, known_tests)
        if problems:
            failures.append((path, problems))
    return failures


def main() -> int:
    tests = defined_tests()
    failures = check_dir(SPECS, tests)
    failures.extend(check_contract_dir(CONTRACTS, tests))
    if failures:
        for path, problems in failures:
            print(f"[FAIL] {path.name}: {', '.join(problems)}")
        return 1
    print(
        "specs: active slices have intent, acceptance, counterexamples, threat-model, "
        "evidence and only real test references; contracts cite existing guard tests"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
