"""A loopback demo environment: seeded scenarios, mock systems, and a console.

ADR-0050 slice 2. Nothing here reaches a real external system: the mock APIs bind
to 127.0.0.1, the data lives under ``--dir``, and the console runs with the
loopback-only unauthenticated mode.
"""

from __future__ import annotations

import base64
import json
import os
import socket
import tempfile
import threading
import time
from collections.abc import AsyncGenerator, Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from google.genai import types

from .adapters.adk import BaseLlm, LlmRequest, LlmResponse

# The console principal defaults to tenant "local"; seed there so the Scenarios
# view shows the records as installed.
_DEMO_TENANT = "local"
_DEMO_SECRET = "demo-token"  # nosec B105  # pragma: allowlist secret
_DEMO_REPLY = "这是演示环境的模拟回复，不会调用任何外部模型。"
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

# A fixed past timestamp keeps `prepare` idempotent when a demo directory is reused.
_DEMO_REQUESTED_AT = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
_DEMO_APPROVALS = (
    (
        "demo-refund-4821",
        "support_triage",
        "issue-refund",
        "customer-4821",
        "订单 #4821 申请退款 268 元",
        "退款是写操作，需要人工确认。",
    ),
    (
        "demo-contract-risk-2091",
        "contract_reviewer",
        "publish-risk-summary",
        "legal-ops",
        "合同 CT-2091 风险摘要对外发布",
        "对外发布的结论需要法务确认。",
    ),
    (
        "demo-ticket-priority-7731",
        "support_triage",
        "update-ticket-priority",
        "ops-oncall",
        "把工单 #7731 升级为 P1",
        "修改外部工单系统需要人工确认。",
    ),
    (
        "demo-counterparty-notice-118",
        "contract_reviewer",
        "send-counterparty-notice",
        "legal-ops",
        "向对方发送合同修改通知",
        "对外沟通需要审批。",
    ),
)


class DemoLlm(BaseLlm):
    """A deterministic in-process model so the demo never leaves the machine."""

    model: str = "demo-offline"

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        del llm_request, stream
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=_DEMO_REPLY)]))


class DemoError(Exception):
    """The demo environment cannot be prepared."""


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _write_keys(root: Path) -> None:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    for name in ("publisher.pem", "builder.pem"):
        path = root / name
        if path.exists():
            continue
        key = Ed25519PrivateKey.generate()
        path.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )


def _ensure_kek(root: Path) -> None:
    """Use the KEK already in the demo dir, or create one and keep it there."""
    if os.environ.get("ADK_SECRET_KEKS") or os.environ.get("ADK_SECRET_KEKS_FILE"):
        return
    path = root / "kek.json"
    if path.is_file():
        os.environ["ADK_SECRET_KEKS"] = path.read_text(encoding="utf-8").strip()
        return
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    raw = Ed25519PrivateKey.generate().private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    ring = json.dumps({"active": "demo", "keys": {"demo": base64.b64encode(raw).decode("ascii")}})
    path.write_text(ring + "\n", encoding="utf-8")
    os.environ["ADK_SECRET_KEKS"] = ring


def _seed_approvals(root: Path) -> None:
    from .approvals import FileApprovalInbox
    from .core import AgentRef, ApprovalRequest, Principal

    inbox = FileApprovalInbox(root / "approvals")
    for request_id, agent_id, step_id, subject, text, reason in _DEMO_APPROVALS:
        inbox.submit(
            ApprovalRequest(
                request_id=request_id,
                run_id=f"run-{request_id}",
                trace_id=f"trace-{request_id}",
                step_id=step_id,
                agent_ref=AgentRef(id=agent_id, version="1.0.0", digest="demo"),
                principal=Principal(tenant=_DEMO_TENANT, subject=subject, kind="human"),
                input=text,
                reason=reason,
                requested_at=_DEMO_REQUESTED_AT,
            )
        )


def _mock_app() -> Any:
    from fastapi import FastAPI

    app = FastAPI(title="adk-agent demo mock")
    tickets: list[dict[str, Any]] = []
    contracts: list[dict[str, Any]] = []

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/tickets")
    async def list_tickets() -> dict[str, Any]:
        return {"tickets": tickets}

    @app.post("/tickets")
    async def create_ticket(body: dict[str, Any] | None = None) -> dict[str, Any]:
        ticket = {"id": f"t-{len(tickets) + 1}", **(body or {})}
        tickets.append(ticket)
        return ticket

    @app.get("/contracts")
    async def list_contracts() -> dict[str, Any]:
        return {"contracts": contracts}

    @app.post("/contracts")
    async def create_contract(body: dict[str, Any] | None = None) -> dict[str, Any]:
        contract = {"id": f"c-{len(contracts) + 1}", **(body or {})}
        contracts.append(contract)
        return contract

    return app


def start_mock(port: int | None = None) -> tuple[Any, int]:
    """Start the in-process mock external system; returns (server, port)."""
    import uvicorn

    chosen = port or _free_port()
    server = uvicorn.Server(
        uvicorn.Config(_mock_app(), host="127.0.0.1", port=chosen, log_level="warning")
    )
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(200):
        if getattr(server, "started", False):
            break
        time.sleep(0.05)
    return server, chosen


def _template_source() -> Path:
    """The built-in templates: packaged data first, then a source checkout."""
    candidates = (
        Path(__file__).resolve().parent / "scenario_templates",
        Path(__file__).resolve().parents[2] / "templates" / "scenarios",
        Path.cwd() / "templates" / "scenarios",
    )
    for candidate in candidates:
        if (candidate / "support-ticket.json").is_file():
            return candidate
    raise DemoError("demo templates were not found; reinstall the package")


def _demo_templates(root: Path, mock_port: int) -> Path:
    """Copy the built-in templates with every connector pointed at the mock."""
    templates = root / "templates"
    templates.mkdir(parents=True, exist_ok=True)
    repo_templates = _template_source()
    for name in ("support-ticket", "contract-review"):
        data = json.loads((repo_templates / f"{name}.json").read_text(encoding="utf-8"))
        for connector in data["connectors"]:
            connector["base_url"] = f"http://127.0.0.1:{mock_port}"
            connector["auth_ref"] = f"secret://local/{connector['connector_id']}-token"
            connector.pop("openapi_spec", None)
        (templates / f"{name}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return templates


async def prepare(root: Path, *, mock_port: int) -> dict[str, Any]:
    """Seed the demo tenant: keys, scenarios, credentials, enabled connectors."""
    from .audit import JsonlAuditSink
    from .core.credentials import CredentialBinding, parse_credential_ref
    from .registry import (
        FileAgentLifecycleStore,
        FileAgentRegistry,
        FileArtifactStore,
        FileConnectorStore,
        FileCredentialStore,
        FileScenarioStore,
    )
    from .registry.signing import load_private_key
    from .registry.terminology import FileConceptSchemeStore
    from .scenarios import instantiate, load_template
    from .secretstore import credential_aad, load_key_backend

    root.mkdir(parents=True, exist_ok=True)
    _ensure_kek(root)
    _write_keys(root)
    templates = _demo_templates(root, mock_port)
    private_key = load_private_key(root / "publisher.pem")
    builder_key = load_private_key(root / "builder.pem")
    registry = FileAgentRegistry(root / "registry")
    connectors = FileConnectorStore(root / "connectors")
    credentials = FileCredentialStore(root / "credentials")
    terminology = FileConceptSchemeStore(root / "terminology")
    scenarios = FileScenarioStore(root / "scenarios")
    lifecycle = FileAgentLifecycleStore(root / "lifecycle")
    backend = load_key_backend()
    if backend is None:
        raise DemoError("no key backend")
    installed = []
    for name in ("support-ticket", "contract-review"):
        template = load_template(templates, name)
        record = await instantiate(
            template,
            tenant=_DEMO_TENANT,
            registry=registry,
            artifact_store=FileArtifactStore(root / "artifacts"),
            connectors=connectors,
            terminology=terminology,
            scenario_store=scenarios,
            private_key=private_key,
            key_id="demo-publisher",
            builder_key=builder_key,
            builder_key_id="demo-builder",
            lifecycle=lifecycle,
            templates_dir=templates,
            audit=JsonlAuditSink(root / "audit.jsonl"),
        )
        installed.append(record.template_id)
        for connector in template.connectors:
            declared = connector.auth_ref
            if declared is None:
                raise DemoError(f"connector {connector.connector_id} has no credential reference")
            ref_tenant, ref_name = parse_credential_ref(declared)
            if await credentials.get(ref_tenant, ref_name) is None:
                await credentials.add(
                    CredentialBinding(
                        credential_id=ref_name,
                        tenant=ref_tenant,
                        secret_ref=declared,
                        description="demo",
                        created_by="demo",
                        created_at=datetime.now(timezone.utc),
                        wrapped_secret=backend.wrap(
                            _DEMO_SECRET.encode("utf-8"), credential_aad(ref_tenant, ref_name)
                        ),
                        secret_key_id=backend.current_key_id(),
                        secret_version=1,
                    )
                )
            await connectors.enable(connector.connector_id, auth_ref=declared, by="demo")
    _seed_approvals(root)
    return {
        "dir": str(root),
        "templates": str(templates),
        "tenant": _DEMO_TENANT,
        "scenarios": installed,
        "approvals": len(_DEMO_APPROVALS),
    }


def demo_agents() -> dict[str, Any]:
    from .adapters.adk import LlmAgent

    return {
        "support_triage": LlmAgent(
            name="support_triage",
            model=DemoLlm(),
            instruction="你是客服工单分诊助手。",
        ),
        "contract_reviewer": LlmAgent(
            name="contract_reviewer",
            model=DemoLlm(),
            instruction="你是合同审阅助手。",
        ),
    }


def summary(root: Path, port: int, host: str = "127.0.0.1") -> dict[str, Any]:
    shown = f"[{host}]" if ":" in host else host
    return {
        "dir": str(root),
        "url": f"http://{shown}:{port}/",
        "steps": [
            "打开上面的地址，登录框里填 demo-token",
            "进入「场景」点「开始使用」：场景与演示密钥都已备好",
            "点「开始对话」试运行；审批与记录在「审批」「查看记录」里",
        ],
    }


def run_demo(
    *,
    root: str | None,
    port: int,
    serve: bool,
    host: str = "127.0.0.1",
    announce: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    if host not in LOOPBACK_HOSTS:
        raise DemoError("the demo only binds to a loopback address")
    base = Path(root) if root else Path(tempfile.mkdtemp(prefix="adk-demo-"))
    server, mock_port = start_mock()
    try:
        import asyncio

        asyncio.run(prepare(base, mock_port=mock_port))
        info = summary(base, port, host)
        if announce is not None:
            announce(info)
        if not serve:
            return info
        from .approvals import FileApprovalInbox
        from .audit import FileAuditQuery, JsonlAuditSink
        from .console import run_console
        from .registry import (
            FileAgentLifecycleStore,
            FileAgentRegistry,
            FileArtifactStore,
            FileConnectorStore,
            FileCredentialStore,
            FileScenarioStore,
        )
        from .registry.signing import load_private_key
        from .registry.terminology import FileConceptSchemeStore

        run_console(
            demo_agents(),
            host=host,
            port=port,
            auth_token=None,
            allow_unauthenticated=True,
            roles=["admin"],
            registry=FileAgentRegistry(base / "registry"),
            artifact_store=FileArtifactStore(base / "artifacts"),
            connectors=FileConnectorStore(base / "connectors"),
            credentials=FileCredentialStore(base / "credentials"),
            terminology=FileConceptSchemeStore(base / "terminology"),
            lifecycle=FileAgentLifecycleStore(base / "lifecycle"),
            scenarios=FileScenarioStore(base / "scenarios"),
            scenario_templates=str(base / "templates"),
            audit_sink=JsonlAuditSink(base / "audit.jsonl"),
            audit_query=FileAuditQuery(base / "audit.jsonl"),
            approvals=FileApprovalInbox(base / "approvals"),
            ui="vue",
            compose_key=load_private_key(base / "publisher.pem"),
            compose_key_id="demo-publisher",
            compose_builder_key=load_private_key(base / "builder.pem"),
            compose_builder_key_id="demo-builder",
        )
        return info
    finally:
        server.should_exit = True


__all__ = ["DemoError", "demo_agents", "prepare", "run_demo", "start_mock", "summary"]
