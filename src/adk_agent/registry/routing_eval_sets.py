"""File-backed versioned routing eval sets (ADR-0066)."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path

from ..semantics import RoutingEvalSet
from ..semantics.store import RoutingEvalSetStoreUnavailable
from .paths import safe_join

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
_FILE = "eval_sets.json"
_Sets = list[RoutingEvalSet]


def _version_key(version: str) -> tuple[int, ...]:
    parts = version.split(".")
    if all(part.isdigit() for part in parts):
        return tuple(int(part) for part in parts)
    return (0,)


class FileRoutingEvalSetStore:
    """Versioned eval sets per tenant under ``<root>/<tenant>/eval_sets.json``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._lock = threading.Lock()

    def _path(self, tenant: str) -> Path:
        return safe_join(self.root, tenant, _FILE, pattern=_NAME.pattern)

    async def save(self, tenant: str, eval_set: RoutingEvalSet) -> RoutingEvalSet:
        path = self._path(tenant)
        with self._lock:
            items = self._read(path) if path.is_file() else []
            for index, item in enumerate(items):
                if item.suite_id == eval_set.suite_id and item.version == eval_set.version:
                    items[index] = eval_set
                    break
            else:
                items.append(eval_set)
            self._write(path, items)
        return eval_set

    async def current(self, tenant: str, suite_id: str) -> RoutingEvalSet | None:
        path = self._path(tenant)
        if not path.is_file():
            return None
        matches = [item for item in self._read(path) if item.suite_id == suite_id]
        if not matches:
            return None
        return max(matches, key=lambda item: _version_key(item.version))

    async def list(self, tenant: str) -> _Sets:
        path = self._path(tenant)
        return self._read(path) if path.is_file() else []

    def _write(self, path: Path, items: _Sets) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = (
                json.dumps(
                    [item.model_dump(mode="json") for item in items],
                    indent=2,
                    sort_keys=True,
                )
                + "\n"
            )
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, delete=False
            ) as tmp:
                tmp.write(payload)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp_path = Path(tmp.name)
            os.replace(tmp_path, path)
        except Exception as exc:  # noqa: BLE001
            raise RoutingEvalSetStoreUnavailable(
                f"routing eval set write failed ({type(exc).__name__})"
            ) from exc

    @staticmethod
    def _read(path: Path) -> _Sets:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("eval sets file must contain a JSON array")
            return [RoutingEvalSet.model_validate(item) for item in raw]
        except Exception as exc:  # noqa: BLE001
            raise RoutingEvalSetStoreUnavailable(
                f"routing eval set read failed ({type(exc).__name__})"
            ) from exc


__all__ = ["FileRoutingEvalSetStore"]
