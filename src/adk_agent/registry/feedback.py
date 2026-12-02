"""File-backed task feedback records (FR-015)."""

from __future__ import annotations

from pathlib import Path

from ..core import FeedbackError, FeedbackRecord
from .paths import UnsafePath, safe_join
from .tasks import atomic_write


class FileFeedbackStore:
    """One JSON file per feedback record under ``<root>/<tenant>/<feedback_id>.json``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, tenant: str, feedback_id: str) -> Path:
        return safe_join(self.root, tenant, f"{feedback_id}.json")

    def add(self, record: FeedbackRecord) -> FeedbackRecord:
        try:
            path = self._path(record.tenant, record.feedback_id)
        except UnsafePath as exc:
            raise FeedbackError("unsafe feedback path") from exc
        if path.exists():
            raise FeedbackError(f"feedback {record.feedback_id!r} already exists")
        atomic_write(path, record.model_dump_json())
        return record

    def list(
        self, tenant: str, *, agent: str | None = None, limit: int = 100
    ) -> list[FeedbackRecord]:
        try:
            directory = safe_join(self.root, tenant)
        except UnsafePath:
            return []
        if not directory.is_dir():
            return []
        records: list[FeedbackRecord] = []
        for path in directory.glob("*.json"):
            if not path.is_file():
                continue
            try:
                record = FeedbackRecord.model_validate_json(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if record.tenant != tenant:
                continue
            if agent is not None and record.agent != agent:
                continue
            records.append(record)
        records.sort(key=lambda item: (item.created_at, item.feedback_id), reverse=True)
        return records[:limit]


__all__ = ["FileFeedbackStore"]
