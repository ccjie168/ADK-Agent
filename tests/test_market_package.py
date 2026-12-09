"""SLICE-374: market package model, tree digest, trust keys and verify."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from adk_agent import cli
from adk_agent.core.market import (
    MAX_MEMBER_BYTES,
    MarketAsset,
    MarketPackage,
    MarketPermissions,
    MarketPlatform,
    package_tree_digest,
    safe_market_path,
)
from adk_agent.registry import market as market_module
from adk_agent.registry.market import (
    MarketError,
    MarketTrust,
    load_market_package,
    verify_market_package,
)
from adk_agent.registry.signing import sign_digest

OPENAPI = (
    b'{"openapi": "3.0.0", "info": {"title": "sap", "version": "1"}, '
    b'"servers": [{"url": "https://sap.example.com"}], '
    b'"paths": {"/items": {"get": {"operationId": "listItems"}}}}'
)


def _keypair():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.generate()


def _public_hex(key) -> str:
    return key.public_key().public_bytes_raw().hex()


def _trust(tmp_path: Path, key, *, key_id: str = "market-1") -> Path:
    path = tmp_path / "market-keys.json"
    path.write_text(
        json.dumps(
            {
                "catalogs": {"official": {}},
                "publishers": {key_id: _public_hex(key)},
            }
        ),
        encoding="utf-8",
    )
    return path


def _market(
    *,
    kind: str = "connector",
    package_id: str = "connector.sap.material",
    version: str = "1.0.0",
    platform: dict | None = None,
    read_only: bool = True,
) -> dict:
    return {
        "schema_version": 1,
        "id": package_id,
        "kind": kind,
        "version": version,
        "owner": "ADK First Party",
        "description": "SAP material master read-only connector",
        "license": "Apache-2.0",
        "platform": platform or {"min": "0.1.0", "max": "0.2.0"},
        "permissions": {"read_only": read_only, "network_hosts": [], "secrets": []},
        "data_classes": ["internal"],
        "risk_level": "L2",
        "assets": [],
    }


def _write_package(
    tmp_path: Path,
    key,
    *,
    name: str = "pkg",
    kind: str = "connector",
    package_id: str = "connector.sap.material",
    platform: dict | None = None,
    files: dict[str, bytes] | None = None,
) -> Path:
    root = tmp_path / name
    root.mkdir()
    files = files or {"openapi.json": OPENAPI}
    market = _market(kind=kind, package_id=package_id, platform=platform)
    market["assets"] = [
        {
            "path": path,
            "type": "openapi",
            "digest": hashlib.sha256(data).hexdigest(),
        }
        for path, data in files.items()
    ]
    market["key_id"] = "market-1"
    market["signature"] = "0" * 128
    market["created_at"] = datetime(2026, 12, 7, tzinfo=timezone.utc).isoformat()
    members = {path: data for path, data in files.items()}
    members["market.json"] = json.dumps(market).encode("utf-8")
    digest = package_tree_digest(members)
    market["signature"] = sign_digest(digest, key)
    for path, data in files.items():
        (root / path).write_bytes(data)
    (root / "market.json").write_text(json.dumps(market), encoding="utf-8")
    return root


def _zip_dir(source: Path, target: Path, *, wrapper: str | None = None) -> Path:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if not path.is_file():
                continue
            name = path.relative_to(source).as_posix()
            if wrapper:
                name = f"{wrapper}/{name}"
            archive.write(path, name)
    return target


def _mark_encrypted(archive: Path) -> None:
    data = bytearray(archive.read_bytes())
    for signature, flag_offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        position = 0
        while True:
            position = data.find(signature, position)
            if position < 0:
                break
            flags = int.from_bytes(
                data[position + flag_offset : position + flag_offset + 2], "little"
            )
            data[position + flag_offset : position + flag_offset + 2] = (flags | 1).to_bytes(
                2, "little"
            )
            position += 4
    archive.write_bytes(data)


def _flip_member_byte(archive: Path, name: str, *, offset: int) -> None:
    with zipfile.ZipFile(archive) as source:
        info = source.getinfo(name)
    data = bytearray(archive.read_bytes())
    start = info.header_offset + 30
    start += int.from_bytes(data[info.header_offset + 26 : info.header_offset + 28], "little")
    start += int.from_bytes(data[info.header_offset + 28 : info.header_offset + 30], "little")
    data[start + offset] ^= 0xFF
    archive.write_bytes(data)


def test_market_package_accepts_a_valid_directory(tmp_path):
    key = _keypair()
    root = _write_package(tmp_path, key)
    verified = verify_market_package(root, MarketTrust.from_json(_trust(tmp_path, key).read_text()))

    assert verified.package.id == "connector.sap.material"
    assert len(verified.package_digest) == 64
    assert verified.package.key_id == "market-1"


def test_market_package_accepts_a_zip_with_a_wrapper_directory(tmp_path):
    key = _keypair()
    root = _write_package(tmp_path, key)
    archive = _zip_dir(root, tmp_path / "pkg.zip", wrapper="pkg")

    verified = verify_market_package(
        archive, MarketTrust.from_json(_trust(tmp_path, key).read_text())
    )

    assert verified.package.id == "connector.sap.material"


def test_package_tree_digest_is_stable_across_dir_and_zip(tmp_path):
    key = _keypair()
    root = _write_package(tmp_path, key)
    archive = _zip_dir(root, tmp_path / "pkg.zip")

    from_dir = load_market_package(root)
    from_zip = load_market_package(archive)

    assert from_dir.package_digest == from_zip.package_digest
    assert from_dir.package_digest != "0" * 64
    changed = {path: path_data for path, path_data in from_dir.files.items()}
    changed["openapi.json"] += b" "
    assert package_tree_digest(changed) != from_dir.package_digest


def test_market_verify_rejects_a_tampered_asset(tmp_path):
    key = _keypair()
    root = _write_package(tmp_path, key)
    (root / "openapi.json").write_bytes(b'{"openapi": "3.0.0", "tampered": true}')

    with pytest.raises(MarketError) as exc:
        verify_market_package(root, MarketTrust.from_json(_trust(tmp_path, key).read_text()))

    assert exc.value.code == "market_mismatch"


def test_market_verify_rejects_an_undeclared_member(tmp_path):
    key = _keypair()
    root = _write_package(tmp_path, key)
    (root / "extra.txt").write_text("not declared", encoding="utf-8")

    with pytest.raises(MarketError) as exc:
        verify_market_package(root, MarketTrust.from_json(_trust(tmp_path, key).read_text()))

    assert exc.value.code == "market_mismatch"


def test_market_verify_rejects_duplicate_and_case_colliding_members(tmp_path):
    key = _keypair()
    root = _write_package(tmp_path, key)
    archive = _zip_dir(root, tmp_path / "pkg.zip")
    trust = MarketTrust.from_json(_trust(tmp_path, key).read_text())

    with zipfile.ZipFile(archive, "a") as extra:
        extra.writestr("openapi.json", OPENAPI)
    with pytest.raises(MarketError) as duplicate:
        verify_market_package(archive, trust)
    assert duplicate.value.code == "market_mismatch"
    assert "duplicate or case-colliding" in str(duplicate.value)

    archive = _zip_dir(root, tmp_path / "pkg2.zip")
    with zipfile.ZipFile(archive, "a") as extra:
        extra.writestr("OpenAPI.json", OPENAPI)
    with pytest.raises(MarketError) as colliding:
        verify_market_package(archive, trust)
    assert colliding.value.code == "market_mismatch"
    assert "duplicate or case-colliding" in str(colliding.value)


def test_market_path_rejects_parent_and_absolute():
    for name in ("", ".", "..", "a/../b", "a/./b", "/etc/passwd", "C:/x", "C:x", "a//b", "a\\b"):
        with pytest.raises(MarketError) as exc:
            safe_market_path(name)
        assert exc.value.code == "market_unsafe"


def test_market_path_rejects_windows_hazards():
    for name in ("a.txt:hidden", "CON", "con.txt", "AUX.tar.gz", "com1", "x.", "x ", "a\x01b"):
        with pytest.raises(MarketError) as exc:
            safe_market_path(name)
        assert exc.value.code == "market_unsafe"

    assert safe_market_path("openapi.json") == "openapi.json"


def test_market_loader_rejects_a_zip_symlink(tmp_path):
    archive = tmp_path / "pkg.zip"
    with zipfile.ZipFile(archive, "w") as out:
        info = zipfile.ZipInfo("market.json")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        out.writestr(info, "{}")

    with pytest.raises(MarketError) as exc:
        load_market_package(archive)

    assert exc.value.code == "market_unsafe"


def test_market_loader_rejects_a_directory_junction(tmp_path):
    if os.name != "nt":
        pytest.skip("directory junctions are Windows-only")
    key = _keypair()
    root = _write_package(tmp_path, key)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("host", encoding="utf-8")
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(root / "junc"), str(outside)],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.skip("junction creation is not available")

    with pytest.raises(MarketError) as exc:
        load_market_package(root)

    assert exc.value.code == "market_unsafe"


def test_market_loader_rejects_an_encrypted_member(tmp_path):
    key = _keypair()
    root = _write_package(tmp_path, key)
    archive = _zip_dir(root, tmp_path / "pkg.zip")
    _mark_encrypted(archive)

    with pytest.raises(MarketError) as exc:
        load_market_package(archive)

    assert exc.value.code == "market_unsafe"


def test_market_loader_rejects_unsupported_compression(tmp_path):
    archive = tmp_path / "pkg.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_BZIP2) as out:
        out.writestr("market.json", "{}")

    with pytest.raises(MarketError) as exc:
        load_market_package(archive)

    assert exc.value.code == "market_unsafe"


def test_market_loader_rejects_a_corrupt_deflate_stream(tmp_path):
    key = _keypair()
    root = _write_package(tmp_path, key)
    archive = _zip_dir(root, tmp_path / "pkg.zip")
    _flip_member_byte(archive, "openapi.json", offset=0)

    with pytest.raises(MarketError) as exc:
        load_market_package(archive)

    assert exc.value.code == "market_unavailable"


def test_market_loader_rejects_the_total_size_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(market_module, "MAX_TOTAL_BYTES", 10)
    key = _keypair()
    root = _write_package(tmp_path, key)

    with pytest.raises(MarketError) as exc:
        load_market_package(root)

    assert exc.value.code == "market_limit"


def test_market_loader_rejects_too_many_entries(tmp_path):
    archive = tmp_path / "pkg.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as out:
        for index in range(257):
            out.writestr(f"file-{index}.txt", "x")

    with pytest.raises(MarketError) as exc:
        load_market_package(archive)

    assert exc.value.code == "market_limit"


def test_market_loader_rejects_oversize_members(tmp_path):
    archive = tmp_path / "pkg.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("big.bin", b"a" * (MAX_MEMBER_BYTES + 1))

    with pytest.raises(MarketError) as exc:
        load_market_package(archive)

    assert exc.value.code == "market_limit"


def test_market_loader_rejects_a_suspicious_compression_ratio(tmp_path):
    archive = tmp_path / "pkg.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as out:
        out.writestr("zeros.bin", b"\0" * (1024 * 1024))

    with pytest.raises(MarketError) as exc:
        load_market_package(archive)

    assert exc.value.code == "market_limit"


def test_market_verify_rejects_an_untrusted_key(tmp_path):
    key = _keypair()
    other = _keypair()
    root = _write_package(tmp_path, key)
    trust = _trust(tmp_path, other, key_id="market-1")

    with pytest.raises(MarketError) as exc:
        verify_market_package(root, MarketTrust.from_json(trust.read_text()))

    assert exc.value.code == "market_untrusted"


def test_market_verify_rejects_a_tampered_signature(tmp_path):
    key = _keypair()
    root = _write_package(tmp_path, key)
    document = json.loads((root / "market.json").read_text())
    document["signature"] = "00" * 64
    (root / "market.json").write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(MarketError) as exc:
        verify_market_package(root, MarketTrust.from_json(_trust(tmp_path, key).read_text()))

    assert exc.value.code == "market_untrusted"


def test_market_package_requires_read_only():
    with pytest.raises(ValidationError):
        MarketPackage(
            schema_version=1,
            id="connector.sap.material",
            kind="connector",
            version="1.0.0",
            owner="ADK First Party",
            description="read-only",
            license="Apache-2.0",
            platform=MarketPlatform(min="0.1.0", max="0.2.0"),
            permissions=MarketPermissions(read_only=False),
            data_classes=["internal"],
            risk_level="L2",
            assets=[MarketAsset(path="openapi.json", type="openapi", digest="0" * 64)],
            signature="0" * 128,
            key_id="market-1",
            created_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
        )


def test_market_verify_rejects_a_plugin_package(tmp_path):
    key = _keypair()
    root = _write_package(tmp_path, key, kind="plugin", package_id="plugin.acme.tool")

    with pytest.raises(MarketError) as exc:
        verify_market_package(root, MarketTrust.from_json(_trust(tmp_path, key).read_text()))

    assert exc.value.code == "market_invalid"


def test_market_verify_rejects_an_unsupported_platform(tmp_path):
    key = _keypair()
    root = _write_package(tmp_path, key, platform={"min": "9.0.0", "max": "9.9.9"})

    with pytest.raises(MarketError) as exc:
        verify_market_package(
            root,
            MarketTrust.from_json(_trust(tmp_path, key).read_text()),
            platform_version="0.1.0",
        )

    assert exc.value.code == "market_invalid"


def test_market_trust_requires_role_groups(tmp_path):
    key = _keypair()
    with pytest.raises(MarketError) as missing:
        MarketTrust.from_json(json.dumps({"publishers": {"market-1": _public_hex(key)}}))
    assert missing.value.code == "market_invalid"

    root = _write_package(tmp_path, key)
    catalogs_only = {
        "catalogs": {"official": {"market-1": _public_hex(key)}},
        "publishers": {"other": _public_hex(key)},
    }
    with pytest.raises(MarketError) as unused:
        verify_market_package(root, MarketTrust.from_json(json.dumps(catalogs_only)))
    assert unused.value.code == "market_untrusted"


def test_market_verify_cli_prints_identity(tmp_path, capsys):
    key = _keypair()
    root = _write_package(tmp_path, key)

    cli.main(["market", "verify", str(root), "--market-keys", str(_trust(tmp_path, key))])

    assert (
        "verified connector connector.sap.material@1.0.0 "
        f"package_digest={load_market_package(root).package_digest} key=market-1"
    ) in capsys.readouterr().out


def test_market_verify_cli_uses_environment_keys(tmp_path, monkeypatch, capsys):
    key = _keypair()
    root = _write_package(tmp_path, key)
    monkeypatch.setenv("ADK_MARKET_KEYS", _trust(tmp_path, key).read_text())

    cli.main(["market", "verify", str(root)])

    assert "verified connector connector.sap.material@1.0.0" in capsys.readouterr().out


def test_market_verify_cli_requires_keys(tmp_path, monkeypatch, capsys):
    key = _keypair()
    root = _write_package(tmp_path, key)
    monkeypatch.delenv("ADK_MARKET_KEYS", raising=False)

    with pytest.raises(SystemExit) as exc:
        cli.main(["market", "verify", str(root)])

    assert exc.value.code == 1
    assert "market_invalid" in capsys.readouterr().err


def test_market_verify_cli_reports_codes(tmp_path, capsys):
    key = _keypair()
    root = _write_package(tmp_path, key)
    trust = _trust(tmp_path, _keypair())

    with pytest.raises(SystemExit) as exc:
        cli.main(["market", "verify", str(root), "--market-keys", str(trust)])

    assert exc.value.code == 1
    assert "market_untrusted" in capsys.readouterr().err


def test_market_package_rejects_unknown_fields():
    document = _market()
    document["unexpected"] = True
    with pytest.raises(ValidationError):
        MarketPackage(
            **document,
            signature="0" * 128,
            key_id="market-1",
            created_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
        )
