"""Scenario template parts and instantiation records (ADR-0048, slice 1).

The template itself lives in :mod:`adk_agent.scenarios` because it reuses the
semantics package, which the core layer may not import.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .connectors import ConnectorKind, ConnectorSpec, HttpMethod
from .policy import DataClass, RiskLevel

_SAFE_ID = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"
# ADK agent names (compose validates the same shape); plan step ids stay looser.
_ADK_NAME = r"^[A-Za-z_][A-Za-z0-9_]{0,63}$"
_SECRET_REF = r"^secret://"  # nosec B105  # URI scheme, not a credential
_SPEC_PATH = r"^[A-Za-z0-9][A-Za-z0-9._/-]*\.json$"
_VERSION = r"^\d+(\.\d+)*$"
_MAX_RESPONSE = 8 * 1024 * 1024
KNOWN_CAPABILITIES = frozenset(
    {"compose.signing", "connectors.openapi", "connectors.mcp", "terminology", "plugins"}
)


class ScenarioAgent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(pattern=_ADK_NAME)
    instruction: str = Field(min_length=1, max_length=4000)
    description: str | None = None
    tools: list[str] = Field(default_factory=list)
    data_classes: list[DataClass] = Field(default_factory=list)


class ScenarioStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=_SAFE_ID)
    agent: str = Field(pattern=_ADK_NAME)
    input: str = ""
    depends_on: list[str] = Field(default_factory=list)
    approval: bool = False


class ScenarioPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    plan_id: str = Field(pattern=_SAFE_ID)
    steps: list[ScenarioStep] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def _valid_graph(self) -> ScenarioPlan:
        ids = [step.id for step in self.steps]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate step id")
        known = set(ids)
        for step in self.steps:
            if step.id in step.depends_on:
                raise ValueError(f"step {step.id!r} depends on itself")
            for dependency in step.depends_on:
                if dependency not in known:
                    raise ValueError(f"unknown dependency {dependency!r}")
        edges = {step.id: list(step.depends_on) for step in self.steps}
        visiting: set[str] = set()
        done: set[str] = set()

        def visit(node: str) -> None:
            if node in done:
                return
            if node in visiting:
                raise ValueError(f"dependency cycle at {node!r}")
            visiting.add(node)
            for parent in edges[node]:
                visit(parent)
            visiting.discard(node)
            done.add(node)

        for node in edges:
            visit(node)
        return self

    @property
    def approvals(self) -> list[str]:
        return [step.id for step in self.steps if step.approval]


def _default_methods() -> list[HttpMethod]:
    return ["GET"]


class ScenarioConnector(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    connector_id: str = Field(pattern=_SAFE_ID)
    kind: ConnectorKind
    base_url: str | None = Field(default=None, min_length=1)
    openapi_spec: str | None = Field(default=None, pattern=_SPEC_PATH)
    auth_ref: str | None = Field(default=None, pattern=_SECRET_REF)
    methods: list[HttpMethod] = Field(default_factory=_default_methods)
    path_prefixes: list[str] = Field(default_factory=list)
    data_classes: list[DataClass] = Field(default_factory=list)
    risk_level: RiskLevel | None = None
    timeout_seconds: int = Field(default=10, ge=1, le=60)
    max_response_bytes: int = Field(default=1024 * 1024, ge=1, le=_MAX_RESPONSE)

    @model_validator(mode="after")
    def _source(self) -> ScenarioConnector:
        if self.openapi_spec is not None:
            if self.openapi_spec.startswith("/") or ".." in self.openapi_spec.split("/"):
                raise ValueError("openapi_spec must be relative and stay inside the template dir")
            if self.kind != "openapi":
                raise ValueError("openapi_spec connectors must declare kind=openapi")
            return self
        if not self.base_url:
            raise ValueError("a connector needs base_url or openapi_spec")
        return self

    def to_spec(self, tenant: str | None) -> ConnectorSpec:
        """The disabled placeholder this declaration registers."""
        if self.openapi_spec is not None or self.base_url is None:
            raise ValueError("openapi-backed connectors are built from their document")
        return ConnectorSpec(
            connector_id=self.connector_id,
            tenant=tenant,
            kind=self.kind,
            base_url=self.base_url,
            auth_ref=self.auth_ref,
            methods=self.methods,
            path_prefixes=self.path_prefixes,
            data_classes=self.data_classes,
            risk_level=self.risk_level,
            timeout_seconds=self.timeout_seconds,
            max_response_bytes=self.max_response_bytes,
            enabled=False,
        )


class ScenarioRequires(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_platform_version: str | None = Field(default=None, pattern=_VERSION)
    capabilities: list[str] = Field(default_factory=list)

    @field_validator("capabilities")
    @classmethod
    def _known_capabilities(cls, values: list[str]) -> list[str]:
        unknown = sorted(set(values) - KNOWN_CAPABILITIES)
        if unknown:
            raise ValueError(f"unknown capabilities: {', '.join(unknown)}")
        return values


class InstantiatedScenario(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    template_id: str = Field(pattern=_SAFE_ID)
    template_version: str = Field(pattern=_SAFE_ID)
    tenant: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,127}$")
    instantiated_at: datetime
    agents: list[str]
    connectors: list[str]
    plan_id: str
    approvals: list[str] = Field(default_factory=list)
    terminology: str | None = None

    @field_validator("instantiated_at")
    @classmethod
    def _aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("instantiated_at must be timezone-aware")
        return value


def version_tuple(value: str) -> tuple[int, ...]:
    return tuple(int(part) for part in value.split("."))


__all__ = [
    "InstantiatedScenario",
    "KNOWN_CAPABILITIES",
    "ScenarioAgent",
    "ScenarioConnector",
    "ScenarioPlan",
    "ScenarioRequires",
    "ScenarioStep",
    "version_tuple",
]
