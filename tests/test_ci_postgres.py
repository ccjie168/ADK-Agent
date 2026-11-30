"""SLICE-341: the gate runs the database-backed tests against Postgres."""

from __future__ import annotations

from pathlib import Path

CI = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


def _gate_job() -> str:
    return CI.read_text(encoding="utf-8").split("frontend-audit", 1)[0]


def test_gate_runs_a_pgvector_service():
    job = _gate_job()

    assert "image: pgvector/pgvector:pg15@sha256:" in job
    assert "POSTGRES_DB: adk" in job
    assert "pg_isready -U adk" in job
    assert "127.0.0.1:5432:5432" in job


def test_gate_exports_the_database_url():
    job = _gate_job()

    assert "TEST_POSTGRES_URL: postgresql://adk@127.0.0.1:5432/adk" in job
    assert "postgresql://adk:" not in job
