"""File-backed tenant routing configuration (ADR-0066)."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from pathlib import Path

from ..semantics import RoutingConfig
from ..semantics.store import RoutingConfigStoreUnavailable
from .paths import safe_join

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")
_FILE = "routing_config.json"


class FileRoutingConfigStore:
    """One routing config per tenant under ``<root>/<tenant>/routing_config.json``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self._lock = threading.Lock()

    def _path(self, tenant: str) -> Path:
        return safe_join(self.root, tenant, _FILE, pattern=_NAME.pattern)

    async def get(self, tenant: str) -> RoutingConfig:
        path = self._path(tenant)
        if not path.is_file():
            return RoutingConfig()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            return RoutingConfig.model_validate(raw)
        except Exception as exc:  # noqa: BLE001
            raise RoutingConfigStoreUnavailable(
                f"routing config read failed ({type(exc).__name__})"
            ) from exc

    async def put(self, tenant: str, config: RoutingConfig) -> RoutingConfig:
        path = self._path(tenant)
        with self._lock:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                payload = (
                    json.dumps(config.model_dump(mode="json"), indent=2, sort_keys=True) + "\n"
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
                raise RoutingConfigStoreUnavailable(
                    f"routing config write failed ({type(exc).__name__})"
                ) from exc
        return config


__all__ = ["FileRoutingConfigStore"]
