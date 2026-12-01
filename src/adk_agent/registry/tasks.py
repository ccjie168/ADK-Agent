"""File-backed task records (SLICE-350)."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from ..core import TASK_TERMINAL, TaskConflict, TaskError, TaskRecord
from .paths import UnsafePath, safe_join


def _atomic_write(path: Path, payload: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        tmp.write(payload)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp_path = Path(tmp.name)
    try:
        os.replace(tmp_path, path)
    finally:
        tmp_path.unlink(missing_ok=True)


class FileTaskStore:
    """One JSON file per task under ``<root>/<tenant>/<task_id>.json``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, tenant: str, task_id: str) -> Path:
        return safe_join(self.root, tenant, f"{task_id}.json")

    def create(self, record: TaskRecord) -> TaskRecord:
        try:
            path = self._path(record.tenant, record.task_id)
        except UnsafePath as exc:
            raise TaskError("unsafe task path") from exc
        if path.exists():
            raise TaskConflict(f"task {record.task_id!r} already exists")
        _atomic_write(path, record.model_dump_json())
        return record

    def get(self, tenant: str, task_id: str) -> TaskRecord | None:
        try:
            path = self._path(tenant, task_id)
        except UnsafePath:
            return None
        if not path.is_file():
            return None
        try:
            return TaskRecord.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise TaskError("task record is unreadable") from exc

    def update(self, record: TaskRecord) -> TaskRecord:
        try:
            path = self._path(record.tenant, record.task_id)
        except UnsafePath as exc:
            raise TaskError("unsafe task path") from exc
        if not path.is_file():
            raise TaskError(f"task {record.task_id!r} does not exist")
        _atomic_write(path, record.model_dump_json())
        return record

    def find_by_idempotency(self, tenant: str, key: str) -> TaskRecord | None:
        try:
            directory = safe_join(self.root, tenant)
        except UnsafePath:
            return None
        if not directory.is_dir():
            return None
        for path in sorted(directory.glob("*.json")):
            try:
                record = TaskRecord.model_validate_json(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if record.idempotency_key == key:
                return record
        return None

    @staticmethod
    def is_terminal(record: TaskRecord) -> bool:
        return record.status in TASK_TERMINAL


__all__ = ["FileTaskStore"]
