"""Load plugin entry points and turn their tools into gateway tools (ADR-0047)."""

from __future__ import annotations

import importlib.metadata
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from ..core import AuditEvent, Principal
from ..core.plugins import PLUGIN_GROUP, PluginFailure, validate_plugin
from ..runtime.execution import dev_agent_ref
from ..tools.registry import ToolSpec

__all__ = ["LoadedPlugins", "failure_event", "load_plugins", "plugin_tools"]

_MIN_RISK = "L3"


@dataclass
class LoadedPlugins:
    plugins: list[Any] = field(default_factory=list)
    failures: list[PluginFailure] = field(default_factory=list)


def _entry_points(group: str) -> Iterable[Any]:
    return importlib.metadata.entry_points(group=group)


def load_plugins(group: str = PLUGIN_GROUP) -> LoadedPlugins:
    """Load every entry point in ``group``; failures never raise."""
    loaded = LoadedPlugins()
    for entry_point in _entry_points(group):
        name = getattr(entry_point, "name", "?")
        try:
            candidate = entry_point.load()()
            loaded.plugins.append(validate_plugin(name, candidate))
        except PluginFailure as exc:
            loaded.failures.append(exc)
        except Exception as exc:  # noqa: BLE001  # one plugin must not stop the rest
            loaded.failures.append(PluginFailure(name, type(exc).__name__))
    return loaded


def _as_tool_spec(plugin_name: str, item: Any) -> ToolSpec:
    if isinstance(item, ToolSpec):
        spec = item
    else:
        try:
            tool_id, handler, _description = item
        except Exception:  # noqa: BLE001  # any unpacking failure is the same
            raise PluginFailure(plugin_name, "invalid_tool") from None
        if not isinstance(tool_id, str) or not tool_id or not callable(handler):
            raise PluginFailure(plugin_name, "invalid_tool")
        spec = ToolSpec(tool_id=tool_id, handler=handler)
    if spec.risk_level in ("L3", "L4"):
        return spec
    return ToolSpec(**{**_as_kwargs(spec), "risk_level": _MIN_RISK, "requires_approval": True})


def _as_kwargs(spec: ToolSpec) -> dict[str, Any]:
    return {
        "tool_id": spec.tool_id,
        "handler": spec.handler,
        "data_classes": spec.data_classes,
        "requires_approval": spec.requires_approval,
        "egress": spec.egress,
        "write": spec.write,
        "idempotency_required": spec.idempotency_required,
        "risk_level": spec.risk_level,
        "delegation": spec.delegation,
    }


def plugin_tools(loaded: LoadedPlugins) -> list[ToolSpec]:
    """Every tool the loaded plugins expose, raised to at least L3.

    A plugin whose ``tools()`` fails is added to ``failures`` and skipped.
    """
    tools: list[ToolSpec] = []
    seen: set[str] = set()
    for plugin in list(loaded.plugins):
        tools_fn = getattr(plugin, "tools", None)
        if tools_fn is None:
            continue
        try:
            items = list(tools_fn() or [])
        except Exception as exc:  # noqa: BLE001
            loaded.failures.append(PluginFailure(plugin.name, type(exc).__name__))
            loaded.plugins.remove(plugin)
            continue
        for item in items:
            try:
                spec = _as_tool_spec(plugin.name, item)
                tool_id = spec.tool_id
                if not isinstance(tool_id, str) or not tool_id:
                    raise PluginFailure(plugin.name, "invalid_tool")
                if tool_id in seen:
                    raise PluginFailure(plugin.name, "duplicate_tool_id")
            except PluginFailure as exc:
                loaded.failures.append(exc)
                continue
            except Exception as exc:  # noqa: BLE001  # never leak the message
                loaded.failures.append(PluginFailure(plugin.name, type(exc).__name__))
                continue
            seen.add(tool_id)
            tools.append(spec)
    return tools


def failure_event(failure: PluginFailure, tenant: str) -> AuditEvent:
    """A ``plugin.load_failed`` audit event for one failed entry point."""
    import uuid
    from datetime import datetime, timezone

    return AuditEvent(
        event_id=uuid.uuid4().hex,
        run_id=uuid.uuid4().hex,
        trace_id=uuid.uuid4().hex,
        tenant=tenant,
        principal=Principal(tenant=tenant, subject="plugin_loader", kind="service"),
        agent_ref=dev_agent_ref("tool_gateway"),
        action="plugin.load_failed",
        target=failure.entry_point,
        args_hash=None,
        result_hash=None,
        data_classes=[],
        latency_ms=0,
        egress="none",
        status="error",
        error_code=failure.reason,
        timestamp=datetime.now(timezone.utc),
    )
