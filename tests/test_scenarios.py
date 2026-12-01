"""SLICE-323: scenario templates and instantiation (ADR-0048 slice 1)."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from adk_agent.core.scenarios import InstantiatedScenario
from adk_agent.registry import FileAgentRegistry, FileArtifactStore, FileConnectorStore
from adk_agent.registry.scenarios import FileScenarioStore, ScenarioConflict
from adk_agent.registry.terminology import FileConceptSchemeStore
from adk_agent.scenarios import (
    ScenarioInstantiateConflict,
    ScenarioTemplate,
    instantiate,
    load_template,
    load_templates,
)

_TEMPLATES = Path(__file__).resolve().parents[1] / "templates" / "scenarios"
_HAS_CRYPTO = importlib.util.find_spec("cryptography") is not None
needs_crypto = pytest.mark.skipif(not _HAS_CRYPTO, reason="cryptography is not installed")


def _raw(template_id: str = "support-ticket") -> dict:
    return json.loads((_TEMPLATES / f"{template_id}.json").read_text(encoding="utf-8"))


def _key(tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    path = tmp_path / "publisher.pem"
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return key, path


class _Stores:
    def __init__(self, tmp_path) -> None:
        self.registry = FileAgentRegistry(tmp_path / "registry")
        self.artifacts = FileArtifactStore(tmp_path / "artifacts")
        self.connectors = FileConnectorStore(tmp_path / "connectors")
        self.terminology = FileConceptSchemeStore(tmp_path / "terminology")
        self.scenarios = FileScenarioStore(tmp_path / "scenarios")


def _instantiate(tmp_path, template, tenant="acme", key=None, **kwargs):
    stores = _Stores(tmp_path)
    key = key or _key(tmp_path)[0]
    record = asyncio.run(
        instantiate(
            template,
            tenant=tenant,
            registry=kwargs.pop("registry", stores.registry),
            artifact_store=stores.artifacts,
            connectors=stores.connectors,
            terminology=stores.terminology,
            scenario_store=stores.scenarios,
            private_key=key,
            key_id="publisher-1",
            builder_key=key,
            builder_key_id="builder-1",
            templates_dir=_TEMPLATES,
            **kwargs,
        )
    )
    return record, stores


def test_template_rejects_real_credentials():
    raw = _raw()
    raw["connectors"][0]["auth_ref"] = "plain-token-value"

    with pytest.raises(ValidationError):
        ScenarioTemplate.model_validate(raw)


def test_template_rejects_unknown_agent_in_plan():
    raw = _raw()
    raw["plan"]["steps"][1]["agent"] = "nobody"

    with pytest.raises(ValidationError):
        ScenarioTemplate.model_validate(raw)


def test_template_rejects_unknown_capability():
    raw = _raw()
    raw["requires"]["capabilities"].append("time-travel")

    with pytest.raises(ValidationError):
        ScenarioTemplate.model_validate(raw)


def test_plan_cycle_is_rejected():
    raw = _raw()
    raw["plan"]["steps"][0]["depends_on"] = ["reply"]

    with pytest.raises(ValidationError):
        ScenarioTemplate.model_validate(raw)


def test_duplicate_agent_names_are_rejected():
    raw = _raw()
    raw["agents"].append(dict(raw["agents"][0]))

    with pytest.raises(ValidationError):
        ScenarioTemplate.model_validate(raw)


def test_builtin_templates_are_valid():
    templates = load_templates(_TEMPLATES)

    assert [template.id for template in templates] == [
        "contract-review",
        "employee-onboarding",
        "expense-approval",
        "procurement-quote",
        "support-ticket",
    ]
    for template in templates:
        assert template.examples
        assert any(step.approval for step in template.plan.steps)
        assert all(
            connector.auth_ref is None or connector.auth_ref.startswith("secret://")
            for connector in template.connectors
        )


def test_unknown_template_is_reported():
    from adk_agent.scenarios import ScenarioNotFound

    with pytest.raises(ScenarioNotFound):
        load_template(_TEMPLATES, "no-such-scenario")


def test_template_requiring_a_newer_platform_is_rejected(tmp_path):
    from adk_agent.scenarios import PlatformTooOld

    raw = _raw()
    raw["requires"]["min_platform_version"] = "99.0.0"
    (tmp_path / "future.json").write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(PlatformTooOld):
        load_templates(tmp_path)


def test_template_openapi_spec_is_imported(tmp_path):
    template = load_template(_TEMPLATES, "contract-review")

    _, stores = _instantiate(tmp_path, template)

    spec = asyncio.run(stores.connectors.get("contract-store"))
    assert spec is not None
    assert spec.kind == "openapi"
    assert spec.enabled is False
    assert spec.tenant is None
    assert spec.auth_ref == "secret://local/contract-store-token"
    assert {operation.tool_id for operation in spec.operations} == {
        "contract-store.list",
        "contract-store.create",
        "contract-store.get",
    }
    create = next(op for op in spec.operations if op.tool_id == "contract-store.create")
    assert create.risk_level == "L3"
    assert create.write is True


def test_template_openapi_spec_needs_openapi_kind():
    raw = _raw("contract-review")
    raw["connectors"][0]["kind"] = "http"

    with pytest.raises(ValidationError):
        ScenarioTemplate.model_validate(raw)


def test_template_openapi_spec_cannot_escape_the_directory():
    raw = _raw("contract-review")
    raw["connectors"][0]["openapi_spec"] = "../evil.json"

    with pytest.raises(ValidationError):
        ScenarioTemplate.model_validate(raw)


def test_contract_review_uses_the_openapi_document():
    template = load_template(_TEMPLATES, "contract-review")

    assert template.connectors[0].openapi_spec == "openapi/contract-review.json"
    document = json.loads(
        (_TEMPLATES / "openapi" / "contract-review.json").read_text(encoding="utf-8")
    )
    assert "/contracts" in document["paths"]


def test_placeholder_connectors_are_registered_disabled(tmp_path):
    template = load_template(_TEMPLATES, "support-ticket")

    _, stores = _instantiate(tmp_path, template)

    spec = asyncio.run(stores.connectors.get("ticket-system"))
    assert spec is not None
    assert spec.enabled is False
    assert spec.tenant is None
    assert spec.auth_ref == "secret://local/ticket-system-token"


def test_instantiate_publishes_agents(tmp_path):
    template = load_template(_TEMPLATES, "support-ticket")

    _, stores = _instantiate(tmp_path, template)

    records = asyncio.run(stores.registry.list("acme"))
    [record] = records
    assert record.manifest.id == "support_triage"
    assert record.manifest.tenant == "acme"


def test_instantiate_imports_terminology(tmp_path):
    template = load_template(_TEMPLATES, "support-ticket")

    _, stores = _instantiate(tmp_path, template)

    scheme = asyncio.run(stores.terminology.get("acme", "support-ticket-terms"))
    assert scheme is not None
    assert {concept.concept_id for concept in scheme.concepts} == {
        "ticket",
        "refund",
        "complaint",
    }


def test_instantiate_records_scenario_and_audits(tmp_path):
    from adk_agent.audit import ListAuditSink

    template = load_template(_TEMPLATES, "support-ticket")
    sink = ListAuditSink()

    record, stores = _instantiate(tmp_path, template, audit=sink)

    stored = asyncio.run(stores.scenarios.get("acme", "support-ticket", "1.0.0"))
    assert stored == record
    assert record.approvals == ["reply"]
    [event] = sink.recent(10)
    assert event.action == "scenario.instantiated"
    assert event.template_id == "support-ticket"
    assert event.target == "acme/support-ticket@1.0.0"
    assert event.tenant == "acme"


def test_instantiate_rolls_back_when_connector_conflicts(tmp_path):
    from adk_agent.core.connectors import ConnectorConflict, ConnectorSpec

    template = load_template(_TEMPLATES, "support-ticket")
    stores = _Stores(tmp_path)
    asyncio.run(
        stores.connectors.add(
            ConnectorSpec(
                connector_id="ticket-system",
                tenant="acme",
                kind="http",
                base_url="https://other.example.invalid",
                methods=["GET"],
            )
        )
    )

    with pytest.raises(ConnectorConflict):
        asyncio.run(
            instantiate(
                template,
                tenant="acme",
                registry=stores.registry,
                artifact_store=stores.artifacts,
                connectors=stores.connectors,
                terminology=stores.terminology,
                scenario_store=stores.scenarios,
                private_key=_key(tmp_path)[0],
                key_id="publisher-1",
                builder_key=_key(tmp_path)[0],
                builder_key_id="builder-1",
            )
        )

    assert asyncio.run(stores.registry.list("acme")) == []
    assert asyncio.run(stores.scenarios.list("acme")) == []


def test_instantiate_is_idempotent(tmp_path):
    from adk_agent.audit import ListAuditSink

    template = load_template(_TEMPLATES, "support-ticket")
    sink = ListAuditSink()
    key = _key(tmp_path)[0]

    first, stores = _instantiate(tmp_path, template, key=key, audit=sink)
    second = asyncio.run(
        instantiate(
            template,
            tenant="acme",
            registry=stores.registry,
            artifact_store=stores.artifacts,
            connectors=stores.connectors,
            terminology=stores.terminology,
            scenario_store=stores.scenarios,
            private_key=key,
            key_id="publisher-1",
            builder_key=key,
            builder_key_id="builder-1",
            audit=sink,
        )
    )

    assert second == first
    assert len(sink.recent(10)) == 1
    assert len(asyncio.run(stores.registry.list("acme"))) == 1


def test_instantiate_is_tenant_scoped(tmp_path):
    template = load_template(_TEMPLATES, "support-ticket")
    key = _key(tmp_path)[0]

    first, stores = _instantiate(tmp_path, template, key=key)
    second, _ = _instantiate(tmp_path, template, tenant="globex", key=key)

    assert first.tenant == "acme"
    assert second.tenant == "globex"
    assert asyncio.run(stores.scenarios.list("acme")) == [first]
    assert asyncio.run(stores.scenarios.list("globex")) == [second]


class _SecondPublishFails:
    def __init__(self, inner) -> None:
        self.inner = inner
        self.calls = 0

    async def get(self, ref, tenant):
        return await self.inner.get(ref, tenant)

    async def publish(self, record):
        if self.calls >= 1:
            from adk_agent.registry import RegistryConflict

            raise RegistryConflict("second publish fails")
        self.calls += 1
        return await self.inner.publish(record)

    async def list(self, tenant):
        return await self.inner.list(tenant)


class _LifecycleSpy:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def set(self, tenant, agent_id, version, *, status, changed_by, reason):
        self.calls.append((agent_id, status))
        return None


def test_instantiate_retires_agents_when_publish_fails(tmp_path):
    raw = _raw()
    raw["agents"].append(
        {
            "name": "support_escalation",
            "instruction": "升级处理。",
            "tools": ["ping"],
        }
    )
    raw["plan"]["steps"].append(
        {"id": "escalate", "agent": "support_escalation", "depends_on": ["reply"]}
    )
    template = ScenarioTemplate.model_validate(raw)
    stores = _Stores(tmp_path)
    lifecycle = _LifecycleSpy()
    key = _key(tmp_path)[0]

    from adk_agent.registry import RegistryConflict

    with pytest.raises(RegistryConflict):
        asyncio.run(
            instantiate(
                template,
                tenant="acme",
                registry=_SecondPublishFails(stores.registry),
                artifact_store=stores.artifacts,
                connectors=stores.connectors,
                terminology=stores.terminology,
                scenario_store=stores.scenarios,
                lifecycle=lifecycle,
                private_key=key,
                key_id="publisher-1",
                builder_key=key,
                builder_key_id="builder-1",
            )
        )

    assert lifecycle.calls == [("support_triage", "retired")]
    assert asyncio.run(stores.scenarios.list("acme")) == []


def test_scenario_store_conflict_on_new_definition(tmp_path):
    from datetime import datetime, timezone

    store = FileScenarioStore(tmp_path)
    first = InstantiatedScenario(
        template_id="support-ticket",
        template_version="1.0.0",
        tenant="acme",
        instantiated_at=datetime(2026, 11, 29, tzinfo=timezone.utc),
        agents=["support_triage"],
        connectors=["ticket-system"],
        plan_id="support-ticket",
        approvals=["reply"],
        terminology="support-ticket-terms",
    )
    asyncio.run(store.put(first))

    with pytest.raises(ScenarioConflict):
        asyncio.run(store.put(first.model_copy(update={"plan_id": "other"})))


def test_cli_scenario_list(capsys):
    from adk_agent.cli import main

    main(["scenario", "list", "--templates-dir", str(_TEMPLATES)])
    payload = json.loads(capsys.readouterr().out)

    assert [item["id"] for item in payload["scenarios"]] == [
        "contract-review",
        "employee-onboarding",
        "expense-approval",
        "procurement-quote",
        "support-ticket",
    ]
    support = next(item for item in payload["scenarios"] if item["id"] == "support-ticket")
    assert support["agents"] == ["support_triage"]
    assert support["connectors"] == ["ticket-system"]
    assert support["approvals"] == ["reply"]


@needs_crypto
def test_cli_scenario_instantiate(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("ARTIFACT_URL", raising=False)
    monkeypatch.setenv("ADK_AGENT_MODEL", "gemini:gemini-2.5-pro")
    _, key_path = _key(tmp_path)
    audit = tmp_path / "audit.jsonl"
    from adk_agent.cli import main

    main(
        [
            "scenario",
            "instantiate",
            "support-ticket",
            "--tenant",
            "acme",
            "--templates-dir",
            str(_TEMPLATES),
            "--registry",
            str(tmp_path / "registry"),
            "--artifact-dir",
            str(tmp_path / "artifacts"),
            "--key",
            str(key_path),
            "--key-id",
            "publisher-1",
            "--builder-key",
            str(key_path),
            "--builder-key-id",
            "builder-1",
            "--connectors-dir",
            str(tmp_path / "connectors"),
            "--terminology-dir",
            str(tmp_path / "terminology"),
            "--scenarios-dir",
            str(tmp_path / "scenarios"),
            "--audit-file",
            str(audit),
        ]
    )
    record = json.loads(capsys.readouterr().out)

    assert record["template_id"] == "support-ticket"
    assert (tmp_path / "registry" / "acme" / "support_triage" / "1.0.0.json").is_file()
    event = json.loads(audit.read_text(encoding="utf-8").splitlines()[-1])
    assert event["action"] == "scenario.instantiated"


class _FailingArtifacts:
    async def put(self, artifact, data):
        raise RuntimeError("artifact store is down")


class _FailingScenarioStore:
    def __init__(self, inner) -> None:
        self.inner = inner

    async def get(self, *args):
        return await self.inner.get(*args)

    async def put(self, record):
        from adk_agent.registry.scenarios import ScenarioStoreUnavailable

        raise ScenarioStoreUnavailable("record store is down")

    async def list(self, tenant):
        return await self.inner.list(tenant)

    async def remove(self, *args):
        return await self.inner.remove(*args)


class _ExplodingSink:
    async def emit(self, event):
        raise RuntimeError("audit is down")


class FlakySink:
    def __init__(self) -> None:
        self.events = []

    async def emit(self, event):
        self.events.append(event)

    def recent(self, limit):
        return self.events[-limit:]


def _run_instantiate(stores, template, key, **overrides):
    kwargs = {
        "tenant": "acme",
        "registry": stores.registry,
        "artifact_store": stores.artifacts,
        "connectors": stores.connectors,
        "terminology": stores.terminology,
        "scenario_store": stores.scenarios,
        "private_key": key,
        "key_id": "publisher-1",
        "builder_key": key,
        "builder_key_id": "builder-1",
    }
    kwargs.update(overrides)
    return asyncio.run(instantiate(template, **kwargs))


def test_instantiate_reuses_an_identical_existing_version(tmp_path):
    template = load_template(_TEMPLATES, "support-ticket")
    key = _key(tmp_path)[0]
    stores = _Stores(tmp_path)
    first = _run_instantiate(stores, template, key)

    assert asyncio.run(stores.scenarios.remove("acme", "support-ticket", "1.0.0")) is True
    second = _run_instantiate(stores, template, key)

    assert second.template_id == first.template_id
    assert second.agents == first.agents
    assert len(asyncio.run(stores.registry.list("acme"))) == 1


def _lifecycle(tmp_path):
    from adk_agent.registry import FileAgentLifecycleStore

    return FileAgentLifecycleStore(tmp_path / "lifecycle")


def test_instantiate_retry_completes_after_an_artifact_failure(tmp_path):
    template = load_template(_TEMPLATES, "support-ticket")
    key = _key(tmp_path)[0]
    stores = _Stores(tmp_path)
    lifecycle = _lifecycle(tmp_path)

    with pytest.raises(RuntimeError):
        _run_instantiate(
            stores,
            template,
            key,
            artifact_store=_FailingArtifacts(),
            lifecycle=lifecycle,
        )

    # The agent set is complete, so compensation keeps it usable and a retry
    # fills in the missing artifact and the record.
    state = asyncio.run(lifecycle.get("acme", "support_triage", "1.0.0"))
    assert state.status == "published"
    assert asyncio.run(stores.scenarios.list("acme")) == []

    record = _run_instantiate(stores, template, key, lifecycle=lifecycle)

    state = asyncio.run(lifecycle.get("acme", "support_triage", "1.0.0"))
    assert state.status == "published"
    assert asyncio.run(stores.scenarios.list("acme")) == [record]


def test_instantiate_retry_completes_after_a_record_failure(tmp_path):
    from adk_agent.registry.scenarios import ScenarioStoreUnavailable

    template = load_template(_TEMPLATES, "support-ticket")
    key = _key(tmp_path)[0]
    stores = _Stores(tmp_path)
    lifecycle = _lifecycle(tmp_path)

    with pytest.raises(ScenarioStoreUnavailable):
        _run_instantiate(
            stores,
            template,
            key,
            scenario_store=_FailingScenarioStore(stores.scenarios),
            lifecycle=lifecycle,
        )

    record = _run_instantiate(stores, template, key, lifecycle=lifecycle)

    state = asyncio.run(lifecycle.get("acme", "support_triage", "1.0.0"))
    assert state.status == "published"
    assert asyncio.run(stores.scenarios.list("acme")) == [record]


def test_instantiate_retracts_record_when_audit_fails(tmp_path):
    template = load_template(_TEMPLATES, "support-ticket")
    key = _key(tmp_path)[0]
    stores = _Stores(tmp_path)
    lifecycle = _lifecycle(tmp_path)

    with pytest.raises(RuntimeError, match="audit is down"):
        _run_instantiate(stores, template, key, audit=_ExplodingSink(), lifecycle=lifecycle)

    assert asyncio.run(stores.scenarios.list("acme")) == []
    sink = FlakySink()
    record = _run_instantiate(stores, template, key, lifecycle=lifecycle, audit=sink)
    assert asyncio.run(stores.scenarios.list("acme")) == [record]
    assert [event.action for event in sink.recent(10)] == ["scenario.instantiated"]


def test_instantiate_retry_after_a_partial_failure_reports_the_retired_version(tmp_path):
    from adk_agent.registry import RegistryConflict

    raw = _raw()
    raw["agents"].append(
        {"name": "support_escalation", "instruction": "升级处理。", "tools": ["ping"]}
    )
    raw["plan"]["steps"].append(
        {"id": "escalate", "agent": "support_escalation", "depends_on": ["reply"]}
    )
    template = ScenarioTemplate.model_validate(raw)
    key = _key(tmp_path)[0]
    stores = _Stores(tmp_path)
    lifecycle = _lifecycle(tmp_path)

    with pytest.raises(RegistryConflict):
        _run_instantiate(
            stores,
            template,
            key,
            lifecycle=lifecycle,
            registry=_SecondPublishFails(stores.registry),
        )

    state = asyncio.run(lifecycle.get("acme", "support_triage", "1.0.0"))
    assert state.status == "retired"
    assert asyncio.run(stores.scenarios.list("acme")) == []

    with pytest.raises(ScenarioInstantiateConflict, match="retired"):
        _run_instantiate(stores, template, key, lifecycle=lifecycle)


def test_instantiate_fails_closed_on_a_retired_version(tmp_path):
    template = load_template(_TEMPLATES, "support-ticket")
    key = _key(tmp_path)[0]
    stores = _Stores(tmp_path)
    lifecycle = _lifecycle(tmp_path)
    first = _run_instantiate(stores, template, key, lifecycle=lifecycle)
    asyncio.run(
        lifecycle.set(
            "acme",
            "support_triage",
            "1.0.0",
            status="retired",
            changed_by="ops",
            reason="maintenance",
        )
    )
    asyncio.run(stores.scenarios.remove("acme", first.template_id, first.template_version))

    with pytest.raises(ScenarioInstantiateConflict, match="retired"):
        _run_instantiate(stores, template, key, lifecycle=lifecycle)
    assert asyncio.run(stores.scenarios.list("acme")) == []


def test_scenario_store_list_rejects_unsafe_tenant(tmp_path):
    from adk_agent.registry.paths import UnsafePath

    with pytest.raises(UnsafePath):
        asyncio.run(FileScenarioStore(tmp_path).list("../evil"))


def test_template_rejects_non_adk_agent_name():
    raw = _raw()
    raw["agents"][0]["name"] = "foo-bar"
    raw["plan"]["steps"][0]["agent"] = "foo-bar"
    raw["plan"]["steps"][1]["agent"] = "foo-bar"

    with pytest.raises(ValidationError):
        ScenarioTemplate.model_validate(raw)


def test_template_rejects_tools_compose_cannot_grant():
    raw = _raw()
    raw["agents"][0]["tools"] = ["rm"]

    with pytest.raises(ValidationError):
        ScenarioTemplate.model_validate(raw)


@needs_crypto
def test_cli_scenario_instantiate_reports_store_errors(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("ARTIFACT_URL", raising=False)
    _, key_path = _key(tmp_path)
    bad = tmp_path / "scenarios" / "acme" / "support-ticket" / "1.0.0.json"
    bad.parent.mkdir(parents=True)
    bad.write_text("{not json", encoding="utf-8")
    from adk_agent.cli import main

    with pytest.raises(SystemExit) as exc:
        main(
            [
                "scenario",
                "instantiate",
                "support-ticket",
                "--tenant",
                "acme",
                "--templates-dir",
                str(_TEMPLATES),
                "--registry",
                str(tmp_path / "registry"),
                "--artifact-dir",
                str(tmp_path / "artifacts"),
                "--key",
                str(key_path),
                "--key-id",
                "publisher-1",
                "--builder-key",
                str(key_path),
                "--builder-key-id",
                "builder-1",
                "--connectors-dir",
                str(tmp_path / "connectors"),
                "--terminology-dir",
                str(tmp_path / "terminology"),
                "--scenarios-dir",
                str(tmp_path / "scenarios"),
            ]
        )
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "scenario failed:" in err
    assert "Traceback" not in err


@needs_crypto
def test_cli_scenario_instantiate_reads_lifecycle_dir(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("ARTIFACT_URL", raising=False)
    monkeypatch.setenv("ADK_AGENT_MODEL", "gemini:gemini-2.5-pro")
    _, key_path = _key(tmp_path)
    lifecycle_dir = tmp_path / "lifecycle"
    argv = [
        "scenario",
        "instantiate",
        "support-ticket",
        "--tenant",
        "acme",
        "--templates-dir",
        str(_TEMPLATES),
        "--registry",
        str(tmp_path / "registry"),
        "--artifact-dir",
        str(tmp_path / "artifacts"),
        "--key",
        str(key_path),
        "--key-id",
        "publisher-1",
        "--builder-key",
        str(key_path),
        "--builder-key-id",
        "builder-1",
        "--connectors-dir",
        str(tmp_path / "connectors"),
        "--terminology-dir",
        str(tmp_path / "terminology"),
        "--scenarios-dir",
        str(tmp_path / "scenarios"),
        "--lifecycle-dir",
        str(lifecycle_dir),
    ]
    from adk_agent.cli import main
    from adk_agent.registry import FileAgentLifecycleStore

    main(argv)
    capsys.readouterr()
    asyncio.run(
        FileAgentLifecycleStore(lifecycle_dir).set(
            "acme",
            "support_triage",
            "1.0.0",
            status="retired",
            changed_by="ops",
            reason="maintenance",
        )
    )
    (tmp_path / "scenarios" / "acme" / "support-ticket" / "1.0.0.json").unlink()

    with pytest.raises(SystemExit) as exc:
        main(argv)
    assert exc.value.code == 1
    assert "retired" in capsys.readouterr().err


def test_cli_scenario_instantiate_accepts_lifecycle_dir(capsys):
    from adk_agent.cli import main

    with pytest.raises(SystemExit) as exc:
        main(["scenario", "instantiate", "--help"])
    assert exc.value.code == 0
    assert "--lifecycle-dir" in capsys.readouterr().out
