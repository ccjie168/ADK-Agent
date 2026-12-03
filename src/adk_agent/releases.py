"""Release publication helpers (ADR-0057)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from typing import Any

from pydantic import ValidationError

from .core import (
    AccessPolicy,
    ConfigRelease,
    ConnectorPin,
    ConnectorSpec,
    ModelPin,
    Principal,
    ToolPin,
    canonical_digest,
)
from .core.audit import AuditEvent


class ReleaseCommandError(Exception):
    """A fixed-code failure surfaced by the ``releases`` CLI."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def sanitized_connector_projection(spec: ConnectorSpec) -> dict[str, Any]:
    """The release-safe view of a connector: no address, auth reference or OAuth."""
    return {
        "connector_id": spec.connector_id,
        "kind": spec.kind,
        "enabled": spec.enabled,
        "mcp_transport": spec.mcp_transport,
        "mcp_command": spec.mcp_command,
        "mcp_args": list(spec.mcp_args),
        "methods": list(spec.methods),
        "path_prefixes": list(spec.path_prefixes),
        "data_classes": list(spec.data_classes),
        "risk_level": spec.risk_level,
        "delegation": spec.delegation,
        "timeout_seconds": spec.timeout_seconds,
        "max_response_bytes": spec.max_response_bytes,
        "operations": [
            {
                "tool_id": operation.tool_id,
                "path": operation.path,
                "method": operation.method,
                "risk_level": operation.risk_level,
                "data_classes": list(operation.data_classes),
                "write": operation.write,
            }
            for operation in spec.operations
        ],
    }


def connector_config_digest(spec: ConnectorSpec) -> str:
    return canonical_digest(sanitized_connector_projection(spec))


def connector_pin(spec: ConnectorSpec) -> ConnectorPin:
    return ConnectorPin(
        connector_id=spec.connector_id,
        mcp_transport=spec.mcp_transport if spec.kind == "mcp" else None,
        config_digest=connector_config_digest(spec),
    )


def _exposes(spec: ConnectorSpec, tool_id: str) -> bool:
    if spec.kind == "mcp":
        prefix = spec.connector_id + "."
        return (
            spec.mcp_transport is not None
            and tool_id.startswith(prefix)
            and len(tool_id) > len(prefix)
        )
    if spec.operations:
        return any(operation.tool_id == tool_id for operation in spec.operations)
    return tool_id == spec.connector_id


def _mcp_match(specs: Iterable[ConnectorSpec], tool_id: str) -> ConnectorSpec | None:
    matches = [spec for spec in specs if spec.kind == "mcp" and _exposes(spec, tool_id)]
    if not matches:
        return None
    return max(matches, key=lambda spec: len(spec.connector_id))


def _compatible(source: str, spec: ConnectorSpec) -> bool:
    if source == "openapi":
        return spec.kind in ("openapi", "http")
    if source == "connector":
        return spec.kind != "mcp"
    if source == "mcp":
        return spec.kind == "mcp"
    return False


def _effective_risk(spec: ConnectorSpec) -> Any:
    return spec.risk_level or "L2"


def _connector_tool_pin(spec: ConnectorSpec, tool_id: str, source: str) -> ToolPin:
    if spec.kind == "mcp":
        risk = _effective_risk(spec)
        classes = list(spec.data_classes)
    else:
        operation = next((item for item in spec.operations if item.tool_id == tool_id), None)
        if operation is None:
            risk = _effective_risk(spec)
            classes = list(spec.data_classes)
        else:
            risk, classes = spec.operation_governance(operation)
    try:
        return ToolPin(
            tool_id=tool_id,
            version="1",
            source=source,  # type: ignore[arg-type]
            risk_level=risk,
            data_classes=classes,
            entry_digest=None,
            config_digest=connector_config_digest(spec),
        )
    except ValidationError as exc:
        raise ReleaseCommandError(
            "release_tools_unavailable", "connector tool pin is invalid"
        ) from exc


def _function_tool_pin(entry: Any) -> ToolPin:
    try:
        return ToolPin(
            tool_id=entry.tool_id,
            version=entry.version,
            source="function",
            risk_level=entry.risk_level,
            data_classes=list(entry.data_classes),
            entry_digest=canonical_digest(entry.model_dump(mode="json")),
            config_digest=None,
        )
    except ValidationError as exc:
        raise ReleaseCommandError(
            "release_tools_unavailable", "tool catalog entry is not pinnable"
        ) from exc


def derive_pins(
    *,
    tenant: str,
    grants: Sequence[Any],
    entries: Sequence[Any],
    connectors: Sequence[ConnectorSpec],
) -> tuple[list[ToolPin], list[ConnectorPin]]:
    """Resolve every manifest tool grant to a tool pin (ADR-0057 §2)."""
    visible_entries = [entry for entry in entries if entry.tenant is None or entry.tenant == tenant]
    enabled = [spec for spec in connectors if spec.enabled]
    by_id = {entry.tool_id: entry for entry in visible_entries}
    tools: dict[str, ToolPin] = {}
    resolved: dict[str, ConnectorSpec] = {}

    for grant in grants:
        tool_id = grant.tool_id
        if tool_id in tools:
            continue
        entry = by_id.get(tool_id)
        if entry is not None and entry.source == "function":
            tools[tool_id] = _function_tool_pin(entry)
            continue
        spec: ConnectorSpec | None = None
        source = entry.source if entry is not None else None
        if entry is not None:
            candidates = [
                item
                for item in enabled
                if _compatible(entry.source, item) and _exposes(item, tool_id)
            ]
            if entry.source == "mcp":
                spec = _mcp_match(candidates, tool_id)
            elif candidates:
                spec = min(candidates, key=lambda item: item.connector_id)
        else:
            exact = [item for item in enabled if item.kind != "mcp" and _exposes(item, tool_id)]
            if exact:
                spec = min(exact, key=lambda item: item.connector_id)
                source = "connector"
            else:
                spec = _mcp_match(enabled, tool_id)
                source = "mcp" if spec is not None else None
        if spec is None or source is None:
            raise ReleaseCommandError(
                "release_tools_unavailable", f"cannot resolve tool grant {tool_id!r}"
            )
        tools[tool_id] = _connector_tool_pin(spec, tool_id, source)
        resolved[spec.connector_id] = spec

    pins = [tools[key] for key in sorted(tools)]
    connector_pins = [connector_pin(resolved[key]) for key in sorted(resolved)]
    return pins, connector_pins


def model_pin_for(value: str | None) -> ModelPin | None:
    return ModelPin(default_model=value) if value else None


def policy_snapshot(policy: AccessPolicy | None) -> tuple[AccessPolicy | None, str | None]:
    if policy is None:
        return None, None
    return policy, canonical_digest(policy.model_dump(mode="json"))


def build_release(
    *,
    tenant: str,
    release_id: str,
    version: str,
    agent: Any,
    model: ModelPin | None,
    tools: list[ToolPin],
    connectors: list[ConnectorPin],
    policy: AccessPolicy | None,
    policy_digest: str | None,
    key: Any,
    key_id: str,
    created_at: Any,
    created_by: str,
) -> ConfigRelease:
    """Assemble, sign and validate one release record."""
    from datetime import datetime, timezone

    from .core import AgentRef, release_digest
    from .registry import sign_digest

    manifest = agent.manifest
    if agent.artifact is None:
        raise ReleaseCommandError("release_invalid", "agent version has no artifact")
    model_policy_digest = (
        canonical_digest(manifest.model_policy.model_dump(mode="json"))
        if manifest.model_policy is not None
        else None
    )
    try:
        draft = ConfigRelease(
            tenant=tenant,
            release_id=release_id,
            version=version,
            agent_ref=AgentRef(
                id=manifest.id,
                version=manifest.version,
                digest=agent.digest,
                artifact_digest=agent.artifact.digest,
            ),
            model=model,
            model_policy_digest=model_policy_digest,
            tools=tools,
            connectors=connectors,
            policy=policy,
            policy_digest=policy_digest,
            digest="0" * 64,
            signature="0" * 128,
            key_id=key_id,
            created_at=created_at or datetime.now(timezone.utc),
            created_by=created_by,
        )
    except ValidationError as exc:
        raise ReleaseCommandError("release_invalid", "release record is invalid") from exc
    digest = release_digest(draft)
    return draft.model_copy(update={"digest": digest, "signature": sign_digest(digest, key)})


def compare_release(
    record: ConfigRelease,
    *,
    agent_digest: str,
    artifact_digest: str,
    model: str | None,
    policy: AccessPolicy | None,
    tools: list[ToolPin],
    connectors: list[ConnectorPin],
) -> list[str]:
    """Return the fixed codes for every mismatch against freshly collected sources."""
    codes: list[str] = []
    if record.agent_ref.digest != agent_digest:
        codes.append("release_mismatch")
    if record.agent_ref.artifact_digest != artifact_digest:
        codes.append("release_mismatch")
    if record.model is not None and record.model.default_model != model:
        codes.append("release_model_mismatch")
    _, expected_digest = policy_snapshot(policy)
    if record.policy_digest != expected_digest:
        codes.append("release_policy_mismatch")
    ours = sorted(
        (pin.model_dump(mode="json") for pin in record.tools), key=lambda item: item["tool_id"]
    )
    theirs = sorted(
        (pin.model_dump(mode="json") for pin in tools), key=lambda item: item["tool_id"]
    )
    if ours != theirs:
        codes.append("release_tools_mismatch")
    our_connectors = sorted(
        (pin.model_dump(mode="json") for pin in record.connectors),
        key=lambda item: item["connector_id"],
    )
    their_connectors = sorted(
        (pin.model_dump(mode="json") for pin in connectors),
        key=lambda item: item["connector_id"],
    )
    if our_connectors != their_connectors:
        codes.append("release_tools_mismatch")
    return list(dict.fromkeys(codes))


def release_audit_event(
    action: str,
    *,
    tenant: str,
    target: str,
    agent_ref: Any,
    actor: str,
    args_hash: str,
    status: str,
    error_code: str | None = None,
) -> AuditEvent:
    from datetime import datetime, timezone

    return AuditEvent(
        event_id=uuid.uuid4().hex,
        run_id=uuid.uuid4().hex,
        trace_id=uuid.uuid4().hex,
        tenant=tenant,
        principal=Principal(tenant=tenant, subject=actor, kind="service"),
        agent_ref=agent_ref,
        action=action,
        target=target,
        args_hash=args_hash,
        status=status,  # type: ignore[arg-type]
        error_code=error_code,
        timestamp=datetime.now(timezone.utc),
    )


__all__ = [
    "ReleaseCommandError",
    "build_release",
    "compare_release",
    "connector_config_digest",
    "connector_pin",
    "derive_pins",
    "model_pin_for",
    "policy_snapshot",
    "release_audit_event",
    "sanitized_connector_projection",
]
