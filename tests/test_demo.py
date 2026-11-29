"""SLICE-327: the loopback demo environment (ADR-0050 slice 2)."""

from __future__ import annotations

import asyncio
import json
import os
import urllib.request

import pytest

from adk_agent import cli
from adk_agent.demo import prepare, start_mock


@pytest.fixture
def no_kek():
    saved = {
        name: os.environ.pop(name)
        for name in ("ADK_SECRET_KEKS", "ADK_SECRET_KEKS_FILE")
        if name in os.environ
    }
    yield
    os.environ.pop("ADK_SECRET_KEKS", None)
    os.environ.pop("ADK_SECRET_KEKS_FILE", None)
    os.environ.update(saved)


def test_demo_prepares_and_prints_steps(tmp_path, capsys, no_kek):
    root = tmp_path / "demo"

    cli.main(["demo", "--dir", str(root), "--port", "8123", "--no-serve"])

    info = json.loads(capsys.readouterr().out)
    assert info["url"] == "http://127.0.0.1:8123/"
    assert info["token"] == "demo-token"
    assert len(info["steps"]) == 3
    assert "开始使用" in "".join(info["steps"])
    assert (root / "scenarios").is_dir()
    assert (root / "templates" / "support-ticket.json").is_file()


def test_demo_seed_state(tmp_path, no_kek):
    from adk_agent.registry import FileConnectorStore, FileCredentialStore, FileScenarioStore

    root = tmp_path / "demo"
    server, port = start_mock()
    try:
        seeded = asyncio.run(prepare(root, mock_port=port))
    finally:
        server.should_exit = True

    assert sorted(seeded["scenarios"]) == ["contract-review", "support-ticket"]
    record = asyncio.run(
        FileScenarioStore(root / "scenarios").get("local", "support-ticket", "1.0.0")
    )
    assert record is not None
    assert record.tenant == "local"
    spec = asyncio.run(FileConnectorStore(root / "connectors").get("ticket-system"))
    assert spec is not None
    assert spec.enabled is True
    assert spec.base_url == f"http://127.0.0.1:{port}"
    assert spec.auth_ref == "secret://local/ticket-system-token"
    binding = asyncio.run(
        FileCredentialStore(root / "credentials").get("local", "ticket-system-token")
    )
    assert binding is not None
    assert binding.secret_ref == "secret://local/ticket-system-token"


def test_demo_refuses_non_loopback(tmp_path, capsys, no_kek):
    with pytest.raises(SystemExit) as exc:
        cli.main(["demo", "--dir", str(tmp_path), "--host", "0.0.0.0", "--no-serve"])

    assert exc.value.code == 1
    assert "loopback" in capsys.readouterr().err


def test_demo_mock_connector_responds():
    server, port = start_mock()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/tickets", timeout=5) as response:
            assert json.loads(response.read()) == {"tickets": []}
    finally:
        server.should_exit = True
