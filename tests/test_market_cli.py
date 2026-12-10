"""SLICE-380: kind=cli packages and static conformance (ADR-0060)."""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from adk_agent.core.market import MarketError, package_tree_digest
from adk_agent.core.market_cli import CliToolSpec
from adk_agent.registry.market import MarketTrust, verify_market_package
from adk_agent.registry.signing import sign_digest

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
CLI = {
    "schema_version": 1,
    "command": "kubectl",
    "requires": {
        "binaries": [{"name": "kubectl", "version": ">=1.28,<2"}],
        "os": ["linux", "darwin"],
    },
    "subcommands": [
        {
            "name": "get",
            "args": {"name": {"type": "string", "pattern": "^[a-z0-9][a-z0-9.-]{0,62}$"}},
            "flags": [{"name": "--namespace", "value": {"pattern": "^[a-z0-9][a-z0-9-]{0,62}$"}}],
            "read_only": True,
        }
    ],
    "output": "json",
    "timeout_seconds": 20,
    "max_output_bytes": 1048576,
    "env": {"KUBE_TOKEN": "secret://local/kube-token"},
}


def _keypair():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.generate()


def _public_hex(key) -> str:
    return key.public_key().public_bytes_raw().hex()


def _trust(catalog_key, publisher_key) -> MarketTrust:
    return MarketTrust.from_json(
        json.dumps(
            {
                "catalogs": {"official": {"catalog-1": _public_hex(catalog_key)}},
                "publishers": {"market-1": _public_hex(publisher_key)},
            }
        )
    )


def _package(
    tmp_path: Path,
    key,
    document: dict | None = None,
    *,
    risk_level: str = "L2",
    assets: list[tuple[str, str, bytes]] | None = None,
) -> Path:
    root = tmp_path / "cli-pkg"
    root.mkdir(parents=True)
    entries = assets or [("cli.json", "cli", json.dumps(document or CLI).encode())]
    market = {
        "schema_version": 1,
        "id": "cli.acme.kubectl",
        "kind": "cli",
        "version": "1.0.0",
        "owner": "ADK First Party",
        "description": "read-only kubectl commands",
        "license": "Apache-2.0",
        "platform": {"min": "0.1.0", "max": "0.2.0"},
        "permissions": {"read_only": True, "network_hosts": [], "secrets": []},
        "data_classes": ["internal"],
        "risk_level": risk_level,
        "assets": [
            {"path": path, "type": type_, "digest": hashlib.sha256(data).hexdigest()}
            for path, type_, data in entries
        ],
        "key_id": "market-1",
        "signature": "0" * 128,
        "created_at": NOW.isoformat(),
    }
    members = {path: data for path, _, data in entries}
    members["market.json"] = json.dumps(market).encode()
    market["signature"] = sign_digest(package_tree_digest(members), key)
    for path, _, data in entries:
        (root / path).write_bytes(data)
    (root / "market.json").write_text(json.dumps(market), encoding="utf-8")
    return root


def _verify(tmp_path: Path, document: dict, **kwargs):
    publisher = _keypair()
    root = _package(tmp_path, publisher, document, **kwargs)
    return verify_market_package(root, _trust(_keypair(), publisher))


def _rejects(tmp_path: Path, document: dict, **kwargs):
    with pytest.raises(MarketError) as raised:
        _verify(tmp_path, document, **kwargs)
    assert raised.value.code == "market_invalid"
    assert "cli" in str(raised.value)
    return raised.value


def _changed(mutate) -> dict:
    document = copy.deepcopy(CLI)
    mutate(document)
    return document


def test_market_cli_package_round_trips(tmp_path):
    publisher = _keypair()
    root = _package(tmp_path, publisher, CLI)

    loaded = verify_market_package(root, _trust(_keypair(), publisher))

    assert loaded.package.kind == "cli"
    assert [asset.type for asset in loaded.package.assets] == ["cli"]
    spec = CliToolSpec.model_validate(CLI)
    assert spec.subcommands[0].read_only is True


def test_cli_conformance_accepts_a_read_only_command(tmp_path):
    _verify(tmp_path, CLI)
    _verify(tmp_path / "posix", _changed(lambda doc: doc.update(command="/usr/bin/kubectl")))
    _verify(
        tmp_path / "windows",
        _changed(lambda doc: doc.update(command="C:\\Tools\\kubectl.exe")),
    )


def test_cli_conformance_rejects_shell_metacharacters(tmp_path):
    _rejects(tmp_path / "semicolon", _changed(lambda doc: doc.update(command="kubectl; rm")))
    _rejects(tmp_path / "pipe", _changed(lambda doc: doc.update(command="kubectl | tee")))
    _rejects(tmp_path / "home", _changed(lambda doc: doc.update(command="~/bin/kubectl")))
    _rejects(
        tmp_path / "relative",
        _changed(lambda doc: doc.update(command="./bin/kubectl")),
    )


def test_cli_conformance_rejects_shells_and_shims(tmp_path):
    _rejects(tmp_path / "bash", _changed(lambda doc: doc.update(command="bash")))
    _rejects(tmp_path / "python", _changed(lambda doc: doc.update(command="python3")))
    _rejects(tmp_path / "sudo", _changed(lambda doc: doc.update(command="sudo")))
    _rejects(
        tmp_path / "cmd",
        _changed(lambda doc: doc.update(command="C:\\Windows\\System32\\cmd.exe")),
    )
    _rejects(tmp_path / "shim", _changed(lambda doc: doc.update(command="C:\\bin\\tool.cmd")))
    _rejects(tmp_path / "ps1", _changed(lambda doc: doc.update(command="C:\\bin\\tool.ps1")))
    for index, command in enumerate(
        (
            "python3.11",
            "pip3.11",
            "perl5.36",
            "ruby3.2",
            "node18",
            "php8.2",
            "bash.sh",
            "sudo.sh",
            "env",
            "xargs",
        )
    ):
        _rejects(
            tmp_path / f"alias{index}",
            _changed(lambda doc, command=command: doc.update(command=command)),
        )
    for index, command in enumerate(
        (
            "C:\\bin\\python.exe.",
            "C:\\bin\\python.exe ",
            "C:\\bin\\tool.cmd.",
            "C:\\bin\\tool.CMD ",
            "C:\\bin\\tool.ps1 ",
            "C:\\bin\\tool.bat.",
            "C:\\bin\\tool.com.",
        )
    ):
        _rejects(
            tmp_path / f"trailing{index}",
            _changed(lambda doc, command=command: doc.update(command=command)),
        )
    _rejects(
        tmp_path / "ads",
        _changed(lambda doc: doc.update(command="C:\\bin\\kubectl.exe:evil")),
    )


def test_cli_conformance_requires_read_only_subcommands(tmp_path):
    _rejects(
        tmp_path / "duplicate",
        _changed(lambda doc: doc["subcommands"].append(copy.deepcopy(doc["subcommands"][0]))),
    )
    _rejects(
        tmp_path / "mutable",
        _changed(lambda doc: doc["subcommands"][0].update(read_only=False)),
    )
    _rejects(tmp_path / "empty", _changed(lambda doc: doc.update(subcommands=[])))
    _rejects(
        tmp_path / "name",
        _changed(lambda doc: doc["subcommands"][0].update(name="Get It")),
    )


def test_cli_conformance_rejects_loose_arguments(tmp_path):
    _rejects(
        tmp_path / "unbounded",
        _changed(lambda doc: doc["subcommands"][0]["args"].update(mode={})),
    )
    _rejects(
        tmp_path / "mismatch",
        _changed(
            lambda doc: doc["subcommands"][0]["args"].update(
                count={"type": "integer", "enum": ["one"]}
            )
        ),
    )
    _rejects(
        tmp_path / "flags",
        _changed(
            lambda doc: doc["subcommands"][0]["flags"].append(
                copy.deepcopy(doc["subcommands"][0]["flags"][0])
            )
        ),
    )
    _rejects(
        tmp_path / "flag-name",
        _changed(lambda doc: doc["subcommands"][0]["flags"][0].update(name="namespace")),
    )


def test_cli_conformance_rejects_unsafe_environment(tmp_path):
    for name in ("PATH", "LD_PRELOAD", "PYTHONPATH", "NODE_OPTIONS", "COMSPEC", "TEMP"):
        _rejects(
            tmp_path / name,
            _changed(lambda doc, name=name: doc.update(env={name: "secret://local/x"})),
        )
    _rejects(
        tmp_path / "literal",
        _changed(lambda doc: doc.update(env={"KUBE_TOKEN": "literal-token"})),
    )
    _rejects(
        tmp_path / "lower",
        _changed(lambda doc: doc.update(env={"kube_token": "secret://local/x"})),
    )
    _rejects(
        tmp_path / "newline",
        _changed(lambda doc: doc.update(env={"KUBE_TOKEN": "secret://local/x\n"})),
    )


def test_cli_conformance_enforces_risk_and_asset_shape(tmp_path):
    _rejects(tmp_path / "l1", CLI, risk_level="L1")
    _rejects(
        tmp_path / "extra",
        CLI,
        assets=[
            ("cli.json", "cli", json.dumps(CLI).encode()),
            ("openapi.json", "openapi", b"{}"),
        ],
    )
    _rejects(
        tmp_path / "missing",
        CLI,
        assets=[("openapi.json", "openapi", b"{}")],
    )
