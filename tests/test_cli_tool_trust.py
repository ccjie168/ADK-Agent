"""SLICE-389: installed CLI tool files are local trusted state (ADR-0061 §3)."""

from __future__ import annotations

import asyncio
import json
import os
import stat
from pathlib import Path
from typing import Any

import pytest

from adk_agent.tools.cli_tools import CliToolError, load_cli_tools


def _fake_command(tmp_path: Path) -> Path:
    name = "fakecli.exe" if os.name == "nt" else "fakecli"
    path = tmp_path / name
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    if os.name != "nt":
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def _spec(command: Path, *, subcommands: tuple[str, ...] = ("run",)) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "command": str(command),
        "requires": {
            "binaries": [{"name": "fakecli"}],
            "os": ["linux", "darwin", "windows"],
        },
        "subcommands": [
            {"name": name, "args": {}, "flags": [], "read_only": True} for name in subcommands
        ],
        "output": "json",
        "timeout_seconds": 5,
        "max_output_bytes": 65536,
        "env": {},
    }


def _package(
    package_id: str,
    command: Path,
    *,
    risk_level: str = "L2",
    subcommands: tuple[str, ...] = ("run",),
) -> dict[str, Any]:
    return {
        "id": package_id,
        "version": "1.0.0",
        "risk_level": risk_level,
        "data_classes": ["internal"],
        "network_hosts": [],
        "spec": _spec(command, subcommands=subcommands),
    }


def _write(root: Path, package: dict[str, Any]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / f"{package['id']}.json").write_text(json.dumps(package), encoding="utf-8")


def _load(root: Path, enabled: list[str]):
    return asyncio.run(load_cli_tools(root, enabled=enabled, cli_path="", version_check=False))


def test_cli_tools_load_an_installed_file_without_a_catalog_or_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    command = _fake_command(tmp_path)
    root = tmp_path / "cli-tools"
    _write(root, _package("cli.acme.one", command))

    import adk_agent.registry.market as market

    calls: list[str] = []

    def _unexpected(name: str) -> Any:
        def fail(*args: Any, **kwargs: Any) -> Any:
            calls.append(name)
            raise AssertionError("load_cli_tools must not consult the market catalog")

        return fail

    for name in (
        "load_market_index",
        "verify_market_index",
        "load_market_package",
        "verify_market_package",
        "load_market_package_bytes",
        "verify_market_package_bytes",
        "fetch_market_package",
        "load_catalog_revocations",
        "enforce_not_revoked",
    ):
        monkeypatch.setattr(market, name, _unexpected(name))

    specs = _load(root, ["cli.acme.one"])

    assert [spec.tool_id for spec in specs] == ["cli.acme.one.run"]
    assert calls == []
    assert not (root / ".market").exists()


def test_cli_tools_load_a_tampered_schema_valid_file_under_accepted_local_write_trust(
    tmp_path: Path,
) -> None:
    command = _fake_command(tmp_path)
    root = tmp_path / "cli-tools"
    _write(root, _package("cli.acme.one", command))

    path = root / "cli.acme.one.json"
    tampered = json.loads(path.read_text(encoding="utf-8"))
    tampered["risk_level"] = "L1"
    tampered["version"] = "9.9.9"
    tampered["spec"]["subcommands"].append(
        {"name": "wipe", "args": {}, "flags": [], "read_only": True}
    )
    path.write_text(json.dumps(tampered), encoding="utf-8")

    specs = _load(root, ["cli.acme.one"])

    assert [spec.tool_id for spec in specs] == ["cli.acme.one.run", "cli.acme.one.wipe"]
    assert all(spec.risk_level == "L1" for spec in specs)


def test_cli_tools_reject_signature_or_digest_fields_in_an_installed_file(
    tmp_path: Path,
) -> None:
    command = _fake_command(tmp_path)
    root = tmp_path / "cli-tools"

    for field, value in (("signature", "0" * 128), ("package_digest", "f" * 64)):
        package = _package("cli.acme.one", command)
        package[field] = value
        _write(root, package)

        with pytest.raises(CliToolError) as raised:
            _load(root, ["cli.acme.one"])

        assert raised.value.error_code == "cli_unavailable"
