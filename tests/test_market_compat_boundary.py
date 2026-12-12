"""SLICE-390: lock the ADR-0061 v1 compatibility boundary.

These cases are green on the baseline: they record behaviour that already exists
so later slices cannot silently widen the compatibility contract (platform
filtering in ``list``, dependency/tool version matrices, execute-on-verify).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import stat
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent
from pydantic import ValidationError

from adk_agent import __version__, cli
from adk_agent.console import build_console_app
from adk_agent.core import market as core_market
from adk_agent.core.market import (
    MarketIndex,
    MarketPackage,
    MarketPlatform,
    catalog_digest,
    package_tree_digest,
)
from adk_agent.registry import FileConnectorStore
from adk_agent.registry import market as market_module
from adk_agent.registry.market import MarketError, MarketTrust, load_market_package
from adk_agent.registry.signing import sign_digest
from adk_agent.tools import cli_tools
from adk_agent.tools.cli_tools import InstalledCliTool, load_cli_tools

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)
OPENAPI = (
    b'{"openapi": "3.0.0", "info": {"title": "sap", "version": "1"}, '
    b'"servers": [{"url": "https://sap.example.com"}], '
    b'"paths": {"/items": {"get": {"operationId": "listItems"}}}}'
)
TEMPLATE_DATA = Path("templates/scenarios/support-ticket.json").read_text(encoding="utf-8").encode()
OUT_OF_RANGE = {"min": "9.0.0", "max": "9.9.9"}
HOST_OS = {"linux": "linux", "darwin": "darwin", "win32": "windows"}.get(sys.platform, "linux")
OTHER_OS = "darwin" if HOST_OS != "darwin" else "linux"


def _keypair():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.generate()


def _public_hex(key) -> str:
    return key.public_key().public_bytes_raw().hex()


def _keys_file(tmp_path: Path, catalog_key, publisher_key) -> Path:
    path = tmp_path / "market-keys.json"
    path.write_text(
        json.dumps(
            {
                "catalogs": {"official": {"catalog-1": _public_hex(catalog_key)}},
                "publishers": {"market-1": _public_hex(publisher_key)},
            }
        ),
        encoding="utf-8",
    )
    return path


def _trust(tmp_path: Path, catalog_key, publisher_key) -> MarketTrust:
    return MarketTrust.from_json(_keys_file(tmp_path, catalog_key, publisher_key).read_text())


def _package(
    tmp_path: Path,
    key,
    *,
    kind: str = "connector",
    package_id: str = "connector.sap.material",
    version: str = "1.0.0",
    platform: dict | None = None,
    asset_name: str = "openapi.json",
    asset_type: str = "openapi",
    data: bytes = OPENAPI,
) -> Path:
    root = tmp_path / f"{package_id}-{version}"
    root.mkdir()
    market = {
        "schema_version": 1,
        "id": package_id,
        "kind": kind,
        "version": version,
        "owner": "ADK First Party",
        "description": "read-only asset",
        "license": "Apache-2.0",
        "platform": platform or {"min": "0.1.0", "max": "0.2.0"},
        "permissions": {"read_only": True, "network_hosts": [], "secrets": []},
        "data_classes": ["internal"],
        "risk_level": "L2",
        "assets": [
            {"path": asset_name, "type": asset_type, "digest": hashlib.sha256(data).hexdigest()}
        ],
        "key_id": "market-1",
        "signature": "0" * 128,
        "created_at": NOW.isoformat(),
    }
    members = {asset_name: data, "market.json": json.dumps(market).encode()}
    digest = package_tree_digest(members)
    market["signature"] = sign_digest(digest, key)
    (root / asset_name).write_bytes(data)
    (root / "market.json").write_text(json.dumps(market), encoding="utf-8")
    return root


def _zip_package(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(source).as_posix())


def _entry(package: Path) -> dict:
    loaded = load_market_package(package)
    market = loaded.package
    return {
        "id": market.id,
        "kind": market.kind,
        "version": market.version,
        "owner": market.owner,
        "summary": market.description,
        "platform": {"min": market.platform.min, "max": market.platform.max},
        "permissions": {"read_only": True},
        "data_classes": market.data_classes,
        "risk_level": market.risk_level,
        "package_digest": loaded.package_digest,
        "package_path": f"packages/{market.id}-{market.version}.zip",
    }


def _signed_index(catalog_key, entries: list[dict]) -> MarketIndex:
    document = {
        "schema_version": 1,
        "catalog_id": "official",
        "generated_at": NOW.isoformat(),
        "entries": entries,
        "signature": "0" * 128,
        "key_id": "catalog-1",
    }
    signature = sign_digest(catalog_digest(MarketIndex(**document)), catalog_key)
    return MarketIndex(**{**document, "signature": signature})


def _catalog(tmp_path: Path, catalog_key, publisher_key, specs: list[dict]) -> Path:
    root = tmp_path / "catalog"
    root.mkdir()
    entries = []
    for spec in specs:
        package = _package(tmp_path, publisher_key, **spec)
        _zip_package(package, root / f"packages/{package.name}.zip")
        entries.append(_entry(package))
    (root / "index.json").write_text(_signed_index(catalog_key, entries).model_dump_json())
    return root


def _cli_spec(*, os_list=None, binaries=None) -> dict:
    return {
        "schema_version": 1,
        "command": "kubectl",
        "requires": {
            "binaries": [
                {"name": name, "version": ">=1.28,<2"} for name in (binaries or ["kubectl"])
            ],
            "os": os_list or ["linux", "darwin", "windows"],
        },
        "subcommands": [
            {
                "name": "get",
                "args": {"resource": {"enum": ["pods", "deployments"]}},
                "flags": [],
                "read_only": True,
            }
        ],
        "output": "text",
        "timeout_seconds": 20,
        "max_output_bytes": 1048576,
        "env": {},
    }


def _cli_sources(spec: dict) -> list[dict]:
    return [
        {
            "kind": "cli",
            "package_id": "cli.acme.kubectl",
            "asset_name": "cli.json",
            "asset_type": "cli",
            "data": json.dumps(spec).encode(),
        }
    ]


def _install_cli(catalog: Path, keys: Path, target_dir: Path, *extra: str):
    cli.main(
        [
            "market",
            "install",
            "cli.acme.kubectl",
            "--catalog",
            str(catalog),
            "--market-keys",
            str(keys),
            "--target",
            "cli",
            "--target-dir",
            str(target_dir),
            *extra,
        ]
    )


def _install_template(catalog: Path, keys: Path, target_dir: Path, *extra: str):
    cli.main(
        [
            "market",
            "install",
            "template.support.ticket",
            "--catalog",
            str(catalog),
            "--market-keys",
            str(keys),
            "--target",
            "templates",
            "--target-dir",
            str(target_dir),
            *extra,
        ]
    )


def _fake_binary(directory: Path, name: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (f"{name}.exe" if os.name == "nt" else name)
    path.write_bytes(b"")
    if os.name != "nt":
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _console_app(tmp_path: Path, catalog: Path, trust: MarketTrust) -> TestClient:
    connector_dir = tmp_path / "connectors"
    return build_console_app(
        {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")},
        auth_token="secret",
        roles=["admin"],
        connectors=FileConnectorStore(connector_dir),
        market_catalog=str(catalog),
        market_trust=trust,
        market_install_dir=str(connector_dir),
    )


def test_market_list_and_show_display_out_of_range_platforms(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [{"package_id": "connector.sap.material", "platform": OUT_OF_RANGE}],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    assert not core_market.platform_supports(MarketPlatform(**OUT_OF_RANGE), __version__)

    cli.main(["market", "list", "--catalog", str(root), "--market-keys", str(keys)])
    listed = json.loads(capsys.readouterr().out)
    assert [entry["id"] for entry in listed] == ["connector.sap.material"]
    assert listed[0]["platform"] == OUT_OF_RANGE

    cli.main(
        [
            "market",
            "show",
            "connector.sap.material",
            "--catalog",
            str(root),
            "--market-keys",
            str(keys),
        ]
    )
    shown = json.loads(capsys.readouterr().out)
    assert shown["version"] == "1.0.0"
    assert shown["platform"] == OUT_OF_RANGE


def test_market_verify_enforces_platform_bounds_with_market_invalid(tmp_path, monkeypatch):
    key = _keypair()
    root = _package(tmp_path, key, platform=OUT_OF_RANGE)
    calls: list[tuple[str, str, str]] = []
    real_supports = core_market.platform_supports

    def spy(platform, version):
        calls.append((platform.min, platform.max, version))
        return real_supports(platform, version)

    monkeypatch.setattr(market_module, "platform_supports", spy)

    with pytest.raises(MarketError) as raised:
        market_module.verify_market_package(
            root, MarketTrust.from_json(_keys_file(tmp_path, key, key).read_text())
        )

    assert raised.value.code == "market_invalid"
    assert calls == [("9.0.0", "9.9.9", __version__)]


def test_market_install_enforces_platform_bounds_with_market_invalid(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
                "platform": OUT_OF_RANGE,
            }
        ],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    target = tmp_path / "templates"

    with pytest.raises(SystemExit) as raised:
        _install_template(root, keys, target)

    assert raised.value.code == 1
    assert "market_invalid" in capsys.readouterr().err
    assert not target.exists() or not list(target.iterdir())


def test_console_market_install_enforces_platform_bounds(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [{"package_id": "connector.sap.material", "platform": OUT_OF_RANGE}],
    )
    client = _console_app(tmp_path, root, _trust(tmp_path, catalog_key, publisher_key))

    with TestClient(client) as app:
        listed = app.get("/api/market/catalog", headers={"Authorization": "Bearer secret"})
        installed = app.post(
            "/api/market/install",
            json={"id": "connector.sap.material"},
            headers={"Authorization": "Bearer secret"},
        )

    assert listed.status_code == 200
    assert [entry["id"] for entry in listed.json()["entries"]] == ["connector.sap.material"]
    assert installed.status_code == 400
    assert installed.json() == {"error": "market_invalid"}
    assert not (tmp_path / "connectors/connector.sap.material.json").exists()


def test_market_install_without_cli_path_skips_os_and_binary_checks(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        _cli_sources(_cli_spec(os_list=[OTHER_OS], binaries=["kubectl", "kustomize"])),
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    target = tmp_path / "cli-tools"

    _install_cli(root, keys, target)

    assert (target / "cli.acme.kubectl.json").is_file()


def test_requires_binary_version_is_advisory_and_never_executed(tmp_path, monkeypatch):
    catalog_key, publisher_key = _keypair(), _keypair()
    spec = _cli_spec(os_list=[HOST_OS], binaries=["kubectl"])
    spec["requires"]["binaries"][0]["version"] = ">=999.0.0"
    root = _catalog(tmp_path, catalog_key, publisher_key, _cli_sources(spec))
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    bin_dir = tmp_path / "bin"
    _fake_binary(bin_dir, "kubectl")

    def no_exec(*args, **kwargs):
        raise AssertionError("install must not execute external commands")

    monkeypatch.setattr(subprocess, "run", no_exec)
    monkeypatch.setattr(subprocess, "Popen", no_exec)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", no_exec)

    _install_cli(root, keys, tmp_path / "cli-tools", "--cli-path", str(bin_dir))

    assert (tmp_path / "cli-tools/cli.acme.kubectl.json").is_file()


def _write_installed_tool(root: Path, spec: dict) -> InstalledCliTool:
    root.mkdir(parents=True, exist_ok=True)
    installed = InstalledCliTool.model_validate(
        {
            "id": "cli.acme.one",
            "version": "1.0.0",
            "risk_level": "L2",
            "data_classes": ["internal"],
            "network_hosts": [],
            "spec": spec,
        }
    )
    (root / "cli.acme.one.json").write_text(installed.model_dump_json(), encoding="utf-8")
    return installed


def test_market_gateway_enable_resolves_the_command_and_runs_version_check(tmp_path, monkeypatch):
    name = "fakecli.exe" if os.name == "nt" else "fakecli"
    spec = _cli_spec(os_list=[OTHER_OS], binaries=["fakecli"])
    spec["command"] = name
    spec["requires"]["binaries"][0]["version"] = ">=999.0.0"
    tool_root = tmp_path / "tools"
    _write_installed_tool(tool_root, spec)
    bin_dir = tmp_path / "bin"
    binary = _fake_binary(bin_dir, "fakecli")
    argv: list[list[str]] = []

    async def fake_run(command, *, env, timeout, max_output):
        argv.append([str(part) for part in command])
        return cli_tools._RunResult(0, b"", b"", False)

    monkeypatch.setattr(cli_tools, "_run", fake_run)

    tools = asyncio.run(load_cli_tools(tool_root, enabled=["cli.acme.one"], cli_path=str(bin_dir)))

    assert [tool.tool_id for tool in tools] == ["cli.acme.one.get"]
    assert argv == [[str(binary.resolve()), "--version"]]

    missing = _cli_spec(os_list=[OTHER_OS], binaries=["fakecli"])
    missing["command"] = "missingcli.exe" if os.name == "nt" else "missingcli"
    missing_root = tmp_path / "missing-tools"
    _write_installed_tool(missing_root, missing)
    with pytest.raises(cli_tools.CliToolError) as raised:
        asyncio.run(load_cli_tools(missing_root, enabled=["cli.acme.one"], cli_path=str(bin_dir)))
    assert raised.value.error_code == "cli_unavailable"


def test_market_schema_rejects_new_compatibility_fields():
    assert set(MarketPlatform.model_fields) == {"min", "max"}
    assert "requires" not in MarketPackage.model_fields
    assert "compatibility" not in MarketPackage.model_fields

    with pytest.raises(ValidationError):
        MarketPlatform(min="0.1.0", max="0.2.0", dependencies=[])

    base = {
        "schema_version": 1,
        "id": "connector.sap.material",
        "kind": "connector",
        "version": "1.0.0",
        "owner": "ADK First Party",
        "description": "read-only asset",
        "license": "Apache-2.0",
        "platform": {"min": "0.1.0", "max": "0.2.0"},
        "permissions": {"read_only": True, "network_hosts": [], "secrets": []},
        "data_classes": ["internal"],
        "risk_level": "L2",
        "assets": [{"path": "openapi.json", "type": "openapi", "digest": "0" * 64}],
        "signature": "0" * 128,
        "key_id": "market-1",
        "created_at": NOW.isoformat(),
        "requires": {"binaries": []},
    }
    with pytest.raises(ValidationError):
        MarketPackage(**base)
