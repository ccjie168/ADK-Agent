"""SLICE-327: the loopback demo environment (ADR-0050 slice 2)."""

from __future__ import annotations

import asyncio
import json
import os
import urllib.request
from pathlib import Path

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
    assert len(info["steps"]) == 3
    assert "开始使用" in "".join(info["steps"])
    assert "demo-token" in "".join(info["steps"])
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
    assert spec.auth_ref == "secret://local/ticket-system-token"  # pragma: allowlist secret
    binding = asyncio.run(
        FileCredentialStore(root / "credentials").get("local", "ticket-system-token")
    )
    assert binding is not None
    assert binding.secret_ref == "secret://local/ticket-system-token"  # pragma: allowlist secret
    assert (root / "kek.json").is_file()
    audit = (root / "audit.jsonl").read_text(encoding="utf-8")
    assert audit.count("scenario.instantiated") == 2


def test_demo_agents_stay_local(monkeypatch):
    from google.adk.runners import Runner
    from google.adk.sessions import InMemorySessionService
    from google.genai import types

    from adk_agent.demo import DemoLlm, demo_agents

    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    agents = demo_agents()
    assert all(isinstance(agent.model, DemoLlm) for agent in agents.values())

    async def chat():
        sessions = InMemorySessionService()
        session = await sessions.create_session(app_name="demo", user_id="u")
        runner = Runner(app_name="demo", agent=agents["support_triage"], session_service=sessions)
        message = types.Content(role="user", parts=[types.Part(text="客户要退款")])
        texts = []
        async for event in runner.run_async(
            user_id="u", session_id=session.id, new_message=message
        ):
            for part in event.content.parts if event.content else []:
                if part.text:
                    texts.append(part.text)
        return texts

    assert any("不会调用任何外部模型" in text for text in asyncio.run(chat()))


def test_demo_templates_are_packaged():
    root = Path(__file__).resolve().parents[1]

    assert "adk_agent/scenario_templates" in (root / "pyproject.toml").read_text(encoding="utf-8")
    assert "COPY templates ./templates" in (root / "Dockerfile").read_text(encoding="utf-8")
    assert (root / "templates" / "scenarios" / "support-ticket.json").is_file()


def test_demo_console_lists_installed_scenarios(tmp_path, no_kek):
    from fastapi.testclient import TestClient

    from adk_agent.audit import FileAuditQuery, JsonlAuditSink
    from adk_agent.console import build_console_app
    from adk_agent.demo import demo_agents
    from adk_agent.registry import (
        FileAgentLifecycleStore,
        FileAgentRegistry,
        FileArtifactStore,
        FileConnectorStore,
        FileCredentialStore,
        FileScenarioStore,
    )
    from adk_agent.registry.terminology import FileConceptSchemeStore

    root = tmp_path / "demo"
    server, port = start_mock()
    try:
        asyncio.run(prepare(root, mock_port=port))
    finally:
        server.should_exit = True

    app = build_console_app(
        demo_agents(),
        auth_token="secret",  # pragma: allowlist secret
        roles=["admin"],
        registry=FileAgentRegistry(root / "registry"),
        artifact_store=FileArtifactStore(root / "artifacts"),
        connectors=FileConnectorStore(root / "connectors"),
        credentials=FileCredentialStore(root / "credentials"),
        terminology=FileConceptSchemeStore(root / "terminology"),
        lifecycle=FileAgentLifecycleStore(root / "lifecycle"),
        scenarios=FileScenarioStore(root / "scenarios"),
        scenario_templates=str(root / "templates"),
        audit_sink=JsonlAuditSink(root / "audit.jsonl"),
        audit_query=FileAuditQuery(root / "audit.jsonl"),
    )
    headers = {"Authorization": "Bearer secret"}  # pragma: allowlist secret
    with TestClient(app) as client:
        payload = client.get("/api/scenarios", headers=headers).json()
        events = client.get("/api/audit?limit=100", headers=headers).json()

    items = {item["id"]: item for item in payload["scenarios"]}
    assert set(items) == {"support-ticket", "contract-review"}
    assert all(item["instantiated_at"] for item in items.values())
    assert all(
        connector["state"] == "ready" for item in items.values() for connector in item["connectors"]
    )
    assert any(event["action"] == "scenario.instantiated" for event in events)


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


def test_demo_seeds_four_pending_approvals(tmp_path, no_kek):
    from adk_agent.approvals import FileApprovalInbox

    root = tmp_path / "demo"
    server, port = start_mock()
    try:
        seeded = asyncio.run(prepare(root, mock_port=port))
    finally:
        server.should_exit = True

    pending = FileApprovalInbox(root / "approvals").pending()
    assert seeded["approvals"] == 4
    assert len(pending) == 4
    assert {request.step_id for request in pending} == {
        "issue-refund",
        "publish-risk-summary",
        "update-ticket-priority",
        "send-counterparty-notice",
    }
    assert all(request.principal.tenant == "local" for request in pending)
    assert all(request.principal.kind == "human" for request in pending)
    assert all(request.expires_at is None for request in pending)

    asyncio.run(prepare(root, mock_port=port))
    again = FileApprovalInbox(root / "approvals").pending()
    assert len(again) == 4
    assert {request.requested_at for request in again} == {
        request.requested_at for request in pending
    }
