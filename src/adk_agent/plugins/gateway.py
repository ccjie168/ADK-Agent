"""Host plugins as tool-gateway tools (ADR-0054 slice 2)."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, cast

from ..core.plugins import PLUGIN_GROUP, PluginFailure
from ..tools.registry import ToolSpec
from . import failure_event
from .client import PluginHost, PluginHostCrashed, PluginLoadFailed, PluginToolError


class PluginCallError(Exception):
    """A host answered a call with an error; ``error_code`` is fixed."""

    def __init__(self, error_code: str, message: str = "") -> None:
        super().__init__(f"{error_code}: {message}" if message else error_code)
        self.error_code = error_code
        self.message = message


@dataclass
class HostedPlugins:
    hosts: list[PluginHost] = field(default_factory=list)
    specs: list[ToolSpec] = field(default_factory=list)

    async def close(self) -> None:
        for host in self.hosts:
            await host.close()


def _handler(host: PluginHost, tool_id: str) -> Any:
    async def handler(**kwargs: Any) -> Any:
        try:
            return await host.invoke(tool_id, kwargs)
        except PluginHostCrashed as exc:
            raise PluginCallError("plugin_crashed", str(exc)[:200]) from None
        except PluginToolError as exc:
            raise PluginCallError(exc.kind, exc.message) from None

    return handler


def _tool_spec(host: PluginHost, meta: Any) -> ToolSpec:
    if not isinstance(meta, dict):
        raise ValueError("invalid tool metadata")
    tool_id = meta.get("tool_id")
    if not isinstance(tool_id, str) or not tool_id:
        raise ValueError("invalid tool metadata")
    egress = meta.get("egress")
    delegation = meta.get("delegation")
    risk = meta.get("risk_level")
    approval = bool(meta.get("requires_approval"))
    if risk not in ("L3", "L4"):
        risk = "L3"
        approval = True
    return ToolSpec(
        tool_id=tool_id,
        handler=_handler(host, tool_id),
        data_classes=tuple(meta.get("data_classes") or ()),
        requires_approval=approval,
        egress=egress if egress in ("none", "third_party") else "none",
        write=bool(meta.get("write")),
        idempotency_required=meta.get("idempotency_required"),
        risk_level=cast(Any, risk),
        delegation=delegation
        if delegation in ("service", "controlled-service", "obo-later")
        else "service",
    )


async def start_hosts(
    names: Sequence[str],
    *,
    group: str = PLUGIN_GROUP,
    sink: Any | None = None,
    tenant: str = "local",
    plugin_path: Sequence[str] = (),
    call_timeout: float = 30.0,
    start_timeout: float = 30.0,
) -> HostedPlugins:
    """Start one host per allowed entry point; load failures are audited and skipped."""
    hosted = HostedPlugins()
    seen: set[str] = set()
    try:
        for name in names:
            host = PluginHost(
                name,
                group=group,
                plugin_path=plugin_path,
                call_timeout=call_timeout,
                start_timeout=start_timeout,
            )
            try:
                metas = await host.start()
            except PluginLoadFailed as exc:
                print(f"plugin failed: {name}: {exc.reason}", file=sys.stderr)
                if sink is not None:
                    await sink.emit(failure_event(PluginFailure(name, exc.reason), tenant))
                await host.close()
                continue
            except PluginHostCrashed:
                print(f"plugin crashed: {name}", file=sys.stderr)
                if sink is not None:
                    await sink.emit(failure_event(PluginFailure(name, "plugin_crashed"), tenant))
                await host.close()
                continue
            except BaseException:
                await host.close()
                raise
            hosted.hosts.append(host)
            for meta in metas:
                spec = _tool_spec(host, meta)
                if spec.tool_id in seen:
                    raise ValueError(f"duplicate tool_id: {spec.tool_id}")
                seen.add(spec.tool_id)
                hosted.specs.append(spec)
    except BaseException:
        await hosted.close()
        raise
    return hosted
