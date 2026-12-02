"""SLICE-087: the connectors CLI over the file store."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest

from adk_agent import cli
from adk_agent.registry import ConnectorHealth


def _register(tmp_path, **overrides):
    args = [
        "connectors",
        "register",
        "--connectors-dir",
        str(tmp_path / "connectors"),
        "--id",
        "crm",
        "--kind",
        "http",
        "--base-url",
        "https://crm.example.com",
        "--auth-ref",
        "secret://crm/token",
        "--methods",
        "GET",
        "--path-prefixes",
        "/v1/crm/",
        "--data-classes",
        "internal",
        "--tenant",
        "acme",
    ]
    for flag, value in overrides.items():
        index = args.index(flag)
        args[index + 1] = value
    return args


def test_cli_file_flow(tmp_path, capsys):
    cli.main(_register(tmp_path))
    created = json.loads(capsys.readouterr().out)
    assert created["connector_id"] == "crm"
    assert created["enabled"] is True

    cli.main(
        [
            "connectors",
            "list",
            "--connectors-dir",
            str(tmp_path / "connectors"),
            "--tenant",
            "acme",
        ]
    )
    listed = json.loads(capsys.readouterr().out)
    assert [item["connector_id"] for item in listed] == ["crm"]

    cli.main(
        [
            "connectors",
            "disable",
            "--connectors-dir",
            str(tmp_path / "connectors"),
            "--id",
            "crm",
        ]
    )
    disabled = json.loads(capsys.readouterr().out)
    assert disabled["enabled"] is False


def test_cli_conflict_exits(tmp_path, capsys):
    cli.main(_register(tmp_path))
    capsys.readouterr()

    with pytest.raises(SystemExit) as exc:
        cli.main(_register(tmp_path, **{"--base-url": "https://other.example.com"}))

    assert exc.value.code == 1
    assert "connector" in capsys.readouterr().err


def test_cli_disable_missing_exits(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "connectors",
                "disable",
                "--connectors-dir",
                str(tmp_path / "connectors"),
                "--id",
                "crm",
            ]
        )

    assert exc.value.code == 1
    assert "connector" in capsys.readouterr().err


def test_cli_check_file(tmp_path, capsys, monkeypatch):
    cli.main(_register(tmp_path))
    capsys.readouterr()

    async def fake_check(spec):
        return ConnectorHealth(
            connector_id=spec.connector_id,
            status="unreachable",
            status_code=None,
            latency_ms=3,
            checked_at=datetime(2026, 11, 14, 9, 30, tzinfo=timezone.utc),
            reason="timeout",
        )

    monkeypatch.setattr("adk_agent.registry.check_connector", fake_check)
    cli.main(
        [
            "connectors",
            "check",
            "--connectors-dir",
            str(tmp_path / "connectors"),
            "--id",
            "crm",
        ]
    )

    result = json.loads(capsys.readouterr().out)
    assert result["connector_id"] == "crm"
    assert result["status"] == "unreachable"
    assert result["reason"] == "timeout"


def test_cli_check_missing_exits(tmp_path, capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "connectors",
                "check",
                "--connectors-dir",
                str(tmp_path / "connectors"),
                "--id",
                "crm",
            ]
        )

    assert exc.value.code == 1
    assert "connector" in capsys.readouterr().err


def test_cli_connector_enable(tmp_path, capsys):
    from adk_agent.core import ConnectorSpec
    from adk_agent.registry import FileConnectorStore

    store = FileConnectorStore(tmp_path / "connectors")

    async def seed():
        await store.add(
            ConnectorSpec(
                connector_id="crm",
                kind="http",
                base_url="https://crm.example.com",
                methods=["GET"],
                enabled=False,
            )
        )

    asyncio.run(seed())
    cli.main(
        [
            "connectors",
            "enable",
            "--connectors-dir",
            str(tmp_path / "connectors"),
            "--id",
            "crm",
            "--auth-ref",
            "secret://crm/token",
        ]
    )
    enabled = json.loads(capsys.readouterr().out)

    assert enabled["enabled"] is True
    assert enabled["auth_ref"] == "secret://crm/token"

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "connectors",
                "enable",
                "--connectors-dir",
                str(tmp_path / "connectors"),
                "--id",
                "missing",
                "--auth-ref",
                "secret://crm/token",
            ]
        )
    assert exc.value.code == 1
    assert "connectors failed:" in capsys.readouterr().err


def test_connector_enable_keeps_an_enabled_connector(tmp_path):
    from adk_agent.core import ConnectorSpec
    from adk_agent.registry import FileConnectorStore

    store = FileConnectorStore(tmp_path / "connectors")

    async def seed():
        await store.add(
            ConnectorSpec(
                connector_id="crm",
                kind="http",
                base_url="https://crm.example.com",
                methods=["GET"],
                enabled=False,
            )
        )

    asyncio.run(seed())
    first = asyncio.run(store.enable("crm", auth_ref="secret://local/one", by="cli"))
    second = asyncio.run(store.enable("crm", auth_ref="secret://local/two", by="cli"))

    assert first.auth_ref == "secret://local/one"
    assert second.auth_ref == "secret://local/one"
    stored = asyncio.run(store.get("crm"))
    assert stored is not None and stored.auth_ref == "secret://local/one"


def test_connector_enable_requires_secret_reference(tmp_path):
    from adk_agent.core import ConnectorSpec
    from adk_agent.registry import FileConnectorStore

    store = FileConnectorStore(tmp_path / "connectors")

    async def seed():
        await store.add(
            ConnectorSpec(
                connector_id="crm",
                kind="http",
                base_url="https://crm.example.com",
                methods=["GET"],
                enabled=False,
            )
        )

    asyncio.run(seed())

    with pytest.raises(ValueError):
        asyncio.run(store.enable("crm", auth_ref="plain-token", by="cli"))

    stored = asyncio.run(store.get("crm"))
    assert stored is not None and stored.enabled is False


def test_register_mcp_connector_with_risk_level(tmp_path, capsys):
    cli.main(
        [
            "connectors",
            "register",
            "--connectors-dir",
            str(tmp_path / "connectors"),
            "--id",
            "mcp-files",
            "--kind",
            "mcp",
            "--base-url",
            "stdio://files",
            "--mcp-transport",
            "stdio",
            "--mcp-command",
            "npx",
            "--mcp-args=-y,@modelcontextprotocol/server-filesystem,/srv/adk-data",
            "--data-classes",
            "confidential",
            "--risk-level",
            "L3",
        ]
    )

    payload = json.loads(capsys.readouterr().out)
    assert payload["kind"] == "mcp"
    assert payload["mcp_transport"] == "stdio"
    assert payload["mcp_command"] == "npx"
    assert payload["risk_level"] == "L3"
    assert payload["data_classes"] == ["confidential"]


def test_console_help_lists_mcp_stdio_flags(capsys):
    with pytest.raises(SystemExit) as exc:
        cli.main(["console", "--help"])

    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    assert "--allow-mcp-stdio" in help_text
    assert "--mcp-allow-command" in help_text
