"""SLICE-367: console startup from signed config releases."""

from __future__ import annotations

import asyncio
import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent import cli, models
from adk_agent.console import build_console_app
from adk_agent.core import (
    AccessPolicy,
    AgentManifest,
    ModelPin,
    ToolPin,
    canonical_digest,
    manifest_digest,
)
from adk_agent.registry import FileReleaseStore, TrustStore, load_private_key
from adk_agent.release_mode import ReleaseBinding

AUTH = {"Authorization": "Bearer secret"}


def _keypair(tmp_path: Path, name: str):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    path = tmp_path / f"{name}.pem"
    path.write_bytes(pem)
    return key, path


def _trust_file(tmp_path: Path, keys: dict) -> Path:
    path = tmp_path / "trusted-keys.json"
    path.write_text(
        json.dumps({name: key.public_key().public_bytes_raw().hex() for name, key in keys.items()}),
        encoding="utf-8",
    )
    return path


def _manifest(agent_id="billing", version="1.0.0", grants=None) -> AgentManifest:
    return AgentManifest(
        id=agent_id,
        version=version,
        tenant="local",
        owner="local",
        description="billing",
        model_policy={"provider_allowlist": ["litellm"]},
        tool_grants=grants or [],
        data_scopes=["internal"],
        exposure="none",
        execution_tier="in_process",
    )


def _signed_agent(tmp_path: Path, manifest: AgentManifest, *, keys=None):
    from adk_agent.core import AgentArtifact, PublishedAgent
    from adk_agent.registry import FileArtifactStore, sign_digest

    if keys is None:
        publisher, publisher_path = _keypair(tmp_path, "artifact")
        builder, _ = _keypair(tmp_path, "builder")
        release, release_path = _keypair(tmp_path, "release")
    else:
        publisher = keys["publisher"]
        builder = keys["builder"]
        release = keys["release_key"]
        publisher_path = keys["publisher_path"]
        release_path = keys["release_path"]
    source = (
        "from google.adk.agents import LlmAgent\n"
        f"agent = LlmAgent(name={manifest.id!r}, model='gemini-2.5-pro')\n"
    )
    archive = tmp_path / "artifact.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("manifest.json", manifest.model_dump_json())
        bundle.writestr("agent.py", source)
    data = archive.read_bytes()
    digest = "sha256:" + hashlib.sha256(data).hexdigest()
    artifact = AgentArtifact(
        digest=digest,
        size=len(data),
        signature=sign_digest(digest, publisher),
        key_id="artifact",
        builder_signature=sign_digest(digest, builder),
        builder_key_id="builder",
    )
    asyncio.run(FileArtifactStore(tmp_path / "artifacts").put(artifact, data))
    record = PublishedAgent(
        manifest=manifest,
        digest=manifest_digest(manifest),
        signature="s" * 128,
        published_at=datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc),
        artifact=artifact,
    )
    path = tmp_path / "registry" / "local" / manifest.id / f"{manifest.version}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.model_dump_json(), encoding="utf-8")
    trust = tmp_path / "trusted-keys.json"
    trusted = json.loads(trust.read_text(encoding="utf-8")) if trust.exists() else {}
    trusted.update(
        {
            "artifact": publisher.public_key().public_bytes_raw().hex(),
            "builder": builder.public_key().public_bytes_raw().hex(),
            "release": release.public_key().public_bytes_raw().hex(),
        }
    )
    trust.write_text(json.dumps(trusted), encoding="utf-8")
    return {
        "record": record,
        "trust": trust,
        "release_path": release_path,
        "publisher": publisher,
        "builder": builder,
        "release_key": release,
        "publisher_path": publisher_path,
    }


def _write_release(
    tmp_path: Path,
    setup,
    *,
    release_id="rel",
    version="1",
    agent_id="billing",
    agent_version="1.0.0",
    model=None,
    policy=None,
    tools=None,
    connectors=None,
):
    from adk_agent.core import release_digest
    from adk_agent.releases import build_release

    policy_digest = canonical_digest(policy.model_dump(mode="json")) if policy is not None else None
    record = build_release(
        tenant="local",
        release_id=release_id,
        version=version,
        agent=setup["record"],
        model=ModelPin(default_model=model) if model else None,
        tools=tools or [],
        connectors=connectors or [],
        policy=policy,
        policy_digest=policy_digest,
        key=load_private_key(setup["release_path"]),
        key_id="release",
        created_at=datetime.now(timezone.utc),
        created_by="tester",
    )
    assert record.digest == release_digest(record)
    store = FileReleaseStore(tmp_path / "releases")
    asyncio.run(store.add(record))
    return record


def _console_args(tmp_path: Path, setup, ref="local/rel@1", *extra: str) -> list[str]:
    return [
        "console",
        "--registry",
        str(tmp_path / "registry"),
        "--artifact-dir",
        str(tmp_path / "artifacts"),
        "--artifact-keys",
        str(setup["trust"]),
        "--builder-keys",
        str(setup["trust"]),
        "--releases-dir",
        str(tmp_path / "releases"),
        "--release-ref",
        ref,
        *extra,
    ]


def _run_startup(monkeypatch, args: list[str]):
    captured: dict = {}

    def fake_run_console(**kwargs: object) -> None:
        captured.update(kwargs)

    monkeypatch.setattr("adk_agent.console.run_console", fake_run_console)
    cli.main(args)
    return captured


def _run_error(monkeypatch, args: list[str], code: str) -> None:
    monkeypatch.setattr(
        "adk_agent.console.run_console", lambda **kwargs: pytest.fail("console must not start")
    )
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == 1


def test_console_release_ref_requires_local_tenant(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)

    _run_error(monkeypatch, _console_args(tmp_path, setup, "team-a/rel@1"), "release_invalid")

    assert "release_invalid" in capsys.readouterr().err


def test_console_release_ref_conflicts_with_agents(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    args = _console_args(tmp_path, setup)
    args += ["--agents", "whatever.py"]

    _run_error(monkeypatch, args, "release_invalid")

    assert "release_invalid" in capsys.readouterr().err


def test_console_release_ref_requires_store(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("RELEASE_DATABASE_URL", raising=False)
    setup = _signed_agent(tmp_path, _manifest())
    args = _console_args(tmp_path, setup)
    index = args.index("--releases-dir")
    del args[index : index + 2]

    _run_error(monkeypatch, args, "release_store_unavailable")

    assert "release_store_unavailable" in capsys.readouterr().err


def test_console_release_ref_rejects_tampered_release(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    path = tmp_path / "releases" / "local" / "rel" / "1.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["key_id"] = "mallory"
    path.write_text(json.dumps(payload), encoding="utf-8")

    _run_error(monkeypatch, _console_args(tmp_path, setup), "release_untrusted")

    assert "release_untrusted" in capsys.readouterr().err


def test_console_release_ref_rejects_cross_release_conflicts(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup, release_id="rel", model="litellm:one")
    _write_release(tmp_path, setup, release_id="rel2", version="2", model="litellm:two")
    args = _console_args(tmp_path, setup) + ["--release-ref", "local/rel2@2"]

    _run_error(monkeypatch, args, "release_model_conflict")

    assert "release_model_conflict" in capsys.readouterr().err


def test_console_release_ref_rejects_agent_drift(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    path = tmp_path / "registry" / "local" / "billing" / "1.0.0.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["manifest"]["description"] = "drifted"
    payload["digest"] = manifest_digest(AgentManifest.model_validate(payload["manifest"]))
    path.write_text(json.dumps(payload), encoding="utf-8")

    _run_error(monkeypatch, _console_args(tmp_path, setup), "release_mismatch")

    assert "release_mismatch" in capsys.readouterr().err


def test_console_release_ref_requires_model_match(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("ADK_AGENT_MODEL", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup, model="litellm:other")

    _run_error(monkeypatch, _console_args(tmp_path, setup), "release_model_mismatch")

    assert "release_model_mismatch" in capsys.readouterr().err


def test_console_release_ref_requires_matching_policy(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup, policy=AccessPolicy(version="1", bindings=[]))

    _run_error(monkeypatch, _console_args(tmp_path, setup), "release_policy_mismatch")

    assert "release_policy_mismatch" in capsys.readouterr().err


def test_console_release_ref_requires_resolvable_tools(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(
        tmp_path,
        setup,
        tools=[
            ToolPin(
                tool_id="crm",
                version="1",
                source="function",
                entry_digest="a" * 64,
            )
        ],
    )

    _run_error(monkeypatch, _console_args(tmp_path, setup), "release_tools_unavailable")

    assert "release_tools_unavailable" in capsys.readouterr().err


def test_console_release_model_applies_before_artifact_load(monkeypatch, tmp_path):
    monkeypatch.delenv("ADK_AGENT_MODEL", raising=False)
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup, model="litellm:pinned")
    model_dir = tmp_path / "model-config"
    model_dir.mkdir()
    (model_dir / "model.txt").write_text("litellm:pinned\n", encoding="utf-8")
    seen: dict = {}

    def fake_install(args: object) -> None:
        seen["model"] = models.effective_default_model()

    monkeypatch.setattr(cli, "_install_agent_sandbox", fake_install)
    args = _console_args(tmp_path, setup) + ["--model-config-dir", str(model_dir)]

    captured = _run_startup(monkeypatch, args)

    assert seen["model"] == "litellm:pinned"
    assert captured["release"] is not None
    assert captured["release"].models == frozenset({"litellm:pinned"})
    assert captured["release"].policy_digest is None
    assert ("local", "billing", "1.0.0") in captured["release"].pinned
    models.set_default_model(None)


def test_console_release_ref_rejects_oidc(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    args = _console_args(tmp_path, setup) + ["--oidc-config", "oidc.json"]

    _run_error(monkeypatch, args, "release_invalid")

    assert "release_invalid" in capsys.readouterr().err


def _probe_agents() -> dict:
    return {"probe": LlmAgent(name="probe", model="gemini-2.5-pro")}


def _policy(version: str = "1") -> dict:
    return {
        "version": version,
        "bindings": [{"role": "ops", "tenant": "local", "allow": ["policy.update:*"]}],
    }


def test_console_release_policy_lock(tmp_path):
    policy_file = tmp_path / "policy.json"
    policy_file.write_text(json.dumps(_policy()), encoding="utf-8")
    pinned = canonical_digest(AccessPolicy.model_validate(_policy("2")).model_dump(mode="json"))
    app = build_console_app(
        _probe_agents(),
        auth_token="secret",
        roles=["ops"],
        policy_file=str(policy_file),
        release=ReleaseBinding(models=frozenset(), policy_digest=pinned, pinned={}),
    )

    with TestClient(app) as client:
        response = client.put("/api/policy", headers=AUTH, json=_policy("3"))
        current = client.get("/api/policy", headers=AUTH)

    assert response.status_code == 409
    assert response.json()["error"] == "release_policy_locked"
    assert current.json()["version"] == "1"
    assert json.loads(policy_file.read_text(encoding="utf-8"))["version"] == "1"


def test_console_release_model_lock(tmp_path):
    from adk_agent.registry.model_config import FileModelConfigStore

    model_dir = tmp_path / "model-config"
    model_dir.mkdir()
    (model_dir / "model.txt").write_text("litellm:one\n", encoding="utf-8")
    models.set_default_model(None)
    app = build_console_app(
        _probe_agents(),
        auth_token="secret",
        roles=["admin"],
        model_config_store=FileModelConfigStore(model_dir),
        release=ReleaseBinding(models=frozenset({"litellm:one"}), policy_digest=None, pinned={}),
    )

    before = models.effective_default_model()
    with TestClient(app) as client:
        rejected = client.put("/api/model-config", headers=AUTH, json={"model": "litellm:two"})
        after_rejection = models.effective_default_model()
        current = client.get("/api/model-config", headers=AUTH)
        allowed = client.put("/api/model-config", headers=AUTH, json={"model": "litellm:one"})

    assert rejected.status_code == 409
    assert rejected.json()["error"] == "release_model_locked"
    assert after_rejection == before
    assert current.json()["model"] == "litellm:one"
    assert allowed.status_code == 200
    models.set_default_model(None)


class _Registry:
    def __init__(self, records: list) -> None:
        self.records = records

    async def list(self, tenant: str) -> list:
        return self.records


def _published_record(tmp_path: Path):
    setup = _signed_agent(tmp_path, _manifest())
    return setup["record"]


def test_console_release_on_demand_is_pinned(tmp_path):
    record = _published_record(tmp_path)
    registry = _Registry([record])
    release = ReleaseBinding(
        models=frozenset(),
        policy_digest=None,
        pinned={("local", "billing", "1.0.0"): (record.digest, record.artifact.digest)},
    )
    app = build_console_app(
        _probe_agents(),
        auth_token="secret",
        roles=["admin"],
        registry=registry,
        artifact_trust=TrustStore({}),
        artifact_store=object(),
        release=release,
    )

    with TestClient(app) as client:
        unpinned = client.post(
            "/api/registry/load",
            headers=AUTH,
            json={"tenant": "local", "id": "billing", "version": "2.0.0"},
        )
        mismatched_release = ReleaseBinding(
            models=frozenset(),
            policy_digest=None,
            pinned={("local", "billing", "1.0.0"): ("f" * 64, "e" * 64)},
        )
        app2 = build_console_app(
            _probe_agents(),
            auth_token="secret",
            roles=["admin"],
            registry=registry,
            artifact_trust=TrustStore({}),
            artifact_store=object(),
            release=mismatched_release,
        )
        with TestClient(app2) as client2:
            mismatched = client2.post(
                "/api/registry/load",
                headers=AUTH,
                json={"tenant": "local", "id": "billing", "version": "1.0.0"},
            )

    assert unpinned.status_code == 403
    assert unpinned.json()["error"] == "release_pinned"
    assert mismatched.status_code == 409
    assert mismatched.json()["error"] == "release_mismatch"


def test_console_release_ref_rejects_a_bad_signature(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    path = tmp_path / "releases" / "local" / "rel" / "1.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["signature"] = "a" * 128
    path.write_text(json.dumps(payload), encoding="utf-8")

    _run_error(monkeypatch, _console_args(tmp_path, setup), "release_untrusted")

    assert "release_untrusted" in capsys.readouterr().err


def test_console_release_ref_missing_release(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)

    _run_error(monkeypatch, _console_args(tmp_path, setup, "local/missing@1"), "release_not_found")

    assert "release_not_found" in capsys.readouterr().err


def test_console_release_ref_rejects_a_policy_conflict(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup, release_id="rel", policy=AccessPolicy(version="1", bindings=[]))
    _write_release(
        tmp_path,
        setup,
        release_id="rel2",
        version="2",
        policy=AccessPolicy(version="2", bindings=[]),
    )
    args = _console_args(tmp_path, setup) + ["--release-ref", "local/rel2@2"]

    _run_error(monkeypatch, args, "release_policy_conflict")

    assert "release_policy_conflict" in capsys.readouterr().err


def test_console_release_ref_rejects_duplicate_agents(monkeypatch, tmp_path, capsys):
    first = _signed_agent(tmp_path, _manifest(version="1.0.0"))
    _write_release(tmp_path, first, release_id="rel")
    second_manifest = _manifest(version="1.0.1")
    second = _signed_agent(tmp_path, second_manifest, keys=first)
    _write_release(tmp_path, second, release_id="rel2", version="2")
    args = _console_args(tmp_path, second) + ["--release-ref", "local/rel2@2"]

    _run_error(monkeypatch, args, "release_duplicate_agent")

    assert "release_duplicate_agent" in capsys.readouterr().err


def test_console_release_model_store_failure(monkeypatch, tmp_path, capsys):
    from adk_agent.models.config_store import ModelConfigStoreUnavailable

    class BrokenStore:
        async def get(self) -> str:
            raise ModelConfigStoreUnavailable("broken")

        async def put(self, model: str) -> str:
            raise ModelConfigStoreUnavailable("broken")

    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    monkeypatch.setattr(cli, "_model_config_store", lambda args: BrokenStore())
    args = _console_args(tmp_path, setup) + ["--model-config-dir", str(tmp_path / "models")]

    _run_error(monkeypatch, args, "release_model_unavailable")

    assert "release_model_unavailable" in capsys.readouterr().err


def test_console_release_ref_reports_tool_drift(monkeypatch, tmp_path, capsys):
    from adk_agent.core import ConnectorSpec
    from adk_agent.releases import derive_pins

    setup = _signed_agent(tmp_path, _manifest(grants=[{"tool_id": "crm"}]))
    connector = ConnectorSpec(
        connector_id="crm",
        kind="http",
        base_url="https://crm.example.com",
        methods=["GET"],
        risk_level="L2",
    )
    connectors_dir = tmp_path / "connectors"
    connectors_dir.mkdir()
    (connectors_dir / "crm.json").write_text(connector.model_dump_json(), encoding="utf-8")
    tools, connector_pins = derive_pins(
        tenant="local",
        grants=[type("Grant", (), {"tool_id": "crm"})],
        entries=[],
        connectors=[connector],
    )
    _write_release(tmp_path, setup, tools=tools, connectors=connector_pins)
    raised = connector.model_copy(update={"risk_level": "L3"})
    (connectors_dir / "crm.json").write_text(raised.model_dump_json(), encoding="utf-8")

    _run_error(
        monkeypatch,
        _console_args(tmp_path, setup) + ["--connectors-dir", str(connectors_dir)],
        "release_tools_mismatch",
    )

    assert "release_tools_mismatch" in capsys.readouterr().err


def test_console_release_emits_a_load_audit(monkeypatch, tmp_path):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    audit = tmp_path / "audit.jsonl"

    _run_startup(monkeypatch, _console_args(tmp_path, setup) + ["--audit-file", str(audit)])

    events = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
    loaded = [event for event in events if event["action"] == "release.load"]
    assert len(loaded) == 1
    assert loaded[0]["target"] == "local/rel@1"
    assert loaded[0]["status"] == "ok"


def test_console_require_release_needs_a_ref(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    args = _console_args(tmp_path, setup)
    index = args.index("--release-ref")
    del args[index : index + 2]
    args.append("--require-release")

    _run_error(monkeypatch, args, "release_invalid")

    assert "release_invalid" in capsys.readouterr().err


def test_console_require_release_rejects_other_sources(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    args = _console_args(tmp_path, setup) + ["--require-release", "--agents", "whatever.py"]

    _run_error(monkeypatch, args, "release_invalid")

    assert "release_invalid" in capsys.readouterr().err

    oidc = _console_args(tmp_path, setup) + ["--require-release", "--oidc-config", "oidc.json"]
    _run_error(monkeypatch, oidc, "release_invalid")
    assert "release_invalid" in capsys.readouterr().err


def test_console_require_release_starts_from_a_release(monkeypatch, tmp_path):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)

    captured = _run_startup(monkeypatch, _console_args(tmp_path, setup) + ["--require-release"])

    assert captured["release"] is not None
    assert ("local", "billing", "1.0.0") in captured["release"].pinned


def test_release_migration_guide():
    guide = Path(__file__).resolve().parents[1] / "docs" / "guides" / "release-migration.md"
    text = guide.read_text(encoding="utf-8")
    for needle in (
        "releases publish",
        "releases verify",
        "--release-ref",
        "--require-release",
        "回滚",
    ):
        assert needle in text
