"""SLICE-332: every console API route goes through the authz matrix (ADR-0052)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent.console import build_console_app
from adk_agent.registry import FileAgentRegistry

ROOT = Path(__file__).resolve().parents[2]
AUTH = {"Authorization": "Bearer secret"}

# (method, path pattern, required capability or "authenticated").
MATRIX = [
    ("GET", r"/api/agents", "authenticated"),
    ("GET", r"/api/bindings", "ops.read"),
    ("GET", r"/api/approvals", "approvals.read"),
    ("GET", r"/api/approvals/history", "approvals.read"),
    ("POST", r"/api/approvals/\{[^}]+\}", "approvals.decide"),
    ("POST", r"/api/ask-ai", "authenticated"),
    ("GET", r"/api/audit", "audit.read"),
    ("POST", r"/api/chat", "chat.run"),
    ("POST", r"/api/chat/stream", "chat.run"),
    ("POST", r"/api/compose", "registry.compose"),
    ("POST", r"/api/compose/preview", "registry.publish"),
    ("GET", r"/api/compose/templates", "registry.publish"),
    ("GET", r"/api/connector-requests", "connectors.read"),
    ("POST", r"/api/connector-requests", "authenticated"),
    ("POST", r"/api/connector-requests/\{[^}]+\}/decide", "connectors.manage"),
    ("GET", r"/api/connector-examples", "connectors.read"),
    ("POST", r"/api/connectors/import-openapi", "connectors.manage"),
    ("GET", r"/api/connectors", "connectors.read"),
    ("GET", r"/api/connectors/mcp-config", "connectors.manage"),
    ("GET", r"/api/market/catalog", "connectors.read"),
    ("POST", r"/api/market/install", "connectors.manage"),
    ("POST", r"/api/connectors", "connectors.manage"),
    ("POST", r"/api/connectors/\{[^}]+\}/check", "connectors.manage"),
    ("POST", r"/api/connectors/\{[^}]+\}/disable", "connectors.manage"),
    ("GET", r"/api/credentials", "connectors.read"),
    ("POST", r"/api/credentials", "connectors.manage"),
    ("POST", r"/api/credentials/\{[^}]+\}/disable", "connectors.manage"),
    ("POST", r"/api/import/agent", "registry.publish"),
    ("POST", r"/api/import/bindings", "semantics.write"),
    ("POST", r"/api/import/terminology", "semantics.write"),
    ("GET", r"/api/live", "authenticated"),
    ("GET", r"/api/me", "authenticated"),
    ("GET", r"/api/model", "model.read"),
    ("GET", r"/api/model-config", "model.read"),
    ("PUT", r"/api/model-config", "model.write"),
    ("GET", r"/api/model-providers", "model.read"),
    ("PUT", r"/api/model-providers/\{[^}]+\}", "model.write"),
    ("PUT", r"/api/model-providers/\{[^}]+\}/key", "model.write"),
    ("DELETE", r"/api/model-providers/\{[^}]+\}/key", "model.write"),
    ("GET", r"/api/ops/killswitch", "ops.read"),
    ("POST", r"/api/ops/killswitch", "ops.status"),
    ("GET", r"/api/overview", "ops.read"),
    ("GET", r"/api/peers", "peers.read"),
    ("POST", r"/api/peers", "peers.manage"),
    ("POST", r"/api/peers/\{[^}]+\}/disable", "peers.manage"),
    ("POST", r"/api/peers/\{[^}]+\}/grants", "peers.manage"),
    ("GET", r"/api/policy", "policy.read"),
    ("PUT", r"/api/policy", "policy.update"),
    ("DELETE", r"/api/peers/\{[^}]+\}/grants/\{[^}]+\}", "peers.manage"),
    ("GET", r"/api/plans", "runs.read"),
    ("GET", r"/api/quota", "ops.read"),
    ("GET", r"/api/rag", "ops.read"),
    ("GET", r"/api/registry", "registry.read"),
    ("POST", r"/api/registry/load", "registry.load"),
    ("POST", r"/api/registry/unload", "registry.load"),
    ("GET", r"/api/registry/\{[^}]+\}/\{[^}]+\}/\{[^}]+\}/eval", "registry.read"),
    ("GET", r"/api/remote-agents", "peers.read"),
    ("POST", r"/api/remote-agents", "peers.manage"),
    ("POST", r"/api/remote-agents/\{[^}]+\}/disable", "peers.manage"),
    ("POST", r"/api/remote-agents/\{[^}]+\}/refresh", "peers.manage"),
    ("GET", r"/api/roles", "roles.read"),
    ("PUT", r"/api/roles/\{[^}]+\}", "roles.manage"),
    ("DELETE", r"/api/roles/\{[^}]+\}", "roles.manage"),
    ("GET", r"/api/runs", "runs.read"),
    ("POST", r"/api/routing/feedback", "chat.run"),
    ("GET", r"/api/routing/feedback", "semantics.write"),
    ("POST", r"/api/routing/suggestions/aggregate", "semantics.write"),
    ("GET", r"/api/routing/suggestions", "semantics.write"),
    ("POST", r"/api/routing/suggestions/\{[^}]+\}/decide", "semantics.write"),
    ("GET", r"/api/routing/config", "ops.read"),
    ("PUT", r"/api/routing/config", "semantics.write"),
    ("GET", r"/api/scenarios", "runs.read"),
    ("POST", r"/api/scenarios/\{[^}]+\}/connectors/\{[^}]+\}/provision", "registry.compose"),
    ("POST", r"/api/scenarios/\{[^}]+\}/instantiate", "registry.compose"),
    ("GET", r"/api/security", "ops.read"),
    ("GET", r"/api/semantics", "ops.read"),
    ("POST", r"/api/semantics/decide", "chat.run"),
    ("POST", r"/api/semantics/route", "authenticated"),
    ("GET", r"/api/sessions", "sessions.read"),
    ("GET", r"/api/tenants", "authenticated"),
    ("GET", r"/api/tool-grants", "grants.read"),
    ("POST", r"/api/tool-grants", "grants.request"),
    ("GET", r"/api/tool-grants/usage", "grants.read"),
    ("POST", r"/api/tool-grants/\{[^}]+\}/decide", "grants.decide"),
    ("GET", r"/api/tools", "tools.read"),
    ("GET", r"/api/traces/\{[^}]+\}", "runs.read"),
    ("GET", r"/api/users", "roles.read"),
    ("PUT", r"/api/users/\{[^}]+\}", "roles.manage"),
    ("DELETE", r"/api/users/\{[^}]+\}", "roles.manage"),
]

LOW_PRIVILEGE_DENIED = [
    "/api/roles",
    "/api/users",
    "/api/credentials",
    "/api/audit",
    "/api/connector-examples",
    "/api/connectors",
    "/api/market/catalog",
    "/api/registry",
    "/api/tools",
    "/api/security",
    "/api/tool-grants",
    "/api/model-config",
    "/api/ops/killswitch",
    "/api/policy",
]


def _agents() -> dict[str, LlmAgent]:
    return {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")}


def _app(roles: list[str], root: Path | None = None):
    registry = FileAgentRegistry(root / "registry") if root is not None else None
    policy_file = None
    if root is not None:
        policy = root / "policy.json"
        policy.write_text(json.dumps({"version": "1", "bindings": []}), encoding="utf-8")
        policy_file = str(policy)
    return build_console_app(
        _agents(),
        auth_token="secret",
        roles=roles,
        registry=registry,
        policy_file=policy_file,
    )


def _api_routes(app) -> list[tuple[str, str]]:
    routes = []
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/"):
            continue
        for method in sorted(getattr(route, "methods", set()) or set()):
            if method in {"GET", "POST", "PUT", "DELETE", "PATCH"}:
                routes.append((method, path))
    return routes


def _classified(method: str, path: str) -> bool:
    return any(
        rule_method == method and re.fullmatch(pattern, path) for rule_method, pattern, _ in MATRIX
    )


def test_every_api_route_is_classified(tmp_path):
    with TestClient(_app(["admin"], tmp_path)) as client:
        routes = _api_routes(client.app)

    assert routes
    missing = [(method, path) for method, path in routes if not _classified(method, path)]
    assert missing == []


def test_anonymous_is_rejected(tmp_path):
    with TestClient(_app(["admin"], tmp_path)) as client:
        routes = _api_routes(client.app)
        failures = []
        for method, path in routes:
            url = re.sub(r"\{[^}]+\}", "x", path)
            response = client.request(method, url)
            if response.status_code != 401:
                failures.append((method, url, response.status_code))

    assert failures == []


def test_low_privilege_cannot_read_admin_panels(tmp_path):
    with TestClient(_app(["requester"], tmp_path)) as client:
        for path in LOW_PRIVILEGE_DENIED:
            response = client.get(path, headers=AUTH)
            assert response.status_code == 403, path
            assert response.json() == {"error": "forbidden"}, path

        assert client.get("/api/me", headers=AUTH).status_code == 200
        assert client.get("/api/runs", headers=AUTH).status_code == 200


def test_cross_tenant_reads_are_forbidden(tmp_path):
    with TestClient(_app(["operator"], tmp_path)) as client:
        response = client.get("/api/registry?tenant=other", headers=AUTH)

    assert response.status_code == 403
    assert response.json() == {"error": "tenant_forbidden"}


def test_codeql_scans_typescript():
    workflow = (ROOT / ".github" / "workflows" / "codeql.yml").read_text(encoding="utf-8")

    assert "matrix:" in workflow
    assert "[python, javascript-typescript]" in workflow
    assert "languages: ${{ matrix.language }}" in workflow
    assert '"web/**"' in workflow


def test_ci_runs_npm_audit():
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")

    assert "frontend-audit:" in workflow
    assert "npm ci --prefix web --ignore-scripts" in workflow
    assert "npm audit --prefix web" in workflow
    assert "--audit-level=high" in workflow


if __name__ == "__main__":
    pytest.main([__file__])
