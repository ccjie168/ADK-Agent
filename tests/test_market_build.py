"""SLICE-376b: signing build script and first-party market sources."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from adk_agent.registry.market import (
    MarketTrust,
    fetch_market_package,
    verify_market_index,
)

ROOT = Path(__file__).resolve().parents[1]
OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "sap", "version": "1"},
    "servers": [{"url": "https://sap.example.com"}],
    "paths": {"/items": {"get": {"operationId": "listItems"}}},
}


def _keypair(tmp_path: Path, name: str):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    path = tmp_path / f"{name}.pem"
    path.write_bytes(pem)
    return key, path


def _source(tmp_path: Path, spec: dict) -> Path:
    root = tmp_path / "sources"
    directory = root / "sap"
    directory.mkdir(parents=True)
    market = {
        "schema_version": 1,
        "id": "connector.official.sap",
        "kind": "connector",
        "version": "1.0.0",
        "owner": "ADK First Party",
        "description": "SAP read-only",
        "license": "Apache-2.0",
        "platform": {"min": "0.1.0", "max": "0.2.0"},
        "permissions": {"read_only": True, "network_hosts": [], "secrets": []},
        "data_classes": ["internal"],
        "risk_level": "L2",
        "assets": [{"path": "openapi.json", "type": "openapi"}],
    }
    (directory / "market.json").write_text(json.dumps(market), encoding="utf-8")
    (directory / "openapi.json").write_text(json.dumps(spec), encoding="utf-8")
    return root


def _build(
    source: Path,
    out: Path,
    catalog_key: Path,
    publisher_key: Path,
    *extra: str,
) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/build_market.py"),
            "--source",
            str(source),
            "--out",
            str(out),
            "--catalog-key",
            str(catalog_key),
            "--publisher-key",
            str(publisher_key),
            *extra,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def _trust(tmp_path: Path, catalog_key, publisher_key) -> MarketTrust:
    return MarketTrust.from_json(
        json.dumps(
            {
                "catalogs": {
                    "official": {"catalog-1": catalog_key.public_key().public_bytes_raw().hex()}
                },
                "publishers": {"market-1": publisher_key.public_key().public_bytes_raw().hex()},
            }
        )
    )


def test_market_build_script_builds_a_verifiable_catalog(tmp_path):
    catalog_key, catalog_pem = _keypair(tmp_path, "catalog")
    publisher_key, publisher_pem = _keypair(tmp_path, "publisher")
    source = _source(tmp_path, OPENAPI)
    out = tmp_path / "dist"

    result = _build(source, out, catalog_pem, publisher_pem)

    assert result.returncode == 0, result.stderr
    trust = _trust(tmp_path, catalog_key, publisher_key)
    catalog = verify_market_index(out, trust)
    assert [entry.id for entry in catalog.index.entries] == ["connector.official.sap"]
    loaded = fetch_market_package(catalog, catalog.index.entries[0], trust)
    assert loaded.package.id == "connector.official.sap"


def test_market_build_script_rejects_an_invalid_package(tmp_path):
    catalog_key, catalog_pem = _keypair(tmp_path, "catalog")
    _, publisher_pem = _keypair(tmp_path, "publisher")
    spec = json.loads(json.dumps(OPENAPI))
    spec["paths"]["/items"]["post"] = {"operationId": "createItem"}
    source = _source(tmp_path, spec)

    result = _build(source, tmp_path / "dist", catalog_pem, publisher_pem)

    assert result.returncode == 1
    assert "market_invalid" in result.stderr


def test_builtin_market_sources_build_and_verify(tmp_path):
    catalog_key, catalog_pem = _keypair(tmp_path, "catalog")
    publisher_key, publisher_pem = _keypair(tmp_path, "publisher")
    out = tmp_path / "dist"

    result = _build(ROOT / "market/sources", out, catalog_pem, publisher_pem)

    assert result.returncode == 0, result.stderr
    trust = _trust(tmp_path, catalog_key, publisher_key)
    catalog = verify_market_index(out, trust)
    sources = [path for path in (ROOT / "market/sources").iterdir() if path.is_dir()]
    assert len(catalog.index.entries) == len(sources)
    for entry in catalog.index.entries:
        fetch_market_package(catalog, entry, trust)


def test_builtin_market_sources_include_a_cli_package(tmp_path):
    catalog_key, catalog_pem = _keypair(tmp_path, "catalog")
    publisher_key, publisher_pem = _keypair(tmp_path, "publisher")
    out = tmp_path / "dist"

    result = _build(ROOT / "market/sources", out, catalog_pem, publisher_pem)

    assert result.returncode == 0, result.stderr
    trust = _trust(tmp_path, catalog_key, publisher_key)
    catalog = verify_market_index(out, trust)
    cli_entries = [entry for entry in catalog.index.entries if entry.kind == "cli"]
    assert [entry.id for entry in cli_entries] == ["cli.official.kubectl"]
    loaded = fetch_market_package(catalog, cli_entries[0], trust)
    assert loaded.package.risk_level == "L2"
    assert loaded.package.permissions.read_only is True
    assert {asset.type for asset in loaded.package.assets} == {"cli"}


def test_market_build_script_rejects_an_escaping_asset_path(tmp_path):
    catalog_key, catalog_pem = _keypair(tmp_path, "catalog")
    _, publisher_pem = _keypair(tmp_path, "publisher")
    source = _source(tmp_path, OPENAPI)
    market = json.loads((source / "sap/market.json").read_text(encoding="utf-8"))
    market["assets"] = [{"path": "../outside.json", "type": "openapi"}]
    (source / "sap/market.json").write_text(json.dumps(market), encoding="utf-8")

    result = _build(source, tmp_path / "dist", catalog_pem, publisher_pem)

    assert result.returncode == 1
    assert "market_unsafe" in result.stderr


def test_market_build_script_reports_a_bad_key(tmp_path):
    _, catalog_pem = _keypair(tmp_path, "catalog")
    bad = tmp_path / "bad.pem"
    bad.write_text("not a key", encoding="utf-8")
    source = _source(tmp_path, OPENAPI)

    result = _build(source, tmp_path / "dist", catalog_pem, bad)

    assert result.returncode == 1
    assert "market_unavailable" in result.stderr
    assert "Traceback" not in result.stderr


def test_market_build_script_requires_force_to_replace_output(tmp_path):
    _, catalog_pem = _keypair(tmp_path, "catalog")
    _, publisher_pem = _keypair(tmp_path, "publisher")
    source = _source(tmp_path, OPENAPI)
    out = tmp_path / "dist"
    assert _build(source, out, catalog_pem, publisher_pem).returncode == 0

    result = _build(source, out, catalog_pem, publisher_pem)

    assert result.returncode == 1
    assert "market_invalid" in result.stderr


def test_market_build_script_rejects_a_symlinked_source_package(tmp_path):
    import os

    if os.name != "posix":
        import pytest

        pytest.skip("symlink creation requires POSIX privileges")
    _, catalog_pem = _keypair(tmp_path, "catalog")
    _, publisher_pem = _keypair(tmp_path, "publisher")
    source = tmp_path / "sources"
    source.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    os.symlink(outside, source / "linked")

    result = _build(source, tmp_path / "dist", catalog_pem, publisher_pem)

    assert result.returncode == 1
    assert "market_unsafe" in result.stderr


def test_market_build_script_replaces_output_with_force(tmp_path):
    catalog_key, catalog_pem = _keypair(tmp_path, "catalog")
    publisher_key, publisher_pem = _keypair(tmp_path, "publisher")
    source = _source(tmp_path, OPENAPI)
    out = tmp_path / "dist"
    assert _build(source, out, catalog_pem, publisher_pem).returncode == 0

    result = _build(source, out, catalog_pem, publisher_pem, "--force")

    assert result.returncode == 0, result.stderr
    catalog = verify_market_index(out, _trust(tmp_path, catalog_key, publisher_key))
    assert len(catalog.index.entries) == 1


def test_market_build_script_rejects_output_inside_source(tmp_path):
    _, catalog_pem = _keypair(tmp_path, "catalog")
    _, publisher_pem = _keypair(tmp_path, "publisher")
    source = _source(tmp_path, OPENAPI)
    out = source / "dist"

    result = _build(source, out, catalog_pem, publisher_pem)

    assert result.returncode == 1
    assert "market_invalid" in result.stderr
    assert (source / "sap/market.json").exists()


def test_market_build_script_rejects_a_symlinked_manifest(tmp_path):
    import os

    if os.name != "posix":
        import pytest

        pytest.skip("symlink creation requires POSIX privileges")
    _, catalog_pem = _keypair(tmp_path, "catalog")
    _, publisher_pem = _keypair(tmp_path, "publisher")
    source = _source(tmp_path, OPENAPI)
    manifest = source / "sap/market.json"
    outside = tmp_path / "outside.json"
    manifest.replace(outside)
    os.symlink(outside, manifest)

    result = _build(source, tmp_path / "dist", catalog_pem, publisher_pem)

    assert result.returncode == 1
    assert "market_unsafe" in result.stderr


def test_market_build_script_reports_invalid_json(tmp_path):
    _, catalog_pem = _keypair(tmp_path, "catalog")
    _, publisher_pem = _keypair(tmp_path, "publisher")
    source = _source(tmp_path, OPENAPI)
    (source / "sap/market.json").write_text("{", encoding="utf-8")

    result = _build(source, tmp_path / "dist", catalog_pem, publisher_pem)

    assert result.returncode == 1
    assert "market_invalid" in result.stderr
    assert "Traceback" not in result.stderr


def test_market_build_script_rejects_output_above_source(tmp_path):
    _, catalog_pem = _keypair(tmp_path, "catalog")
    _, publisher_pem = _keypair(tmp_path, "publisher")
    source = _source(tmp_path, OPENAPI)

    result = _build(source, tmp_path, catalog_pem, publisher_pem, "--force")

    assert result.returncode == 1
    assert "market_invalid" in result.stderr
    assert (source / "sap/market.json").exists()


def test_failed_force_build_keeps_the_previous_output(tmp_path):
    catalog_key, catalog_pem = _keypair(tmp_path, "catalog")
    publisher_key, publisher_pem = _keypair(tmp_path, "publisher")
    source = _source(tmp_path, OPENAPI)
    out = tmp_path / "dist"
    assert _build(source, out, catalog_pem, publisher_pem).returncode == 0
    (source / "sap/openapi.json").write_text("not json", encoding="utf-8")

    result = _build(source, out, catalog_pem, publisher_pem, "--force")

    assert result.returncode == 1
    catalog = verify_market_index(out, _trust(tmp_path, catalog_key, publisher_key))
    assert len(catalog.index.entries) == 1


def _load_builder():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "build_market_script", ROOT / "scripts/build_market.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_market_build_script_does_not_delete_a_decoy_staging_path(tmp_path, monkeypatch):
    builder = _load_builder()
    _, catalog_pem = _keypair(tmp_path, "catalog")
    _, publisher_pem = _keypair(tmp_path, "publisher")
    source = _source(tmp_path, OPENAPI)
    out = tmp_path / "dist"
    decoy = tmp_path / "dist.tmp-4242"
    decoy.mkdir()
    (decoy / "keep.txt").write_text("keep", encoding="utf-8")
    monkeypatch.setattr(builder.os, "getpid", lambda: 4242)

    result = builder.main(
        [
            "--source",
            str(source),
            "--out",
            str(out),
            "--catalog-key",
            str(catalog_pem),
            "--publisher-key",
            str(publisher_pem),
        ]
    )

    assert result == 0
    assert (decoy / "keep.txt").exists()
