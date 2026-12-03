"""SLICE-366: the releases publish/list/show/verify CLI."""

from __future__ import annotations

import asyncio
import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from adk_agent import cli
from adk_agent.core import (
    AgentManifest,
    canonical_digest,
    manifest_digest,
)
from adk_agent.registry import FileReleaseStore
from adk_agent.releases import sanitized_connector_projection
from adk_agent.tools.catalog import ToolCatalog, ToolEntry, write_tool_catalog


def _keypair(tmp_path: Path, name: str):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    private_path = tmp_path / f"{name}.pem"
    private_path.write_bytes(pem)
    return key, private_path


def _manifest(*, tenant="acme", agent_id="billing", grants=None) -> AgentManifest:
    return AgentManifest(
        id=agent_id,
        version="1.0.0",
        tenant=tenant,
        owner=tenant,
        description="billing",
        model_policy={"provider_allowlist": ["litellm"]},
        tool_grants=grants if grants is not None else [],
        data_scopes=["internal"],
        exposure="none",
        execution_tier="in_process",
    )


def _artifact(tmp_path: Path, manifest: AgentManifest, publisher, builder):
    from adk_agent.core import AgentArtifact
    from adk_agent.registry import FileArtifactStore, sign_digest

    payload = manifest.model_dump(mode="json")
    archive = tmp_path / "artifact.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("manifest.json", json.dumps(payload))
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
    store = FileArtifactStore(tmp_path / "artifacts")
    asyncio.run(store.put(artifact, data))
    return artifact


def _publish_agent(tmp_path: Path, manifest: AgentManifest, *, trusted=True):
    """Write a signed registry record and artifact bytes, without the CLI."""
    from adk_agent.core import PublishedAgent

    publisher, publisher_path = _keypair(tmp_path, "artifact")
    builder, _ = _keypair(tmp_path, "builder")
    release, release_path = _keypair(tmp_path, "release")
    artifact = _artifact(tmp_path, manifest, publisher, builder)
    record = PublishedAgent(
        manifest=manifest,
        digest=manifest_digest(manifest),
        signature="s" * 128,
        published_at=datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc),
        artifact=artifact,
    )
    path = tmp_path / "registry" / manifest.tenant / manifest.id / f"{manifest.version}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(record.model_dump_json(), encoding="utf-8")
    trust_path = _trust_file(
        tmp_path,
        "trusted-keys.json",
        {"artifact": publisher, "builder": builder, "release": release},
    )
    return {
        "record": record,
        "artifact_path": publisher_path,
        "release_path": release_path,
        "trust_path": trust_path,
        "artifact_keys": trust_path,
        "builder_keys": trust_path,
        "publisher": publisher,
        "builder": builder,
        "release": release,
    }


def _write_connector(tmp_path: Path, **overrides) -> str:
    payload = {
        "connector_id": "crm",
        "kind": "http",
        "base_url": "https://crm.example.com",
        "methods": ["GET"],
        "path_prefixes": ["/v1/"],
        "data_classes": ["internal"],
        "risk_level": "L2",
        "enabled": True,
    }
    payload.update(overrides)
    if payload["kind"] == "mcp":
        payload.pop("methods", None)
        payload.pop("path_prefixes", None)
    path = tmp_path / "connectors" / f"{payload['connector_id']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return payload["connector_id"]


def _catalog(tmp_path: Path, entries) -> str:
    path = tmp_path / "tools.json"
    write_tool_catalog(path, ToolCatalog(version=1, tools=entries))
    return str(path)


def _trust_file(tmp_path: Path, name: str, keys: dict) -> Path:
    path = tmp_path / name
    path.write_text(
        json.dumps(
            {label: key.public_key().public_bytes_raw().hex() for label, key in keys.items()}
        ),
        encoding="utf-8",
    )
    return path


def _base_args(tmp_path: Path, setup) -> list[str]:
    return [
        "releases",
        "publish",
        "--tenant",
        "acme",
        "--id",
        "billing-release",
        "--version",
        "1",
        "--agent-ref",
        "acme/billing@1.0.0",
        "--registry",
        str(tmp_path / "registry"),
        "--artifact-dir",
        str(tmp_path / "artifacts"),
        "--artifact-keys",
        str(setup["artifact_keys"]),
        "--builder-keys",
        str(setup["builder_keys"]),
        "--releases-dir",
        str(tmp_path / "releases"),
        "--key",
        str(setup["release_path"]),
        "--key-id",
        "release",
        "--no-policy",
        "--no-model-pin",
        "--created-by",
        "tester",
    ]


def _without_signature(publish: list[str]) -> list[str]:
    verify = list(publish)
    verify[1] = "verify"
    for flag in ("--key", "--key-id", "--created-by"):
        index = verify.index(flag)
        del verify[index : index + 2]
    return verify


def _store(tmp_path: Path) -> FileReleaseStore:
    return FileReleaseStore(tmp_path / "releases")


def _run_error(args: list[str], code: str) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(args)
    assert exc.value.code == 1


def test_releases_publish_writes_signed_record(tmp_path, capsys):
    from adk_agent.core import release_digest
    from adk_agent.registry import verify_digest

    _write_connector(tmp_path, connector_id="crm")
    catalog = _catalog(
        tmp_path,
        [ToolEntry(tool_id="crm.read", source="function", description="read")],
    )
    manifest = _manifest(grants=[{"tool_id": "crm.read"}, {"tool_id": "crm"}])
    setup = _publish_agent(tmp_path, manifest)

    cli.main(
        _base_args(tmp_path, setup)
        + ["--connectors-dir", str(tmp_path / "connectors"), "--tool-catalog", catalog]
    )

    out = capsys.readouterr().out.strip()
    assert out.startswith("published acme/billing-release@1 ")
    record = asyncio.run(_store(tmp_path).get("acme", "billing-release", "1"))
    assert record is not None
    assert record.policy is None and record.policy_digest is None
    assert record.model is None
    assert record.created_by == "tester"
    assert record.key_id == "release"
    assert record.digest == release_digest(record)
    assert verify_digest(record.digest, record.signature, setup["release"].public_key())


def test_releases_publish_rejects_tenant_mismatch(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    args = _base_args(tmp_path, setup)
    args[args.index("--agent-ref") + 1] = "other/billing@1.0.0"

    _run_error(args, "release_invalid")

    assert "release_invalid" in capsys.readouterr().err


def test_releases_publish_requires_a_store(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("RELEASE_DATABASE_URL", raising=False)
    setup = _publish_agent(tmp_path, _manifest())
    args = _base_args(tmp_path, setup)
    index = args.index("--releases-dir")
    del args[index : index + 2]

    _run_error(args, "release_store_unavailable")

    assert "release_store_unavailable" in capsys.readouterr().err


def test_releases_publish_missing_agent(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    args = _base_args(tmp_path, setup)
    args[args.index("--agent-ref") + 1] = "acme/nope@9.9.9"

    _run_error(args, "release_not_found")

    assert "release_not_found" in capsys.readouterr().err


def test_releases_publish_requires_artifact(tmp_path, capsys):
    from adk_agent.core import PublishedAgent

    manifest = _manifest()
    record = PublishedAgent(
        manifest=manifest,
        digest=manifest_digest(manifest),
        signature="s" * 128,
        published_at=datetime(2026, 12, 3, 10, 0, tzinfo=timezone.utc),
        artifact=None,
    )
    path = tmp_path / "registry" / "acme" / "billing" / "1.0.0.json"
    (tmp_path / "registry" / "acme" / "billing").mkdir(parents=True, exist_ok=True)
    path.write_text(record.model_dump_json(), encoding="utf-8")
    publisher, publisher_path = _keypair(tmp_path, "artifact")
    builder, _ = _keypair(tmp_path, "builder")
    trust = _trust_file(tmp_path, "trusted-keys.json", {"artifact": publisher, "builder": builder})

    _run_error(
        _base_args(
            tmp_path,
            {
                "artifact_keys": trust,
                "builder_keys": trust,
                "artifact_path": publisher_path,
                "release_path": publisher_path,
            },
        ),
        "release_invalid",
    )

    assert "release_invalid" in capsys.readouterr().err


def test_releases_publish_rejects_untrusted_artifact(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    other, _ = _keypair(tmp_path, "other")
    other_keys = _trust_file(tmp_path, "other-keys.json", {"other": other})
    args = _base_args(tmp_path, setup)
    args[args.index("--artifact-keys") + 1] = str(other_keys)

    _run_error(args, "release_untrusted")

    assert "release_untrusted" in capsys.readouterr().err
    assert asyncio.run(_store(tmp_path).get("acme", "billing-release", "1")) is None


def test_releases_publish_requires_resolvable_tools(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest(grants=[{"tool_id": "missing.tool"}]))

    _run_error(_base_args(tmp_path, setup), "release_tools_unavailable")

    assert "release_tools_unavailable" in capsys.readouterr().err


def test_releases_publish_rejects_incompatible_tool_source(tmp_path, capsys):
    _write_connector(tmp_path, connector_id="crm")
    catalog = _catalog(tmp_path, [ToolEntry(tool_id="crm", source="mcp", description="wrong kind")])
    setup = _publish_agent(tmp_path, _manifest(grants=[{"tool_id": "crm"}]))

    _run_error(
        _base_args(tmp_path, setup)
        + ["--connectors-dir", str(tmp_path / "connectors"), "--tool-catalog", catalog],
        "release_tools_unavailable",
    )

    assert "release_tools_unavailable" in capsys.readouterr().err


def test_releases_publish_is_idempotent(tmp_path):
    setup = _publish_agent(tmp_path, _manifest())
    args = _base_args(tmp_path, setup)

    cli.main(args)
    first = asyncio.run(_store(tmp_path).get("acme", "billing-release", "1"))
    cli.main(args)
    second = asyncio.run(_store(tmp_path).get("acme", "billing-release", "1"))

    assert first == second
    assert first is not None


def test_releases_publish_conflicts(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    cli.main(_base_args(tmp_path, setup))
    policy_path = tmp_path / "policy.json"
    policy_path.write_text('{"version":"1","bindings":[]}', encoding="utf-8")

    args = _base_args(tmp_path, setup)
    index = args.index("--no-policy")
    args[index] = "--policy"
    args.insert(index + 1, str(policy_path))
    _run_error(args, "release_conflict")

    assert "release_conflict" in capsys.readouterr().err


def test_releases_publish_pins_tools_and_connectors(tmp_path):
    _write_connector(tmp_path, connector_id="crm")
    _write_connector(
        tmp_path,
        connector_id="erp",
        kind="openapi",
        operations=[{"tool_id": "erp.create", "path": "/orders", "method": "POST", "write": True}],
        risk_level="L3",
        data_classes=["confidential"],
    )
    catalog = _catalog(
        tmp_path,
        [ToolEntry(tool_id="crm.read", source="function", description="read")],
    )
    grants = [{"tool_id": "crm.read"}, {"tool_id": "erp.create"}, {"tool_id": "crm"}]
    manifest = _manifest(grants=grants)
    setup = _publish_agent(tmp_path, manifest)

    cli.main(
        _base_args(tmp_path, setup)
        + ["--connectors-dir", str(tmp_path / "connectors"), "--tool-catalog", catalog]
    )

    record = asyncio.run(_store(tmp_path).get("acme", "billing-release", "1"))
    assert record is not None
    pins = {pin.tool_id: pin for pin in record.tools}
    assert pins["crm.read"].source == "function"
    assert pins["crm.read"].entry_digest is not None
    assert pins["crm.read"].config_digest is None
    assert pins["erp.create"].source == "connector"
    assert pins["erp.create"].config_digest is not None
    assert pins["erp.create"].risk_level == "L3"
    assert pins["crm"].source == "connector"

    projections = {pin.connector_id: pin for pin in record.connectors}
    assert set(projections) == {"crm", "erp"}
    assert projections["crm"].mcp_transport is None


def test_releases_publish_pins_mcp_tools(tmp_path):
    _write_connector(
        tmp_path,
        connector_id="sap",
        kind="mcp",
        base_url="https://sap.example.com",
        mcp_transport="http",
        methods=None,
        path_prefixes=None,
    )
    _write_connector(
        tmp_path,
        connector_id="sap.crm",
        kind="mcp",
        base_url="https://sap-crm.example.com",
        mcp_transport="http",
        methods=None,
        path_prefixes=None,
    )
    manifest = _manifest(grants=[{"tool_id": "sap.crm.query"}])
    setup = _publish_agent(tmp_path, manifest)

    cli.main(_base_args(tmp_path, setup) + ["--connectors-dir", str(tmp_path / "connectors")])

    record = asyncio.run(_store(tmp_path).get("acme", "billing-release", "1"))
    assert record is not None
    assert [(pin.tool_id, pin.source) for pin in record.tools] == [("sap.crm.query", "mcp")]
    assert [pin.connector_id for pin in record.connectors] == ["sap.crm"]
    assert record.tools[0].risk_level == "L2"


def test_releases_publish_pins_default_model(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    model_dir = tmp_path / "model-config"
    model_dir.mkdir()
    (model_dir / "model.txt").write_text("deepseek/chat\n", encoding="utf-8")
    args = _base_args(tmp_path, setup)
    index = args.index("--no-model-pin")
    del args[index]
    args += ["--model-config-dir", str(model_dir)]

    cli.main(args)

    record = asyncio.run(_store(tmp_path).get("acme", "billing-release", "1"))
    assert record is not None and record.model is not None
    assert record.model.default_model == "litellm:deepseek/chat"

    with pytest.raises(SystemExit) as exc:
        cli.main(args + ["--no-model-pin"])
    assert exc.value.code == 1
    assert "release_invalid" in capsys.readouterr().err


def test_releases_publish_requires_policy_choice(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    args = _base_args(tmp_path, setup)
    del args[args.index("--no-policy")]

    _run_error(args, "release_invalid")

    assert "release_invalid" in capsys.readouterr().err


def test_releases_list_and_show(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    cli.main(_base_args(tmp_path, setup))
    capsys.readouterr()

    cli.main(["releases", "list", "--tenant", "acme", "--releases-dir", str(tmp_path / "releases")])
    listed = json.loads(capsys.readouterr().out)
    assert [item["release_id"] for item in listed] == ["billing-release"]

    cli.main(
        [
            "releases",
            "show",
            "--tenant",
            "acme",
            "--id",
            "billing-release",
            "--version",
            "1",
            "--releases-dir",
            str(tmp_path / "releases"),
        ]
    )
    shown = json.loads(capsys.readouterr().out)
    assert shown["release_id"] == "billing-release"


def test_releases_show_missing(tmp_path, capsys):
    _run_error(
        [
            "releases",
            "show",
            "--tenant",
            "acme",
            "--id",
            "nope",
            "--version",
            "1",
            "--releases-dir",
            str(tmp_path / "releases"),
        ],
        "release_not_found",
    )

    assert "release_not_found" in capsys.readouterr().err


def test_releases_show_rejects_unsafe_tenant(tmp_path, capsys):
    _run_error(
        [
            "releases",
            "show",
            "--tenant",
            "../evil",
            "--id",
            "rel",
            "--version",
            "1",
            "--releases-dir",
            str(tmp_path / "releases"),
        ],
        "release_invalid",
    )

    assert "release_invalid" in capsys.readouterr().err


def test_releases_publish_rejects_a_bad_tool_catalog(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest(grants=[{"tool_id": "crm"}]))
    catalog = tmp_path / "tools.json"
    catalog.write_text("{not json", encoding="utf-8")

    _run_error(
        _base_args(tmp_path, setup) + ["--tool-catalog", str(catalog)],
        "release_tools_unavailable",
    )
    assert "release_tools_unavailable" in capsys.readouterr().err


def test_releases_verify_reports_drift(tmp_path, capsys):
    _write_connector(tmp_path, connector_id="crm")
    manifest = _manifest(grants=[{"tool_id": "crm"}])
    setup = _publish_agent(tmp_path, manifest)
    publish = _base_args(tmp_path, setup) + ["--connectors-dir", str(tmp_path / "connectors")]
    cli.main(publish)
    capsys.readouterr()

    verify = _without_signature(publish)
    cli.main(verify)
    assert "release verified acme/billing-release@1" in capsys.readouterr().out

    _write_connector(tmp_path, connector_id="crm", risk_level="L3")
    _run_error(verify, "release_tools_mismatch")
    assert "release_tools_mismatch" in capsys.readouterr().err


def test_releases_verify_rejects_an_untrusted_signature(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    publish = _base_args(tmp_path, setup)
    cli.main(publish)
    capsys.readouterr()

    other, _ = _keypair(tmp_path, "other")
    other_keys = _trust_file(tmp_path, "other-keys.json", {"other": other})
    verify = _without_signature(publish)
    verify[verify.index("--artifact-keys") + 1] = str(other_keys)

    _run_error(verify, "release_untrusted")
    assert "release_untrusted" in capsys.readouterr().err


def test_releases_verify_requires_policy_flag(tmp_path, capsys):
    policy_path = tmp_path / "policy.json"
    policy_path.write_text('{"version":"1","bindings":[]}', encoding="utf-8")
    setup = _publish_agent(tmp_path, _manifest())
    publish = _base_args(tmp_path, setup)
    index = publish.index("--no-policy")
    publish[index] = "--policy"
    publish.insert(index + 1, str(policy_path))
    cli.main(publish)
    capsys.readouterr()

    verify = _without_signature(publish)
    index = verify.index("--policy")
    del verify[index : index + 2]
    verify.append("--no-policy")

    _run_error(verify, "release_policy_mismatch")
    assert "release_policy_mismatch" in capsys.readouterr().err


def test_releases_verify_requires_a_policy_choice(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    publish = _base_args(tmp_path, setup)
    cli.main(publish)
    capsys.readouterr()

    verify = _without_signature(publish)
    index = verify.index("--no-policy")
    del verify[index]

    _run_error(verify, "release_policy_mismatch")
    assert "release_policy_mismatch" in capsys.readouterr().err


def test_releases_show_rejects_a_tampered_record(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    cli.main(_base_args(tmp_path, setup))
    capsys.readouterr()
    path = tmp_path / "releases" / "acme" / "billing-release" / "1.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["key_id"] = "mallory"
    path.write_text(json.dumps(payload), encoding="utf-8")

    _run_error(
        [
            "releases",
            "show",
            "--tenant",
            "acme",
            "--id",
            "billing-release",
            "--version",
            "1",
            "--releases-dir",
            str(tmp_path / "releases"),
        ],
        "release_untrusted",
    )
    assert "release_untrusted" in capsys.readouterr().err


def test_releases_verify_reports_a_disabled_connector_as_mismatch(tmp_path, capsys):
    _write_connector(tmp_path, connector_id="crm")
    setup = _publish_agent(tmp_path, _manifest(grants=[{"tool_id": "crm"}]))
    publish = _base_args(tmp_path, setup) + ["--connectors-dir", str(tmp_path / "connectors")]
    cli.main(publish)
    capsys.readouterr()

    _write_connector(tmp_path, connector_id="crm", enabled=False)
    _run_error(_without_signature(publish), "release_tools_mismatch")
    assert "release_tools_mismatch" in capsys.readouterr().err


def test_releases_publish_rejects_unreadable_artifact_keys(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    bad_keys = tmp_path / "bad-keys.json"
    bad_keys.write_text("{not json", encoding="utf-8")
    args = _base_args(tmp_path, setup)
    args[args.index("--artifact-keys") + 1] = str(bad_keys)

    _run_error(args, "release_untrusted")
    assert "release_untrusted" in capsys.readouterr().err


def test_releases_verify_audits_a_failure(tmp_path, capsys):
    _write_connector(tmp_path, connector_id="crm")
    setup = _publish_agent(tmp_path, _manifest(grants=[{"tool_id": "crm"}]))
    publish = _base_args(tmp_path, setup) + ["--connectors-dir", str(tmp_path / "connectors")]
    cli.main(publish)
    capsys.readouterr()
    _write_connector(tmp_path, connector_id="crm", risk_level="L3")
    audit = tmp_path / "audit.jsonl"

    _run_error(_without_signature(publish) + ["--audit-file", str(audit)], "release_tools_mismatch")

    events = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
    verified = [event for event in events if event["action"] == "release.verify"]
    assert len(verified) == 1
    assert verified[0]["status"] == "error"
    assert verified[0]["error_code"] == "release_tools_mismatch"


def test_derive_pins_respects_tenant_visibility_and_enabled():
    from adk_agent.core import ConnectorSpec
    from adk_agent.releases import ReleaseCommandError, derive_pins

    hidden = ToolEntry(tool_id="hidden.tool", source="function", tenant="other")
    global_entry = ToolEntry(tool_id="global.tool", source="function", tenant=None)
    grant = type("Grant", (), {"tool_id": "global.tool"})
    pins, connectors = derive_pins(
        tenant="acme", grants=[grant], entries=[hidden, global_entry], connectors=[]
    )
    assert [pin.tool_id for pin in pins] == ["global.tool"]
    assert connectors == []

    with pytest.raises(ReleaseCommandError) as exc:
        derive_pins(
            tenant="acme",
            grants=[type("Grant", (), {"tool_id": "hidden.tool"})],
            entries=[hidden],
            connectors=[],
        )
    assert exc.value.code == "release_tools_unavailable"

    plain = ConnectorSpec(
        connector_id="sap",
        kind="http",
        base_url="https://sap.example.com",
        methods=["GET"],
    )
    with pytest.raises(ReleaseCommandError):
        derive_pins(
            tenant="acme",
            grants=[type("Grant", (), {"tool_id": "sap.query"})],
            entries=[],
            connectors=[plain],
        )

    disabled = plain.model_copy(update={"connector_id": "crm", "enabled": False})
    with pytest.raises(ReleaseCommandError):
        derive_pins(
            tenant="acme",
            grants=[type("Grant", (), {"tool_id": "crm"})],
            entries=[],
            connectors=[disabled],
        )


def test_releases_verify_rejects_a_tampered_record(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    publish = _base_args(tmp_path, setup)
    cli.main(publish)
    capsys.readouterr()
    path = tmp_path / "releases" / "acme" / "billing-release" / "1.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["key_id"] = "mallory"
    path.write_text(json.dumps(payload), encoding="utf-8")

    _run_error(_without_signature(publish), "release_untrusted")
    assert "release_untrusted" in capsys.readouterr().err


def test_releases_verify_rejects_a_bad_tool_catalog(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    cli.main(_base_args(tmp_path, setup))
    capsys.readouterr()
    catalog = tmp_path / "tools.json"
    catalog.write_text("{not json", encoding="utf-8")

    _run_error(
        _without_signature(_base_args(tmp_path, setup)) + ["--tool-catalog", str(catalog)],
        "release_tools_unavailable",
    )
    assert "release_tools_unavailable" in capsys.readouterr().err


def test_releases_verify_audits_success_once(tmp_path, capsys):
    setup = _publish_agent(tmp_path, _manifest())
    publish = _base_args(tmp_path, setup)
    cli.main(publish)
    capsys.readouterr()
    audit = tmp_path / "audit.jsonl"

    cli.main(_without_signature(publish) + ["--audit-file", str(audit)])

    events = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
    verified = [event for event in events if event["action"] == "release.verify"]
    assert len(verified) == 1
    assert verified[0]["status"] == "ok"


def test_releases_publish_audits(tmp_path):
    setup = _publish_agent(tmp_path, _manifest())
    audit = tmp_path / "audit.jsonl"

    cli.main(_base_args(tmp_path, setup) + ["--audit-file", str(audit)])

    events = [json.loads(line) for line in audit.read_text(encoding="utf-8").splitlines()]
    published = [event for event in events if event["action"] == "release.publish"]
    assert len(published) == 1
    assert published[0]["target"] == "acme/billing-release@1"
    assert published[0]["args_hash"]


def test_connector_projection_excludes_secrets_and_address():
    from adk_agent.core import ConnectorSpec

    base = ConnectorSpec(
        connector_id="crm",
        kind="http",
        base_url="https://crm.example.com",
        auth_ref="secret://acme/crm",
        methods=["GET"],
        path_prefixes=["/v1/"],
        data_classes=["internal"],
        risk_level="L2",
    )
    moved = base.model_copy(
        update={"base_url": "https://other.example.com", "auth_ref": "secret://acme/other"}
    )
    assert canonical_digest(sanitized_connector_projection(base)) == canonical_digest(
        sanitized_connector_projection(moved)
    )

    raised = base.model_copy(update={"risk_level": "L3"})
    assert canonical_digest(sanitized_connector_projection(base)) != canonical_digest(
        sanitized_connector_projection(raised)
    )
    rendered = json.dumps(sanitized_connector_projection(base))
    assert "crm.example.com" not in rendered
    assert "secret://" not in rendered
