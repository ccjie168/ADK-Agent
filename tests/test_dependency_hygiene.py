"""Lock the filelock security floor and the accepted-risk removal (SLICE-403)."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
LOCKS = (ROOT / "requirements/runtime.lock", ROOT / "requirements/dev.lock")


def _pinned(lock: Path, name: str) -> str:
    match = re.search(rf"^{name}==(\S+)", lock.read_text(encoding="utf-8"), re.MULTILINE)
    assert match is not None, f"{name} missing from {lock.name}"
    return match.group(1)


def _version(text: str) -> tuple[int, int, int]:
    return tuple(int(part) for part in text.split(".")[:3])  # type: ignore[return-value]


def test_locks_use_filelock_without_accepted_cves():
    for lock in LOCKS:
        assert _version(_pinned(lock, "filelock")) >= (4, 0, 0), lock.name

    accepted = yaml.safe_load((ROOT / ".trivyignore.yaml").read_text(encoding="utf-8"))
    assert [entry["id"] for entry in accepted["vulnerabilities"]] == ["CVE-2025-47273"]
    statements = [entry.get("statement", "") for entry in accepted["vulnerabilities"]]
    assert not any("filelock" in statement.lower() for statement in statements)


def test_litellm_security_floor_is_pinned():
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'litellm = \["litellm>=1\.109\.2,<1\.111\.1"\]', project)
    assert re.search(r'requires-python = ">=3\.11"', project)

    for lock in LOCKS:
        version = _version(_pinned(lock, "litellm"))
        assert (1, 109, 2) <= version < (1, 111, 1), lock.name
