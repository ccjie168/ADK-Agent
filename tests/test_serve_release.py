"""SLICE-369: serve and serve-a2a start from signed config releases (ADR-0058)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from adk_agent import cli, models
from adk_agent.core import AgentManifest, ModelPin, manifest_digest
from adk_agent.registry import FileReleaseStore, load_private_key
from adk_agent.releases import build_release


@pytest.fixture(autouse=True)
def _reset_model() -> None:
    models.set_default_model(None)
    yield
    models.set_default_model(None)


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


def _manifest(agent_id="billing", version="1.0.0", tenant="local") -> AgentManifest:
    return AgentManifest(
        id=agent_id,
        version=version,
        tenant=tenant,
        owner=tenant,
        description="billing",
        model_policy={"provider_allowlist": ["litellm"]},
        tool_grants=[],
        data_scopes=["internal"],
        exposure="none",
        execution_tier="in_process",
    )


def _signed_agent(tmp_path: Path, manifest: AgentManifest) -> dict:
    from adk_agent.core import AgentArtifact, PublishedAgent
    from adk_agent.registry import FileArtifactStore, sign_digest

    publisher, publisher_path = _keypair(tmp_path, "artifact")
    builder, _ = _keypair(tmp_path, "builder")
    release, release_path = _keypair(tmp_path, "release")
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
        published_at=datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc),
        artifact=artifact,
    )
    path = tmp_path / "registry" / manifest.tenant / manifest.id / f"{manifest.version}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.model_dump_json(), encoding="utf-8")
    trust = tmp_path / "trusted-keys.json"
    trust.write_text(
        json.dumps(
            {
                "artifact": publisher.public_key().public_bytes_raw().hex(),
                "builder": builder.public_key().public_bytes_raw().hex(),
                "release": release.public_key().public_bytes_raw().hex(),
            }
        ),
        encoding="utf-8",
    )
    return {
        "record": record,
        "trust": trust,
        "release_path": release_path,
        "publisher_path": publisher_path,
    }


def _write_release(
    tmp_path: Path,
    setup: dict,
    *,
    release_id="rel",
    version="1",
    agent_id="billing",
    agent_version="1.0.0",
    tenant="local",
    model=None,
):
    record = build_release(
        tenant=tenant,
        release_id=release_id,
        version=version,
        agent=setup["record"],
        model=ModelPin(default_model=model) if model else None,
        tools=[],
        connectors=[],
        policy=None,
        policy_digest=None,
        key=load_private_key(setup["release_path"]),
        key_id="release",
        created_at=datetime.now(timezone.utc),
        created_by="tester",
    )
    asyncio.run(FileReleaseStore(tmp_path / "releases").add(record))
    return record


def _common_args(tmp_path: Path, setup: dict) -> list[str]:
    return [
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
    ]


def _serve_args(tmp_path: Path, setup: dict, *extra: str) -> list[str]:
    return [
        "serve",
        *_common_args(tmp_path, setup),
        "--release-ref",
        "local/rel@1",
        "--agent-ref",
        "local/billing@1.0.0",
        *extra,
    ]


def _a2a_args(tmp_path: Path, setup: dict, *extra: str) -> list[str]:
    return [
        "serve-a2a",
        *_common_args(tmp_path, setup),
        "--release-ref",
        "local/rel@1",
        "--agent-ref",
        "local/billing@1.0.0",
        "--allow-unauthenticated",
        *extra,
    ]


def _run_startup(monkeypatch, args: list[str]) -> dict:
    captured: dict = {}
    monkeypatch.setattr(
        "adk_agent.mcp.server.serve_agent", lambda **kwargs: captured.update(kwargs)
    )
    monkeypatch.setattr("adk_agent.a2a.serve_a2a", lambda **kwargs: captured.update(kwargs))
    cli.main(args)
    return captured


def _run_error(monkeypatch, args: list[str], code: str, capsys) -> None:
    monkeypatch.setattr(
        "adk_agent.mcp.server.serve_agent", lambda **kwargs: pytest.fail("serve must not start")
    )
    monkeypatch.setattr(
        "adk_agent.a2a.serve_a2a", lambda **kwargs: pytest.fail("serve-a2a must not start")
    )
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == 1
    assert code in capsys.readouterr().err


def test_serve_release_starts_from_a_signed_release(monkeypatch, tmp_path):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)

    captured = _run_startup(monkeypatch, _serve_args(tmp_path, setup))

    assert captured["agent"].name == "billing"
    assert captured["agent"]._adk_manifest.id == "billing"
    assert captured["name"] == "billing"


def test_serve_release_requires_agent_ref(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    args = _serve_args(tmp_path, setup)
    index = args.index("--agent-ref")
    del args[index : index + 2]

    _run_error(monkeypatch, args, "release_invalid", capsys)


def test_serve_release_rejects_agent_and_config(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)

    _run_error(
        monkeypatch, _serve_args(tmp_path, setup, "--agent", "agent.py"), "release_invalid", capsys
    )
    _run_error(
        monkeypatch,
        _serve_args(tmp_path, setup, "--config", "config.json"),
        "release_invalid",
        capsys,
    )


def test_serve_release_rejects_multiple_refs(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)

    _run_error(
        monkeypatch,
        _serve_args(tmp_path, setup, "--release-ref", "local/rel@2"),
        "release_invalid",
        capsys,
    )


def test_serve_release_tenant_must_match_agent_ref(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    args = _serve_args(tmp_path, setup)
    index = args.index("--release-ref")
    args[index + 1] = "team-a/rel@1"

    _run_error(monkeypatch, args, "release_invalid", capsys)


def test_serve_release_agent_ref_must_match(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    args = _serve_args(tmp_path, setup)
    index = args.index("--agent-ref")
    args[index + 1] = "local/other@1.0.0"

    _run_error(monkeypatch, args, "release_invalid", capsys)


def test_serve_release_applies_the_model_before_the_sandbox(monkeypatch, tmp_path):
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

    _run_startup(monkeypatch, _serve_args(tmp_path, setup, "--model-config-dir", str(model_dir)))

    assert seen["model"] == "litellm:pinned"


def test_serve_release_model_mismatch(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("ADK_AGENT_MODEL", raising=False)
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup, model="litellm:other")

    _run_error(monkeypatch, _serve_args(tmp_path, setup), "release_model_mismatch", capsys)


def test_serve_release_null_model_skips_the_compare(monkeypatch, tmp_path):
    monkeypatch.setenv("ADK_AGENT_MODEL", "litellm:unrelated")
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup, model=None)

    captured = _run_startup(monkeypatch, _serve_args(tmp_path, setup))

    assert captured["agent"].name == "billing"


def test_serve_release_rejects_retired_version(monkeypatch, tmp_path, capsys):
    from adk_agent.registry import FileAgentLifecycleStore

    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    asyncio.run(
        FileAgentLifecycleStore(tmp_path / "registry").set(
            "local", "billing", "1.0.0", status="retired", changed_by="tester", reason="old"
        )
    )

    _run_error(monkeypatch, _serve_args(tmp_path, setup), "release_not_found", capsys)


def test_serve_release_rejects_agent_digest_drift(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    path = tmp_path / "registry" / "local" / "billing" / "1.0.0.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["manifest"]["description"] = "drifted"
    payload["digest"] = manifest_digest(AgentManifest.model_validate(payload["manifest"]))
    path.write_text(json.dumps(payload), encoding="utf-8")

    _run_error(monkeypatch, _serve_args(tmp_path, setup), "release_mismatch", capsys)


def test_serve_release_rejects_artifact_digest_drift(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    path = tmp_path / "registry" / "local" / "billing" / "1.0.0.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["artifact"]["digest"] = "sha256:" + "a" * 64
    path.write_text(json.dumps(payload), encoding="utf-8")

    _run_error(monkeypatch, _serve_args(tmp_path, setup), "release_mismatch", capsys)


def test_serve_release_rejects_tampered_release(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    path = tmp_path / "releases" / "local" / "rel" / "1.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["signature"] = "a" * 128
    path.write_text(json.dumps(payload), encoding="utf-8")

    _run_error(monkeypatch, _serve_args(tmp_path, setup), "release_untrusted", capsys)


def test_serve_release_rejects_http_registry_digest_drift(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    drifted = setup["record"].model_copy(update={"digest": "f" * 64})

    class FakeRegistry:
        async def get(self, ref: object, tenant: str) -> object:
            return drifted

        async def list(self, tenant: str) -> list:
            return [drifted]

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(cli, "_agent_registry", lambda args: FakeRegistry())

    _run_error(monkeypatch, _serve_args(tmp_path, setup), "release_mismatch", capsys)


def test_serve_release_model_store_failure(monkeypatch, tmp_path, capsys):
    from adk_agent.models.config_store import ModelConfigStoreUnavailable

    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup, model="litellm:pinned")
    audit = tmp_path / "audit.jsonl"

    def broken_store(args: object) -> object:
        raise ModelConfigStoreUnavailable("broken")

    monkeypatch.setattr(cli, "_model_config_store", broken_store)

    _run_error(
        monkeypatch,
        _serve_args(
            tmp_path,
            setup,
            "--model-config-dir",
            str(tmp_path / "model-config"),
            "--audit-file",
            str(audit),
        ),
        "release_model_unavailable",
        capsys,
    )

    events = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
    loaded = [event for event in events if event["action"] == "release.load"]
    assert len(loaded) == 1
    assert loaded[0]["status"] == "error"
    assert loaded[0]["error_code"] == "release_model_unavailable"


def test_serve_release_emits_load_audit(monkeypatch, tmp_path):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    audit = tmp_path / "audit.jsonl"

    _run_startup(monkeypatch, _serve_args(tmp_path, setup, "--audit-file", str(audit)))

    events = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
    loaded = [event for event in events if event["action"] == "release.load"]
    assert len(loaded) == 1
    assert loaded[0]["target"] == "local/rel@1"
    assert loaded[0]["status"] == "ok"


def test_serve_release_emits_error_audit_after_load(monkeypatch, tmp_path, capsys):
    from adk_agent.registry import FileAgentLifecycleStore

    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    asyncio.run(
        FileAgentLifecycleStore(tmp_path / "registry").set(
            "local", "billing", "1.0.0", status="retired", changed_by="tester", reason="old"
        )
    )
    audit = tmp_path / "audit.jsonl"

    _run_error(
        monkeypatch,
        _serve_args(tmp_path, setup, "--audit-file", str(audit)),
        "release_not_found",
        capsys,
    )

    events = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
    loaded = [event for event in events if event["action"] == "release.load"]
    assert len(loaded) == 1
    assert loaded[0]["status"] == "error"
    assert loaded[0]["error_code"] == "release_not_found"


def test_serve_require_release_needs_a_ref(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    args = _serve_args(tmp_path, setup)
    index = args.index("--release-ref")
    del args[index : index + 2]
    args.append("--require-release")

    _run_error(monkeypatch, args, "release_invalid", capsys)


def test_serve_require_release_rejects_agent_sources(monkeypatch, tmp_path, capsys):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)

    _run_error(
        monkeypatch,
        _serve_args(tmp_path, setup, "--require-release", "--agent", "agent.py"),
        "release_invalid",
        capsys,
    )


def test_serve_require_release_allows_oidc(monkeypatch, tmp_path):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)
    oidc = tmp_path / "oidc.json"
    oidc.write_text(
        json.dumps(
            {
                "issuer": "https://issuer.example",
                "audience": "adk",
                "jwks_url": "https://issuer.example/jwks",
            }
        ),
        encoding="utf-8",
    )

    captured = _run_startup(
        monkeypatch,
        _serve_args(
            tmp_path,
            setup,
            "--require-release",
            "--oidc-config",
            str(oidc),
            "--transport",
            "streamable-http",
        ),
    )

    assert captured["agent"].name == "billing"


def test_serve_a2a_starts_from_a_signed_release(monkeypatch, tmp_path):
    setup = _signed_agent(tmp_path, _manifest())
    _write_release(tmp_path, setup)

    captured = _run_startup(monkeypatch, _a2a_args(tmp_path, setup))

    assert captured["agent"].name == "billing"


@pytest.mark.parametrize(
    ("cmd", "extra"),
    [
        ("serve-many", []),
        ("serve-triggers", []),
        ("serve-tasks", ["--agent", "agent.py", "--tasks-dir", "tasks"]),
        ("serve-tool-gateway", []),
        ("serve-model-gateway", []),
        ("serve-registry", []),
        ("serve-audit", []),
    ],
)
def test_unsupported_services_reject_release_flags(monkeypatch, tmp_path, capsys, cmd, extra):
    _run_error(
        monkeypatch, [cmd, *extra, "--release-ref", "local/rel@1"], "release_invalid", capsys
    )

    _run_error(monkeypatch, [cmd, *extra, "--require-release"], "release_invalid", capsys)
