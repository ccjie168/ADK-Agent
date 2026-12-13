"""Guard the read-only market compatibility matrix script (SLICE-400)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from adk_agent.core.market import (
    MarketIndex,
    MarketRevocationEntry,
    MarketRevocations,
    revocation_digest,
)
from adk_agent.registry.signing import sign_digest

ROOT = Path(__file__).resolve().parents[1]
SOURCE_COUNT = len([item for item in (ROOT / "market/sources").iterdir() if item.is_dir()])


def _make_key(path: Path) -> Ed25519PrivateKey:
    key = Ed25519PrivateKey.generate()
    path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    return key


def _public_hex(key: Ed25519PrivateKey) -> str:
    return (
        key.public_key()
        .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        .hex()
    )


@pytest.fixture(scope="module")
def catalog(tmp_path_factory) -> tuple[Path, Path, Ed25519PrivateKey]:
    root = tmp_path_factory.mktemp("market-matrix")
    catalog_key = _make_key(root / "catalog.pem")
    publisher_key = _make_key(root / "publisher.pem")
    trust = {
        "catalogs": {"official": {"catalog-1": _public_hex(catalog_key)}},
        "publishers": {"market-1": _public_hex(publisher_key)},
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
            str(root / "catalog.pem"),
            "--catalog-key-id",
            "catalog-1",
            "--publisher-key",
            str(root / "publisher.pem"),
            "--key-id",
            "market-1",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    return out, trust_path, catalog_key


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


def _revoked_catalog(
    catalog: Path, catalog_key: Ed25519PrivateKey, package_digest: str | None
) -> Path:
    root = catalog.parent / f"revoked-{package_digest or 'nodigest'}"
    if root.exists():
        shutil.rmtree(root)
    shutil.copytree(catalog, root)
    index = MarketIndex.model_validate_json((root / "index.json").read_text("utf-8"))
    entry = next(item for item in index.entries if item.kind == "cli")
    now = datetime.now(timezone.utc)
    revocations = MarketRevocations(
        schema_version=1,
        catalog_id="official",
        generated_at=now,
        entries=[
            MarketRevocationEntry(
                id=entry.id,
                version=entry.version,
                package_digest=package_digest,
                revoked_at=now,
            )
        ],
        signature="0" * 128,
        key_id="catalog-1",
    )
    signed = revocations.model_copy(
        update={"signature": sign_digest(revocation_digest(revocations), catalog_key)}
    )
    (root / "revocations.json").write_text(signed.model_dump_json(), encoding="utf-8")
    return root


def test_market_matrix_lists_catalog_entries(catalog):
    out, trust, _ = catalog

    result = _run(out, trust, "--platform-version", "0.1.0")

    assert result.returncode == 0, result.stderr
    assert "connector.official.sap-material" in result.stdout
    assert "template.official.contract_review" in result.stdout
    assert "cli.official.kubectl" in result.stdout
    assert f"matrix: {SOURCE_COUNT} entries" in result.stdout


def test_market_matrix_marks_unsupported_platforms_and_fails_check(catalog):
    out, trust, _ = catalog

    plain = _run(out, trust, "--platform-version", "0.3.0")
    checked = _run(out, trust, "--platform-version", "0.3.0", "--check")

    assert plain.returncode == 0, plain.stderr
    assert re.search(r"^no\s+connector\.official\.sap-material", plain.stdout, re.M)
    assert checked.returncode == 1
    assert f"{SOURCE_COUNT} unsupported" in checked.stdout


def test_market_matrix_json_reports_counts(catalog):
    out, trust, _ = catalog

    result = _run(out, trust, "--platform-version", "0.1.0", "--json")

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["platform_version"] == "0.1.0"
    assert payload["total"] == SOURCE_COUNT
    assert payload["supported"] == SOURCE_COUNT
    assert payload["unsupported"] == 0
    assert payload["revoked"] == 0
    assert {"id", "kind", "version", "platform", "supported", "requires"} <= set(payload["rows"][0])


def test_market_matrix_reports_cli_binary_requirements(catalog):
    out, trust, _ = catalog

    result = _run(out, trust, "--platform-version", "0.1.0", "--json")

    payload = json.loads(result.stdout)
    row = next(item for item in payload["rows"] if item["kind"] == "cli")
    assert row["requires"]["os"] == ["linux", "darwin", "windows"]
    assert row["requires"]["binaries"] == [{"name": "kubectl", "version": ">=1.28,<2"}]


def test_market_matrix_filters_revoked_entries(catalog):
    out, trust, catalog_key = catalog
    index = MarketIndex.model_validate_json((out / "index.json").read_text("utf-8"))
    entry = next(item for item in index.entries if item.kind == "cli")
    revoked = _revoked_catalog(out, catalog_key, entry.package_digest)

    result = _run(revoked, trust, "--platform-version", "0.1.0", "--json")

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["total"] == SOURCE_COUNT - 1
    assert payload["revoked"] == 1
    assert all(row["id"] != entry.id for row in payload["rows"])


def test_market_matrix_rejects_a_revocation_digest_mismatch(catalog):
    out, trust, catalog_key = catalog
    revoked = _revoked_catalog(out, catalog_key, "0" * 64)

    result = _run(revoked, trust, "--platform-version", "0.1.0")

    assert result.returncode == 1
    assert "market matrix failed: market_mismatch" in result.stderr


def test_market_matrix_rejects_invalid_platform_versions(catalog):
    out, trust, _ = catalog

    for version in ("0.1", "1.2.3.4", "0.1.0.0"):
        result = _run(out, trust, "--platform-version", version)
        assert result.returncode == 1, version
        assert "market matrix failed: market_invalid" in result.stderr


def test_market_matrix_rejects_unreadable_inputs(catalog, tmp_path):
    out, trust, _ = catalog

    missing_trust = _run(out, tmp_path / "missing.json")
    missing_catalog = _run(tmp_path / "missing-catalog", trust)

    assert missing_trust.returncode == 1
    assert "market matrix failed: market_unavailable" in missing_trust.stderr
    assert missing_catalog.returncode == 1
    assert "market matrix failed: market_unavailable" in missing_catalog.stderr
