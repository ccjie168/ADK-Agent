"""Plugin entry points (ADR-0047 decision 3)."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any, Protocol, runtime_checkable

PLUGINS_API = 1
PLUGIN_GROUP = "adk_agent.plugins"


class PluginError(Exception):
    """A plugin entry point could not be loaded or is incompatible."""


class PluginFailure(Exception):
    """One plugin failed; ``reason`` is safe to print and audit."""

    def __init__(self, entry_point: str, reason: str) -> None:
        super().__init__(f"{entry_point}: {reason}")
        self.entry_point = entry_point
        self.reason = reason


@runtime_checkable
class Plugin(Protocol):
    """The shape a plugin object must expose."""

    name: str
    api: int

    def tools(self) -> Iterable[Any]:  # pragma: no cover - protocol
        ...


def validate_plugin(entry_point: str, candidate: Any) -> Plugin:
    """Return ``candidate`` when it is a compatible plugin, else raise."""
    name = getattr(candidate, "name", None)
    if not isinstance(name, str) or not name.strip():
        raise PluginFailure(entry_point, "missing_name")
    api = getattr(candidate, "api", None)
    if api != PLUGINS_API:
        raise PluginFailure(entry_point, "api_mismatch")
    tools = getattr(candidate, "tools", None)
    if tools is not None and not callable(tools):
        raise PluginFailure(entry_point, "tools_not_callable")
    return candidate


PluginFactory = Callable[[], Any]
