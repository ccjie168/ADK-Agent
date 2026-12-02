"""Built-in connector examples shown by the console (SLICE-362)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from .core import ConnectorSpec
from .tools import OpenApiImportError, import_openapi

ExampleKind = Literal["openapi", "mcp"]

_MCP_NOTE = (
    "MCP connectors can be registered from the console form or the CLI; "
    "stdio also needs --allow-mcp-stdio and --mcp-allow-command"
)


class ConnectorExampleError(Exception):
    """A built-in example cannot be read or parsed."""


class ConnectorExampleNotFound(ConnectorExampleError):
    """The requested example name is not in the built-in catalog."""


@dataclass(frozen=True)
class ConnectorExample:
    name: str
    kind: ExampleKind
    connector_id: str
    title: str
    description: str
    illustrative: bool
    document: dict[str, Any]
    tools: tuple[dict[str, Any], ...]
    server: str | None
    transport: str | None
    risk_level: str | None
    fields: dict[str, Any] | None

    def public(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "connector_id": self.connector_id,
            "title": self.title,
            "description": self.description,
            "illustrative": self.illustrative,
            "importable": self.kind == "openapi",
            "server": self.server,
            "transport": self.transport,
            "risk_level": self.risk_level,
            "tools": list(self.tools),
            "note": _MCP_NOTE if self.kind == "mcp" else "",
            "fields": self.fields,
        }


def examples_dir() -> Path:
    """Prefer the packaged copy, else the repository's examples directory."""
    packaged = Path(__file__).resolve().parent / "connector_examples"
    if packaged.is_dir():
        return packaged
    return Path(__file__).resolve().parents[2] / "examples" / "connectors"


def _read(name: str, directory: Path) -> dict[str, Any]:
    try:
        payload = json.loads((directory / name).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConnectorExampleError(f"example {name!r} is unreadable") from exc
    if not isinstance(payload, dict):
        raise ConnectorExampleError(f"example {name!r} is not an object")
    return payload


def _openapi_example(name: str, payload: dict[str, Any]) -> ConnectorExample:
    connector_id = payload.get("x-connector-id")
    if not isinstance(connector_id, str) or not connector_id:
        raise ConnectorExampleError(f"example {name!r} has no x-connector-id")
    try:
        imported = import_openapi(payload, connector_id)
    except OpenApiImportError as exc:
        raise ConnectorExampleError(f"example {name!r} does not import: {exc}") from exc
    raw_info = payload.get("info")
    info: dict[str, Any] = raw_info if isinstance(raw_info, dict) else {}
    raw_description = info.get("description")
    description = raw_description if isinstance(raw_description, str) else ""
    raw_title = info.get("title")
    title = raw_title if isinstance(raw_title, str) and raw_title else name
    return ConnectorExample(
        name=name,
        kind="openapi",
        connector_id=connector_id,
        title=title,
        description=description,
        illustrative="not a vendor-certified" in description,
        document=payload,
        tools=tuple(
            {
                "tool_id": tool.tool_id,
                "risk_level": tool.risk_level,
                "data_classes": list(tool.data_classes),
                "write": tool.write,
                "requires_approval": tool.requires_approval,
            }
            for tool in imported.tools
        ),
        server=imported.connector.base_url,
        transport=None,
        risk_level=imported.connector.risk_level,
        fields=None,
    )


def _mcp_example(name: str, payload: dict[str, Any]) -> ConnectorExample:
    try:
        spec = ConnectorSpec.model_validate(payload)
    except ValueError as exc:
        raise ConnectorExampleError(f"example {name!r} is not a connector") from exc
    return ConnectorExample(
        name=name,
        kind="mcp",
        connector_id=spec.connector_id,
        title=f"MCP connector {spec.connector_id}",
        description="MCP connector record reference",
        illustrative=True,
        document=payload,
        tools=(),
        server=spec.base_url,
        transport=spec.mcp_transport,
        risk_level=spec.risk_level,
        fields={
            "connector_id": spec.connector_id,
            "tenant": spec.tenant,
            "mcp_transport": spec.mcp_transport,
            "base_url": spec.base_url,
            "mcp_command": spec.mcp_command,
            "mcp_args": list(spec.mcp_args),
            "data_classes": list(spec.data_classes),
            "risk_level": spec.risk_level,
            "auth_ref": spec.auth_ref,
        },
    )


def load_example_catalog(directory: Path | None = None) -> list[ConnectorExample]:
    root = directory or examples_dir()
    if not root.is_dir():
        raise ConnectorExampleError("examples directory is missing")
    try:
        names = sorted(path.name for path in root.glob("*.json") if path.is_file())
    except OSError as exc:
        raise ConnectorExampleError("examples directory is unreadable") from exc
    examples: list[ConnectorExample] = []
    for name in names:
        payload = _read(name, root)
        if payload.get("openapi"):
            examples.append(_openapi_example(name, payload))
        elif payload.get("kind") == "mcp":
            examples.append(_mcp_example(name, payload))
    return examples


def find_example(name: str, directory: Path | None = None) -> ConnectorExample:
    for example in load_example_catalog(directory):
        if example.name == name:
            return example
    raise ConnectorExampleNotFound(name)


__all__ = [
    "ConnectorExample",
    "ConnectorExampleError",
    "ConnectorExampleNotFound",
    "examples_dir",
    "find_example",
    "load_example_catalog",
]
