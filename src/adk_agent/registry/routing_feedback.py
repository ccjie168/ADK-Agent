"""File-backed routing feedback signals (ADR-0066)."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from datetime import datetime
from pathlib import Path

from ..semantics import RoutingFeedbackSignal
from ..semantics.store import RoutingFeedbackStoreUnavailable
from .paths import safe_join

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
_FILE = "feedback.json"
_Signals = list[RoutingFeedbackSignal]


class FileRoutingFeedbackStore:
    """One feedback list per tenant under ``<root>/<tenant>/feedback.json``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._lock = threading.Lock()

    def _path(self, tenant: str) -> Path:
        return safe_join(self.root, tenant, _FILE, pattern=_NAME.pattern)

    async def add(self, tenant: str, signal: RoutingFeedbackSignal) -> RoutingFeedbackSignal:
        if signal.tenant != tenant:
            raise ValueError("feedback signal tenant does not match store tenant")
        path = self._path(tenant)
        with self._lock:
            signals = self._read(path) if path.is_file() else []
            signals.append(signal)
            self._write(path, signals)
        return signal

    async def list(self, tenant: str) -> _Signals:
        path = self._path(tenant)
        if not path.is_file():
            return []
        return self._read(path)

    async def purge_expired(self, tenant: str, before: datetime) -> int:
        path = self._path(tenant)
        with self._lock:
            if not path.is_file():
                return 0
            signals = self._read(path)
            kept = [signal for signal in signals if signal.created_at >= before]
            removed = len(signals) - len(kept)
            if removed:
                self._write(path, kept)
        return removed

    def _write(self, path: Path, signals: _Signals) -> None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = (
                json.dumps(
                    [signal.model_dump(mode="json") for signal in signals],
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
            raise RoutingFeedbackStoreUnavailable(
                f"routing feedback write failed ({type(exc).__name__})"
            ) from exc

    @staticmethod
    def _read(path: Path) -> _Signals:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("feedback file must contain a JSON array")
            return [RoutingFeedbackSignal.model_validate(item) for item in raw]
        except Exception as exc:  # noqa: BLE001
            raise RoutingFeedbackStoreUnavailable(
                f"routing feedback read failed ({type(exc).__name__})"
            ) from exc


__all__ = ["FileRoutingFeedbackStore"]
