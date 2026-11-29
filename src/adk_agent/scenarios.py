"""Scenario templates: load them and instantiate them into a tenant (ADR-0048)."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import __version__
from .compose import COMPOSE_TOOLS, build_composed, compose_and_publish
from .core.audit import AuditEvent
from .core.identity import Principal
from .core.scenarios import (
    InstantiatedScenario,
    ScenarioAgent,
    ScenarioConnector,
    ScenarioPlan,
    ScenarioRequires,
    version_tuple,
)
from .registry.artifacts import artifact_digest
from .runtime.execution import dev_agent_ref
from .semantics import ConceptScheme
from .tools import OpenApiImportError, import_openapi

_SAFE_ID = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"


class ScenarioError(Exception):
    """A template cannot be loaded or instantiated."""


class ScenarioNotFound(ScenarioError):
    pass


class InvalidScenario(ScenarioError):
    pass


class PlatformTooOld(ScenarioError):
    pass


class ScenarioInstantiateConflict(ScenarioError):
    pass


class ScenarioRollbackError(ScenarioError):
    """Instantiation failed and its compensation failed too."""


class ScenarioTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=_SAFE_ID)
    version: str = Field(pattern=_SAFE_ID)
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    audience: str = Field(min_length=1)
    agents: list[ScenarioAgent] = Field(min_length=1, max_length=8)
    plan: ScenarioPlan
    connectors: list[ScenarioConnector] = Field(default_factory=list, max_length=8)
    terminology: ConceptScheme | None = None
    examples: list[str] = Field(min_length=1, max_length=10)
    requires: ScenarioRequires = Field(default_factory=ScenarioRequires)

    @model_validator(mode="after")
    def _consistent(self) -> ScenarioTemplate:
        names = [agent.name for agent in self.agents]
        if len(set(names)) != len(names):
            raise ValueError("agent names must be unique")
        for step in self.plan.steps:
            if step.agent not in names:
                raise ValueError(f"plan step {step.id!r} references unknown agent {step.agent!r}")
        connector_ids = [connector.connector_id for connector in self.connectors]
        if len(set(connector_ids)) != len(connector_ids):
            raise ValueError("connector ids must be unique")
        for connector in self.connectors:
            if connector.openapi_spec is None:
                connector.to_spec(None)
        for agent in self.agents:
            unknown = sorted(set(agent.tools) - COMPOSE_TOOLS)
            if unknown:
                raise ValueError(
                    f"agent {agent.name!r} asks for tools compose cannot grant: "
                    f"{', '.join(unknown)}"
                )
        return self


def _check_platform(requires: ScenarioRequires, template_id: str) -> None:
    if requires.min_platform_version is None:
        return
    if version_tuple(requires.min_platform_version) > version_tuple(__version__):
        raise PlatformTooOld(
            f"{template_id} needs platform {requires.min_platform_version}, this is {__version__}"
        )


def _load_file(path: Path) -> ScenarioTemplate:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InvalidScenario(f"unreadable template {path.name}") from exc
    try:
        template = ScenarioTemplate.model_validate(raw)
    except ValueError as exc:
        raise InvalidScenario(f"template {path.name} is invalid") from exc
    _check_platform(template.requires, template.id)
    return template


def load_templates(directory: str | Path) -> list[ScenarioTemplate]:
    """Every valid template under ``directory``, sorted by id."""
    base = Path(directory)
    if not base.is_dir():
        raise InvalidScenario(f"template directory {base} does not exist")
    templates = [_load_file(path) for path in sorted(base.glob("*.json"))]
    ids = [template.id for template in templates]
    if len(set(ids)) != len(ids):
        raise InvalidScenario("duplicate template ids in the template directory")
    return sorted(templates, key=lambda template: template.id)


def load_template(directory: str | Path, template_id: str) -> ScenarioTemplate:
    for template in load_templates(directory):
        if template.id == template_id:
            return template
    raise ScenarioNotFound(f"template {template_id!r} not found")


def instantiation_event(record: InstantiatedScenario) -> AuditEvent:
    """The ``scenario.instantiated`` audit event for one run."""
    return AuditEvent(
        event_id=uuid.uuid4().hex,
        run_id=uuid.uuid4().hex,
        trace_id=uuid.uuid4().hex,
        tenant=record.tenant,
        principal=Principal(tenant=record.tenant, subject="scenario_installer", kind="service"),
        agent_ref=dev_agent_ref("scenario_installer"),
        action="scenario.instantiated",
        target=f"{record.tenant}/{record.template_id}@{record.template_version}",
        args_hash=None,
        result_hash=None,
        data_classes=[],
        latency_ms=0,
        egress="none",
        status="ok",
        template_id=record.template_id,
        timestamp=datetime.now(timezone.utc),
    )


def _connector_spec(connector: ScenarioConnector, templates_dir: Any) -> Any:
    """The placeholder for one template connector, expanding an OpenAPI document."""
    if connector.openapi_spec is None:
        return connector.to_spec(None)
    if templates_dir is None:
        raise InvalidScenario(
            f"connector {connector.connector_id} needs an OpenAPI document but no "
            "template directory was given"
        )
    base = Path(templates_dir).resolve()
    path = (base / connector.openapi_spec).resolve()
    if not path.is_relative_to(base):
        raise InvalidScenario(f"openapi_spec {connector.openapi_spec!r} escapes the template dir")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise InvalidScenario(f"openapi_spec {connector.openapi_spec!r} is unreadable") from None
    try:
        imported = import_openapi(document, connector.connector_id, base_url=connector.base_url)
    except OpenApiImportError as exc:
        raise InvalidScenario(
            f"openapi_spec {connector.openapi_spec!r} was rejected ({exc.code})"
        ) from None
    return imported.connector.model_copy(
        update={
            "tenant": None,
            "enabled": False,
            "auth_ref": connector.auth_ref,
        }
    )


async def instantiate(
    template: ScenarioTemplate,
    *,
    tenant: str,
    registry: Any,
    artifact_store: Any,
    connectors: Any,
    terminology: Any,
    scenario_store: Any,
    private_key: Any,
    key_id: str,
    builder_key: Any,
    builder_key_id: str,
    lifecycle: Any = None,
    audit: Any = None,
    templates_dir: Any = None,
    now: datetime | None = None,
) -> InstantiatedScenario:
    """Install a template into ``tenant``: placeholders, terms, agents, record."""
    existing = await scenario_store.get(tenant, template.id, template.version)
    if existing is not None:
        return existing

    built: list[tuple[ScenarioAgent, bytes]] = []
    for agent in template.agents:
        _, data = build_composed(
            template_id="single-llm",
            name=agent.name,
            version=template.version,
            tenant=tenant,
            description=agent.description,
            instruction=agent.instruction,
            tools=agent.tools,
            data_classes=agent.data_classes,
        )
        built.append((agent, data))

    published_versions = {
        (record.manifest.id, record.manifest.version): (
            record.artifact.digest if record.artifact is not None else None
        )
        for record in await registry.list(tenant)
    }
    for agent, data in built:
        key = (agent.name, template.version)
        if key not in published_versions:
            continue
        if published_versions[key] != artifact_digest(data):
            raise ScenarioInstantiateConflict(
                f"{tenant}/{agent.name}@{template.version} is already published "
                "with a different artifact"
            )
        if lifecycle is not None:
            state = await lifecycle.get(tenant, agent.name, template.version)
            if state.status == "retired":
                raise ScenarioInstantiateConflict(
                    f"{tenant}/{agent.name}@{template.version} is retired; publish a "
                    "new template version or clear its lifecycle state"
                )

    for connector in template.connectors:
        await connectors.add(_connector_spec(connector, templates_dir))
    if template.terminology is not None:
        await terminology.put(tenant, template.terminology)

    record = InstantiatedScenario(
        template_id=template.id,
        template_version=template.version,
        tenant=tenant,
        instantiated_at=now or datetime.now(timezone.utc),
        agents=[agent.name for agent in template.agents],
        connectors=[connector.connector_id for connector in template.connectors],
        plan_id=template.plan.plan_id,
        approvals=template.plan.approvals,
        terminology=(template.terminology.scheme_id if template.terminology is not None else None),
    )
    stored: InstantiatedScenario | None = None

    async def compensate() -> None:
        """Drop the record, and retire only a genuinely partial agent set.

        When every template agent now exists in the registry the set is complete:
        a retry republishes idempotently, fills in missing artifacts and writes
        the record, so retiring would turn a transient failure into a permanent
        one (retirement is terminal). A partial set is retired instead so no
        half-live agents remain; such a version fails closed on retry.
        """
        if stored is not None:
            await scenario_store.remove(tenant, template.id, template.version)
        if lifecycle is None:
            return
        after = {
            (record.manifest.id, record.manifest.version) for record in await registry.list(tenant)
        }
        ours = [(agent.name, template.version) for agent in template.agents]
        if all(key in after for key in ours):
            return
        for name, version in ours:
            if (name, version) not in after or (name, version) in published_versions:
                continue
            await lifecycle.set(
                tenant,
                name,
                version,
                status="retired",
                changed_by="scenario_installer",
                reason=f"scenario {template.id}@{template.version} failed",
            )

    try:
        for agent in template.agents:
            await compose_and_publish(
                template_id="single-llm",
                name=agent.name,
                version=template.version,
                tenant=tenant,
                description=agent.description,
                instruction=agent.instruction,
                tools=agent.tools,
                data_classes=agent.data_classes,
                registry=registry,
                artifact_store=artifact_store,
                private_key=private_key,
                key_id=key_id,
                builder_key=builder_key,
                builder_key_id=builder_key_id,
                now=now,
            )
        stored = await scenario_store.put(record)
        if audit is not None:
            await audit.emit(instantiation_event(stored))
    except Exception as exc:
        try:
            await compensate()
        except Exception as rollback_exc:
            raise ScenarioRollbackError(
                f"instantiation failed ({type(exc).__name__}) and the rollback also failed"
            ) from rollback_exc
        raise
    return stored


__all__ = [
    "InvalidScenario",
    "PlatformTooOld",
    "ScenarioError",
    "ScenarioInstantiateConflict",
    "ScenarioNotFound",
    "ScenarioRollbackError",
    "ScenarioTemplate",
    "instantiate",
    "instantiation_event",
    "load_template",
    "load_templates",
]
