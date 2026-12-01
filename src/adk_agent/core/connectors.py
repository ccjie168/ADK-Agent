"""External connector specs and their egress-facing validation (ADR-0013)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Literal, cast
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .policy import DataClass, RiskLevel

ConnectorKind = Literal["http", "openapi", "mcp"]
HttpMethod = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"]
DelegationMode = Literal["service", "controlled-service", "obo-later"]

_SAFE_NAME = r"^[A-Za-z0-9][A-Za-z0-9._+-]*$"
_TENANT_SEGMENT = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_AUTH_REFERENCE = r"^secret://[A-Za-z0-9._/-]+$"
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
_MAX_RESPONSE = 8 * 1024 * 1024
_RISK_ORDER = {"L1": 1, "L2": 2, "L3": 3, "L4": 4}
_DATA_CLASS_ORDER = ("public", "internal", "confidential", "restricted")


class ConnectorStoreError(Exception):
    """Base class for connector store failures."""


class ConnectorNotFound(ConnectorStoreError):
    """No connector has the given id."""


class ConnectorConflict(ConnectorStoreError):
    """The connector id already exists with a different definition."""


class ConnectorToolIdConflict(ConnectorStoreError):
    """A tool id the new connector would expose is owned by another connector."""

    def __init__(self, tool_id: str, owner: str) -> None:
        super().__init__(f"tool id {tool_id!r} is already owned by connector {owner!r}")
        self.tool_id = tool_id
        self.owner = owner


class ConnectorForbidden(ConnectorStoreError):
    """The caller may not read or change the connector."""


class ConnectorStoreUnavailable(ConnectorStoreError):
    """The connector store backend cannot be reached."""


class ConnectorOperation(BaseModel):
    """One OpenAPI operation the connector exposes as its own tool."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tool_id: str = Field(pattern=_SAFE_NAME)
    path: str = Field(min_length=1)
    method: HttpMethod
    risk_level: RiskLevel = "L2"
    data_classes: list[DataClass] = Field(default_factory=lambda: [cast("DataClass", "internal")])
    write: bool = False

    @property
    def requires_approval(self) -> bool:
        return self.risk_level in ("L3", "L4")

    @field_validator("path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        if not value.startswith("/") or "\\" in value or ".." in value.split("/"):
            raise ValueError("operation paths must start with / and contain no ..")
        return value


class ConnectorOAuth(BaseModel):
    """An OAuth declaration for an HTTP connector (ADR-0055)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    token_url: str = Field(min_length=1)
    client_id_ref: str = Field(pattern=_AUTH_REFERENCE)
    client_secret_ref: str = Field(pattern=_AUTH_REFERENCE)
    grant: Literal["client_credentials", "refresh_token"]
    scopes: list[str] = Field(default_factory=list)
    audience: str | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("token_url")
    @classmethod
    def _safe_token_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.username or parts.password:
            raise ValueError("token_url must not embed credentials; use secret refs")
        if parts.scheme == "https" and parts.hostname:
            return value
        if parts.scheme == "http" and parts.hostname in _LOOPBACK:
            return value
        raise ValueError("token_url must be https, or http only on a loopback host")

    @field_validator("scopes")
    @classmethod
    def _bounded_scopes(cls, values: list[str]) -> list[str]:
        if len(values) > 20:
            raise ValueError("at most 20 scopes")
        if len(set(values)) != len(values):
            raise ValueError("duplicate scope")
        for value in values:
            if not value or len(value) > 200:
                raise ValueError("scopes must be 1..200 characters")
        return values


class ConnectorSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    connector_id: str = Field(pattern=_SAFE_NAME)
    tenant: str | None = Field(default=None, pattern=_SAFE_NAME)
    kind: ConnectorKind
    base_url: str = Field(min_length=1)
    auth_ref: str | None = Field(default=None, pattern=_AUTH_REFERENCE)
    methods: list[HttpMethod] = Field(default_factory=list)
    path_prefixes: list[str] = Field(default_factory=list)
    mcp_transport: Literal["stdio", "http"] | None = None
    mcp_command: str | None = None
    mcp_args: list[str] = Field(default_factory=list)
    data_classes: list[DataClass] = Field(default_factory=list)
    timeout_seconds: int = Field(default=10, ge=1, le=60)
    max_response_bytes: int = Field(default=1024 * 1024, ge=1, le=_MAX_RESPONSE)
    risk_level: RiskLevel | None = None
    delegation: DelegationMode = "service"
    enabled: bool = True
    operations: list[ConnectorOperation] = Field(default_factory=list)
    oauth: ConnectorOAuth | None = None

    @model_validator(mode="after")
    def _oauth_shape(self) -> ConnectorSpec:
        if self.oauth is None:
            return self
        if self.kind == "mcp":
            raise ValueError("mcp connectors cannot declare oauth")
        if self.auth_ref is not None:
            raise ValueError("oauth and auth_ref are mutually exclusive")
        if self.tenant is None:
            raise ValueError("oauth connectors need an explicit tenant")
        if not _TENANT_SEGMENT.fullmatch(self.tenant):
            raise ValueError("oauth connector tenant must match [A-Za-z0-9._-]{1,128}")
        return self

    @model_validator(mode="after")
    def _kind_shape(self) -> ConnectorSpec:
        if self.kind == "mcp":
            # Records written before SLICE-321 carry no transport: they stay
            # valid but expose no tools until one is declared.
            if self.mcp_transport == "stdio":
                if not self.mcp_command:
                    raise ValueError("stdio mcp connectors need mcp_command")
                if not self.base_url.startswith("stdio://"):
                    raise ValueError("stdio mcp connectors need a stdio:// base_url")
            if self.mcp_transport == "http" and self.base_url.startswith("stdio://"):
                raise ValueError("http mcp connectors need an http(s) base_url")
            if self.operations:
                raise ValueError("mcp connectors do not declare operations")
            return self
        if self.mcp_transport is not None or self.mcp_command or self.mcp_args:
            raise ValueError("mcp_transport/mcp_command/mcp_args are only for mcp connectors")
        if not self.methods:
            raise ValueError("http and openapi connectors need methods")
        if not self.path_prefixes:
            object.__setattr__(self, "path_prefixes", ["/"])
        return self

    @model_validator(mode="after")
    def _operations_belong_to_connector(self) -> ConnectorSpec:
        prefix = self.connector_id + "."
        seen: set[str] = set()
        for operation in self.operations:
            if not operation.tool_id.startswith(prefix):
                raise ValueError(f"operation tool ids must start with {prefix!r}")
            if operation.tool_id in seen:
                raise ValueError(f"duplicate operation tool id {operation.tool_id!r}")
            seen.add(operation.tool_id)
        return self

    def operation_governance(
        self, operation: ConnectorOperation
    ) -> tuple[RiskLevel, list[DataClass]]:
        """The fail-closed risk and data classes for one operation's tool.

        The connector's own declaration is a floor: a hand-registered connector
        cannot lower an operation below its own risk or narrow its classes.
        """
        rank = max(_RISK_ORDER[operation.risk_level], _RISK_ORDER[self.risk_level or "L2"])
        risk = cast("RiskLevel", next(name for name, value in _RISK_ORDER.items() if value == rank))
        classes = sorted({*self.data_classes, *operation.data_classes}, key=_DATA_CLASS_ORDER.index)
        return risk, classes

    @field_validator("base_url")
    @classmethod
    def _safe_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.username or parts.password:
            raise ValueError("base_url must not embed credentials; use auth_ref")
        if parts.scheme == "https":
            if not parts.hostname:
                raise ValueError("base_url needs a host")
            return value
        if parts.scheme == "http" and parts.hostname in _LOOPBACK:
            return value
        if parts.scheme == "stdio" and parts.hostname:
            return value
        raise ValueError("base_url must be https, http only on a loopback host, or stdio://<name>")

    @field_validator("path_prefixes")
    @classmethod
    def _safe_prefixes(cls, values: list[str]) -> list[str]:
        for value in values:
            if not value.startswith("/") or "\\" in value or ".." in value.split("/"):
                raise ValueError("path prefixes must start with / and contain no ..")
        return values


__all__ = [
    "ConnectorConflict",
    "ConnectorOAuth",
    "ConnectorOperation",
    "ConnectorKind",
    "ConnectorNotFound",
    "ConnectorSpec",
    "ConnectorStoreError",
    "ConnectorStoreUnavailable",
    "DelegationMode",
    "HttpMethod",
]


def tool_ids(spec: ConnectorSpec) -> set[str]:
    """Every tool name the connector exposes: its own id plus each operation."""
    return {spec.connector_id} | {operation.tool_id for operation in spec.operations}


def assert_tool_ids_free(spec: ConnectorSpec, others: Iterable[ConnectorSpec]) -> None:
    """Reject a connector whose tool names another connector already owns.

    Tool names are global in the tool gateway; a clash would stop it at startup.
    """
    owned: dict[str, str] = {}
    for other in others:
        if other.connector_id == spec.connector_id:
            continue
        for tool_id in tool_ids(other):
            owned[tool_id] = other.connector_id
    for tool_id in sorted(tool_ids(spec)):
        if tool_id in owned:
            raise ConnectorToolIdConflict(tool_id, owned[tool_id])
