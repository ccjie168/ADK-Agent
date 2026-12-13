"""Guard the read-only market compatibility matrix script (SLICE-400)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]


def _make_key(path: Path) -> str:
    key = Ed25519PrivateKey.generate()
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return (
        key.public_key()
        .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        .hex()
    )


@pytest.fixture(scope="module")
def catalog(tmp_path_factory) -> tuple[Path, Path]:
    root = tmp_path_factory.mktemp("market-matrix")
    catalog_key = root / "catalog.pem"
    publisher_key = root / "publisher.pem"
    trust = {
        "catalogs": {"official": {"catalog-1": _make_key(catalog_key)}},
        "publishers": {"market-1": _make_key(publisher_key)},
    }
    trust_path = root / "market-trust.json"
    trust_path.write_text(json.dumps(trust), encoding="utf-8")
    out = root / "catalog"
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/build_market.py"),
            "--source",
            str(ROOT / "market/sources"),
            "--out",
            str(out),
            "--catalog-id",
            "official",
            "--catalog-key",
            str(catalog_key),
            "--catalog-key-id",
            "catalog-1",
            "--publisher-key",
            str(publisher_key),
            "--key-id",
            "market-1",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return out, trust_path


def _run(catalog: Path, trust: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/market_matrix.py"),
            "--catalog",
            str(catalog),
            "--market-keys",
            str(trust),
            *extra,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_market_matrix_lists_catalog_entries(catalog):
    out, trust = catalog

    result = _run(out, trust, "--platform-version", "0.1.0")

    assert result.returncode == 0, result.stderr
    assert "connector.official.sap-material" in result.stdout
    assert "template.official.contract_review" in result.stdout
    assert "cli.official.kubectl" in result.stdout
    assert "matrix: 13 entries" in result.stdout


def test_market_matrix_marks_unsupported_platforms_and_fails_check(catalog):
    out, trust = catalog

    plain = _run(out, trust, "--platform-version", "0.3.0")
    checked = _run(out, trust, "--platform-version", "0.3.0", "--check")

    assert plain.returncode == 0, plain.stderr
    assert "no" in plain.stdout
    assert checked.returncode == 1
    assert "13 unsupported" in checked.stdout


def test_market_matrix_json_reports_counts(catalog):
    out, trust = catalog

    result = _run(out, trust, "--platform-version", "0.1.0", "--json")

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["platform_version"] == "0.1.0"
    assert payload["total"] == 13
    assert payload["supported"] == 13
    assert payload["unsupported"] == 0
    assert payload["revoked"] == 0
    assert {"id", "kind", "version", "platform", "supported", "requires"} <= set(payload["rows"][0])


def test_market_matrix_reports_cli_binary_requirements(catalog):
    out, trust = catalog

    result = _run(out, trust, "--platform-version", "0.1.0", "--json")

    payload = json.loads(result.stdout)
    row = next(item for item in payload["rows"] if item["kind"] == "cli")
    assert row["requires"]["os"] == ["linux", "darwin", "windows"]
    assert row["requires"]["binaries"] == [{"name": "kubectl", "version": ">=1.28,<2"}]


def test_market_matrix_rejects_unreadable_inputs(catalog, tmp_path):
    out, _ = catalog

    result = _run(out, tmp_path / "missing.json")

    assert result.returncode == 1
    assert "market matrix failed: market_unavailable" in result.stderr
