"""Signed config releases (ADR-0057)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .manifest import AgentRef
from .policy import DataClass, RiskLevel
from .rbac import AccessPolicy

_SAFE_NAME = r"^[A-Za-z0-9][A-Za-z0-9._+-]*$"
_HEX64 = r"^[0-9a-f]{64}$"
_HEX128 = r"^[0-9a-f]{128}$"
_VOLATILE = ("digest", "signature", "created_at", "created_by")


class ReleaseError(Exception):
    """Base class for release record and store failures."""


class ReleaseConflict(ReleaseError):
    """The same tenant/release/version already exists with different content."""


class ReleaseIntegrityError(ReleaseError):
    """A stored release does not match its recorded digest."""


class ReleaseStoreError(ReleaseError):
    """The release store cannot serve the request."""


class ReleaseTenantError(ReleaseStoreError):
    """A stored release's tenant does not match its store location."""


class ReleaseStoreUnavailable(ReleaseStoreError):
    """The release store backend is missing, unreachable or not initialized."""


class ModelPin(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    default_model: str = Field(min_length=1, max_length=200)


class ToolPin(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_id: str = Field(min_length=1, max_length=200)
    version: str = Field(default="1", min_length=1, max_length=64)
    source: Literal["function", "openapi", "connector", "mcp"]
    risk_level: RiskLevel | None = None
    data_classes: list[DataClass] = Field(default_factory=list)
    entry_digest: str | None = Field(default=None, pattern=_HEX64)
    config_digest: str | None = Field(default=None, pattern=_HEX64)

    @model_validator(mode="after")
    def _digest_shape(self) -> ToolPin:
        if self.source == "function":
            if self.entry_digest is None or self.config_digest is not None:
                raise ValueError("function tool pins need entry_digest and no config_digest")
        elif self.config_digest is None or self.entry_digest is not None:
            raise ValueError("connector tool pins need config_digest and no entry_digest")
        return self


class ConnectorPin(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    connector_id: str = Field(pattern=_SAFE_NAME)
    mcp_transport: Literal["http", "stdio"] | None = None
    config_digest: str = Field(pattern=_HEX64)


class ConfigRelease(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    tenant: str = Field(pattern=_SAFE_NAME)
    release_id: str = Field(pattern=_SAFE_NAME)
    version: str = Field(pattern=_SAFE_NAME)
    agent_ref: AgentRef
    model: ModelPin | None = None
    model_policy_digest: str | None = Field(default=None, pattern=_HEX64)
    tools: list[ToolPin] = Field(default_factory=list, max_length=200)
    connectors: list[ConnectorPin] = Field(default_factory=list, max_length=200)
    policy: AccessPolicy | None = None
    policy_digest: str | None = Field(default=None, pattern=_HEX64)
    digest: str = Field(pattern=_HEX64)
    signature: str = Field(pattern=_HEX128)
    key_id: str = Field(pattern=_SAFE_NAME)
    created_at: datetime
    created_by: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def _shape(self) -> ConfigRelease:
        if self.agent_ref.artifact_digest is None:
            raise ValueError("releases require an agent artifact digest")
        if (self.policy is None) != (self.policy_digest is None):
            raise ValueError("policy and policy_digest must be present together or both absent")
        if self.policy is not None:
            expected = canonical_digest(self.policy.model_dump(mode="json"))
            if self.policy_digest != expected:
                raise ValueError("policy_digest does not match the policy snapshot")
        if len({pin.tool_id for pin in self.tools}) != len(self.tools):
            raise ValueError("tool pins must be unique by tool_id")
        if len({pin.connector_id for pin in self.connectors}) != len(self.connectors):
            raise ValueError("connector pins must be unique by connector_id")
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return self


def canonical_digest(payload: Mapping[str, Any]) -> str:
    """Stable sha256 over canonical JSON, as bare lowercase hex."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def release_payload(record: ConfigRelease) -> dict[str, Any]:
    """The signed content: the record without digest, signature and audit metadata."""
    payload = record.model_dump(mode="json")
    for key in _VOLATILE:
        payload.pop(key, None)
    return payload


def release_digest(record: ConfigRelease) -> str:
    return canonical_digest(release_payload(record))


__all__ = [
    "ConfigRelease",
    "ConnectorPin",
    "ModelPin",
    "ReleaseConflict",
    "ReleaseError",
    "ReleaseIntegrityError",
    "ReleaseStoreError",
    "ReleaseStoreUnavailable",
    "ReleaseTenantError",
    "ToolPin",
    "canonical_digest",
    "release_digest",
    "release_payload",
]
