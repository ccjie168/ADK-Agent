"""File-backed routing suggestions (ADR-0066)."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path

from ..semantics import RoutingSuggestion
from ..semantics.store import RoutingSuggestionStoreUnavailable
from .paths import safe_join

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
_FILE = "suggestions.json"
_Suggestions = list[RoutingSuggestion]


class FileRoutingSuggestionStore:
    """One suggestion list per tenant under ``<root>/<tenant>/suggestions.json``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._lock = threading.Lock()

    def _path(self, tenant: str) -> Path:
        return safe_join(self.root, tenant, _FILE, pattern=_NAME.pattern)

    async def add(self, tenant: str, suggestion: RoutingSuggestion) -> RoutingSuggestion:
        if suggestion.tenant != tenant:
            raise ValueError("suggestion tenant does not match store tenant")
        path = self._path(tenant)
        with self._lock:
            items = self._read(path) if path.is_file() else []
            if any(item.suggestion_id == suggestion.suggestion_id for item in items):
                raise ValueError("suggestion_id already exists")
            items.append(suggestion)
            self._write(path, items)
        return suggestion

    async def save(self, tenant: str, suggestion: RoutingSuggestion) -> RoutingSuggestion:
        if suggestion.tenant != tenant:
            raise ValueError("suggestion tenant does not match store tenant")
        path = self._path(tenant)
        with self._lock:
            items = self._read(path) if path.is_file() else []
            replaced = False
            for index, item in enumerate(items):
                if item.suggestion_id == suggestion.suggestion_id:
                    items[index] = suggestion
                    replaced = True
                    break
            if not replaced:
                items.append(suggestion)
            self._write(path, items)
        return suggestion

    async def list(self, tenant: str) -> _Suggestions:
        path = self._path(tenant)
        if not path.is_file():
            return []
        return self._read(path)

    async def get(self, tenant: str, suggestion_id: str) -> RoutingSuggestion | None:
        for item in await self.list(tenant):
            if item.suggestion_id == suggestion_id:
                return item
        return None

    def _write(self, path: Path, items: _Suggestions) -> None:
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
            raise RoutingSuggestionStoreUnavailable(
                f"routing suggestion write failed ({type(exc).__name__})"
            ) from exc

    @staticmethod
    def _read(path: Path) -> _Suggestions:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("suggestions file must contain a JSON array")
            return [RoutingSuggestion.model_validate(item) for item in raw]
        except Exception as exc:  # noqa: BLE001
            raise RoutingSuggestionStoreUnavailable(
                f"routing suggestion read failed ({type(exc).__name__})"
            ) from exc


__all__ = ["FileRoutingSuggestionStore"]
