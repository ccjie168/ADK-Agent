"""File-backed scenario instantiation records (ADR-0048, slice 1)."""

from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path

from ..core.scenarios import InstantiatedScenario
from .paths import safe_join


class ScenarioStoreError(Exception):
    """The scenario record store cannot be read or written."""


class ScenarioStoreUnavailable(ScenarioStoreError):
    """A record exists but cannot be parsed."""


class ScenarioConflict(ScenarioStoreError):
    """The same (tenant, template, version) already records a different run."""


class FileScenarioStore:
    """One record per ``(tenant, template id, template version)``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._lock = threading.Lock()

    def _path(self, tenant: str, template_id: str, version: str) -> Path:
        return safe_join(self.root, tenant, template_id, f"{version}.json")

    async def put(self, record: InstantiatedScenario) -> InstantiatedScenario:
        path = self._path(record.tenant, record.template_id, record.template_version)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = record.model_dump_json(indent=2) + "\n"
        with self._lock:
            if path.is_file():
                existing = self._read(path)
                if existing == record:
                    return existing
                raise ScenarioConflict(
                    f"{record.tenant}/{record.template_id}@{record.template_version} "
                    "is already recorded with a different instantiation"
                )
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, delete=False
            ) as tmp:
                tmp.write(payload)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp_path = Path(tmp.name)
            try:
                os.replace(tmp_path, path)
            finally:
                tmp_path.unlink(missing_ok=True)
        return record

    async def get(self, tenant: str, template_id: str, version: str) -> InstantiatedScenario | None:
        path = self._path(tenant, template_id, version)
        if not path.is_file():
            return None
        return self._read(path)

    async def list(self, tenant: str) -> list[InstantiatedScenario]:
        base = safe_join(self.root, tenant)
        if not base.is_dir():
            return []
        records = [self._read(path) for path in sorted(base.glob("*/*.json"))]
        return sorted(records, key=lambda record: (record.template_id, record.template_version))

    async def remove(self, tenant: str, template_id: str, version: str) -> bool:
        """Drop one record; only instantiation rollback calls this."""
        path = self._path(tenant, template_id, version)
        with self._lock:
            if not path.is_file():
                return False
            path.unlink()
        return True

    @staticmethod
    def _read(path: Path) -> InstantiatedScenario:
        try:
            return InstantiatedScenario.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ScenarioStoreUnavailable(f"unreadable scenario record {path.name}") from exc


__all__ = [
    "FileScenarioStore",
    "ScenarioConflict",
    "ScenarioStoreError",
    "ScenarioStoreUnavailable",
]
