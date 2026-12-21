"""File-backed capability bindings for single-host development (ADR-0065)."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from collections.abc import Sequence
from pathlib import Path

from ..semantics import CapabilityBinding
from ..semantics.store import CapabilityBindingStoreUnavailable
from .paths import safe_join

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
_FILE = "bindings.json"
_Bindings = list[CapabilityBinding]


class FileCapabilityBindingStore:
    """One binding list per tenant under ``<root>/<tenant>/bindings.json``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._lock = threading.Lock()

    def _path(self, tenant: str) -> Path:
        return safe_join(self.root, tenant, _FILE, pattern=_NAME.pattern)

    async def replace(
        self, tenant: str, bindings: Sequence[CapabilityBinding]
    ) -> list[CapabilityBinding]:
        stored = list(bindings)
        path = self._path(tenant)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = (
            json.dumps(
                [binding.model_dump(mode="json") for binding in stored],
                indent=2,
                sort_keys=True,
            )
            + "\n"
        )
        with self._lock:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=path.parent, delete=False
            ) as tmp:
                tmp.write(payload)
                tmp.flush()
                os.fsync(tmp.fileno())
                tmp_path = Path(tmp.name)
            os.replace(tmp_path, path)
        return stored

    async def list(self, tenant: str) -> _Bindings:
        path = self._path(tenant)
        if not path.is_file():
            return []
        return self._read(path)

    async def get(self, tenant: str, capability_id: str) -> CapabilityBinding | None:
        for binding in await self.list(tenant):
            if binding.capability_id == capability_id:
                return binding
        return None

    @staticmethod
    def _read(path: Path) -> _Bindings:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, list):
                raise ValueError("bindings file must contain a JSON array")
            return [CapabilityBinding.model_validate(item) for item in raw]
        except Exception as exc:  # noqa: BLE001
            raise CapabilityBindingStoreUnavailable(
                f"capability binding read failed ({type(exc).__name__})"
            ) from exc


__all__ = ["FileCapabilityBindingStore"]
