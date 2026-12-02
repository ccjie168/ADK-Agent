"""SLICE-268: the connector and credential panels register and disable entries."""

from __future__ import annotations

from pathlib import Path

_WEB = Path(__file__).resolve().parents[1] / "web"


def _read(*parts: str) -> str:
    return _WEB.joinpath(*parts).read_text(encoding="utf-8")


def test_connectors_view_registers_connector():
    src = _read("src", "views", "ConnectorsView.vue")

    assert 'apiFetch("/api/connectors"' in src or '"/api/connectors"' in src
    assert "connectors.manage" in src
    assert "path_prefixes" in src
    assert "base_url" in src


def test_connectors_view_disables_connector():
    src = _read("src", "views", "ConnectorsView.vue")

    assert "/disable" in src


def test_credentials_view_registers_credential():
    src = _read("src", "views", "CredentialsView.vue")

    assert '"/api/credentials"' in src
    assert "connectors.manage" in src
    assert "secret_ref" in src
    assert "credential_id" in src


def test_credentials_view_never_sends_secret_material():
    for view in ("CredentialsView.vue", "ConnectorsView.vue"):
        src = _read("src", "views", view)
        # The pages register references only; ciphertext and secret values are
        # server-side concerns and must never be collected here.
        for forbidden in ("wrapped_secret", "secret_key_id", "secret_version", 'type="password"'):
            assert forbidden not in src


def test_connectors_view_lists_builtin_examples():
    src = _read("src", "views", "ConnectorsView.vue")

    assert "/api/connector-examples" in src
    assert "/api/connectors/import-openapi" in src
    assert "dry_run" in src
    assert "示意，非厂商认证" in src
    assert "example.importable && canManage" in src
    assert 'v-else-if="!error"' in src
    assert "canManage && !error" in src


def test_connectors_view_keeps_mcp_examples_read_only():
    src = _read("src", "views", "ConnectorsView.vue")

    assert "example.kind === 'mcp'" in src
    assert "MCP 记录请按提示用 CLI 登记" in src
