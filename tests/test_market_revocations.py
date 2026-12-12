"""SLICE-387: signed revocations and install-side enforcement (ADR-0061)."""

from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from adk_agent import cli
from adk_agent.core.market import (
    MarketError,
    MarketRevocations,
    package_tree_digest,
    revocation_digest,
)
from adk_agent.registry import market as market_module
from adk_agent.registry.market import (
    MarketTrust,
    load_market_package,
    load_market_revocations_file,
    read_market_bundle,
    verify_market_index,
)
from adk_agent.registry.signing import sign_digest

NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)
TEMPLATE_DATA = Path("templates/scenarios/support-ticket.json").read_bytes()
PACKAGE_ID = "template.support.ticket"


def _keypair():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.generate()


def _public_hex(key) -> str:
    return key.public_key().public_bytes_raw().hex()


def _keys_file(
    tmp_path: Path,
    catalog_key,
    publisher_key,
    *,
    catalogs: dict[str, dict[str, str]] | None = None,
    name: str = "market-keys.json",
) -> Path:
    path = tmp_path / name
    path.write_text(
        json.dumps(
            {
                "catalogs": catalogs or {"official": {"catalog-1": _public_hex(catalog_key)}},
                "publishers": {"market-1": _public_hex(publisher_key)},
            }
        ),
        encoding="utf-8",
    )
    return path


def _package(
    tmp_path: Path,
    key,
    *,
    version: str = "1.0.0",
    package_id: str = PACKAGE_ID,
) -> Path:
    root = tmp_path / f"{package_id}-{version}"
    root.mkdir()
    market = {
        "schema_version": 1,
        "id": package_id,
        "kind": "template",
        "version": version,
        "owner": "ADK First Party",
        "description": "read-only template",
        "license": "Apache-2.0",
        "platform": {"min": "0.1.0", "max": "0.2.0"},
        "permissions": {"read_only": True, "network_hosts": [], "secrets": []},
        "data_classes": ["internal"],
        "risk_level": "L2",
        "assets": [
            {
                "path": "scenario.json",
                "type": "template",
                "digest": hashlib.sha256(TEMPLATE_DATA).hexdigest(),
            }
        ],
        "key_id": "market-1",
        "signature": "0" * 128,
        "created_at": NOW.isoformat(),
    }
    members = {"scenario.json": TEMPLATE_DATA, "market.json": json.dumps(market).encode()}
    market["signature"] = sign_digest(package_tree_digest(members), key)
    (root / "scenario.json").write_bytes(TEMPLATE_DATA)
    (root / "market.json").write_text(json.dumps(market), encoding="utf-8")
    return root


def _zip_package(source: Path, target: Path) -> bytes:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(source).as_posix())
    return target.read_bytes()


def _entry(package: Path) -> dict:
    loaded = load_market_package(package)
    return {
        "id": loaded.package.id,
        "kind": loaded.package.kind,
        "version": loaded.package.version,
        "owner": loaded.package.owner,
        "summary": loaded.package.description,
        "platform": {
            "min": loaded.package.platform.min,
            "max": loaded.package.platform.max,
        },
        "permissions": {"read_only": True},
        "data_classes": list(loaded.package.data_classes),
        "risk_level": loaded.package.risk_level,
        "package_digest": loaded.package_digest,
        "package_path": f"packages/{package.name}.zip",
    }


def _signed_index(catalog_key, entries: list[dict], *, catalog_id: str = "official"):
    from adk_agent.core.market import MarketIndex, catalog_digest

    document = {
        "schema_version": 1,
        "catalog_id": catalog_id,
        "generated_at": NOW.isoformat(),
        "entries": entries,
        "signature": "0" * 128,
        "key_id": "catalog-1",
    }
    index = MarketIndex(**document)
    document["signature"] = sign_digest(catalog_digest(index), catalog_key)
    return MarketIndex(**document)


def _write_revocations(
    path: Path,
    key,
    entries: list[dict],
    *,
    catalog_id: str = "official",
    key_id: str = "catalog-1",
) -> MarketRevocations:
    document = {
        "schema_version": 1,
        "catalog_id": catalog_id,
        "generated_at": NOW.isoformat(),
        "entries": entries,
        "signature": "0" * 128,
        "key_id": key_id,
    }
    parsed = MarketRevocations(**document)
    document["signature"] = sign_digest(revocation_digest(parsed), key)
    model = MarketRevocations(**document)
    path.write_text(model.model_dump_json(), encoding="utf-8")
    return model


def _catalog(
    tmp_path: Path,
    catalog_key,
    publisher_key,
    versions: tuple[str, ...] = ("1.0.0",),
    *,
    revoked: list[dict] | None = None,
) -> tuple[Path, list[dict]]:
    root = tmp_path / "catalog"
    root.mkdir()
    entries = []
    for version in versions:
        package = _package(tmp_path, publisher_key, version=version)
        target = root / f"packages/{package.name}.zip"
        target.parent.mkdir(parents=True, exist_ok=True)
        _zip_package(package, target)
        entries.append(_entry(package))
    (root / "index.json").write_text(
        _signed_index(catalog_key, entries).model_dump_json(), encoding="utf-8"
    )
    if revoked is not None:
        _write_revocations(root / "revocations.json", catalog_key, revoked)
    return root, entries


def _install(root: Path, keys: Path, target_dir: Path, *extra: str) -> None:
    cli.main(
        [
            "market",
            "install",
            PACKAGE_ID,
            "--catalog",
            str(root),
            "--market-keys",
            str(keys),
            "--target",
            "templates",
            "--target-dir",
            str(target_dir),
            *extra,
        ]
    )


def test_market_revocations_accept_a_signed_list(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, entries = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        revoked=[
            {
                "id": PACKAGE_ID,
                "version": "1.0.0",
                "package_digest": "0" * 64,
                "reason": "malicious template",
                "revoked_at": NOW.isoformat(),
            }
        ],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    loaded = verify_market_index(
        root, MarketTrust.from_json(keys.read_text()), with_revocations=True
    )

    assert loaded.revocations is not None
    assert loaded.revocations.entries[0].id == PACKAGE_ID
    assert loaded.revocations_raw is not None
    assert entries[0]["package_digest"] != "0" * 64


def test_market_revocations_reject_a_tampered_signature(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, _ = _catalog(
        tmp_path, catalog_key, publisher_key, revoked=[{"id": PACKAGE_ID, "version": "1.0.0"}]
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    path = root / "revocations.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    document["signature"] = ("1" if document["signature"][0] != "1" else "2") + "0" * 127
    path.write_text(json.dumps(document), encoding="utf-8")

    with pytest.raises(MarketError) as exc:
        verify_market_index(root, MarketTrust.from_json(keys.read_text()), with_revocations=True)

    assert exc.value.code == "market_untrusted"


def test_market_revocations_reject_a_catalog_mismatch(tmp_path):
    catalog_key, publisher_key, other_key = _keypair(), _keypair(), _keypair()
    root, _ = _catalog(tmp_path, catalog_key, publisher_key)
    catalogs = {
        "official": {"catalog-1": _public_hex(catalog_key)},
        "corp": {"catalog-1": _public_hex(other_key)},
    }
    keys = _keys_file(
        tmp_path, catalog_key, publisher_key, catalogs=catalogs, name="market-keys-2.json"
    )
    _write_revocations(
        root / "revocations.json",
        other_key,
        [{"id": PACKAGE_ID, "version": "1.0.0"}],
        catalog_id="corp",
    )

    with pytest.raises(MarketError) as exc:
        verify_market_index(root, MarketTrust.from_json(keys.read_text()), with_revocations=True)

    assert exc.value.code == "market_mismatch"


@pytest.mark.parametrize(
    "entry",
    [
        {"id": "Bad.Id.Name", "version": "1.0.0"},
        {"id": "bad", "version": "1.0.0"},
        {"id": PACKAGE_ID, "version": "1.0"},
        {"id": PACKAGE_ID, "version": "1.0.0", "reason": "line\nbreak"},
        {"id": PACKAGE_ID, "version": "1.0.0", "reason": ""},
    ],
)
def test_market_revocations_reject_invalid_ids_and_versions(entry):
    with pytest.raises(ValidationError):
        MarketRevocations(
            schema_version=1,
            catalog_id="official",
            generated_at=NOW,
            entries=[entry],
            signature="0" * 128,
            key_id="catalog-1",
        )


def test_market_revocations_reject_duplicate_identities():
    with pytest.raises(ValidationError):
        MarketRevocations(
            schema_version=1,
            catalog_id="official",
            generated_at=NOW,
            entries=[
                {"id": PACKAGE_ID, "version": "1.0.0"},
                {"id": PACKAGE_ID, "version": "1.0.0"},
            ],
            signature="0" * 128,
            key_id="catalog-1",
        )


def test_market_revocations_missing_file_is_not_an_error(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, entries = _catalog(tmp_path, catalog_key, publisher_key)
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    trust = MarketTrust.from_json(keys.read_text())

    loaded = verify_market_index(root, trust, with_revocations=True)

    assert loaded.revocations is None
    bundle = tmp_path / "bundle.zip"
    cli.main(
        [
            "market",
            "bundle",
            "--out",
            str(bundle),
            "--catalog",
            str(root),
            "--market-keys",
            str(keys),
        ]
    )
    with zipfile.ZipFile(bundle) as archive:
        names = sorted(archive.namelist())
    assert names == sorted(["index.json", entries[0]["package_path"]])

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "market",
                "verify",
                str(root / entries[0]["package_path"]),
                "--market-keys",
                str(keys),
                "--market-revocations",
                str(tmp_path / "missing.json"),
            ]
        )
    assert exc.value.code == 1


def test_market_verify_rejects_a_revoked_package(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, entries = _catalog(tmp_path, catalog_key, publisher_key)
    _write_revocations(
        root / "revocations.json",
        catalog_key,
        [
            {
                "id": PACKAGE_ID,
                "version": "1.0.0",
                "package_digest": entries[0]["package_digest"],
                "reason": "malicious template",
            }
        ],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "market",
                "verify",
                str(root / entries[0]["package_path"]),
                "--market-keys",
                str(keys),
                "--market-revocations",
                str(root / "revocations.json"),
            ]
        )

    assert exc.value.code == 1
    error = capsys.readouterr().err
    assert "market_revoked" in error
    assert "malicious template" in error


def test_market_install_rejects_a_revoked_package(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, entries = _catalog(tmp_path, catalog_key, publisher_key)
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    _write_revocations(
        root / "revocations.json",
        catalog_key,
        [
            {
                "id": PACKAGE_ID,
                "version": "1.0.0",
                "package_digest": entries[0]["package_digest"],
                "reason": "malicious template",
            }
        ],
    )
    target = tmp_path / "installed"

    with pytest.raises(SystemExit) as exc:
        _install(root, keys, target)

    assert exc.value.code == 1
    assert "market_revoked" in capsys.readouterr().err
    assert not (target / f"{PACKAGE_ID}-1.0.0.json").exists()


def test_market_install_refuses_a_revoked_highest_version(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, entries = _catalog(tmp_path, catalog_key, publisher_key, versions=("1.0.0", "2.0.0"))
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    _write_revocations(
        root / "revocations.json",
        catalog_key,
        [
            {
                "id": PACKAGE_ID,
                "version": "2.0.0",
                "package_digest": entries[1]["package_digest"],
            }
        ],
    )
    target = tmp_path / "installed"

    with pytest.raises(SystemExit) as exc:
        _install(root, keys, target)

    assert exc.value.code == 1
    assert "market_revoked" in capsys.readouterr().err
    assert not (target / f"{PACKAGE_ID}-1.0.0.json").exists()
    assert not (target / f"{PACKAGE_ID}-2.0.0.json").exists()


def test_market_install_force_and_downgrade_do_not_bypass_revocation(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, entries = _catalog(tmp_path, catalog_key, publisher_key, versions=("1.0.0", "2.0.0"))
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    target = tmp_path / "installed"
    _install(root, keys, target, "--version", "2.0.0")
    installed = target / f"{PACKAGE_ID}-2.0.0.json"
    assert installed.exists()

    _write_revocations(
        root / "revocations.json",
        catalog_key,
        [
            {
                "id": PACKAGE_ID,
                "version": "1.0.0",
                "package_digest": entries[0]["package_digest"],
            }
        ],
    )

    with pytest.raises(SystemExit) as exc:
        _install(root, keys, target, "--version", "1.0.0", "--force", "--allow-downgrade")

    assert exc.value.code == 1
    assert "market_revoked" in capsys.readouterr().err
    assert installed.exists()
    assert not (target / f"{PACKAGE_ID}-1.0.0.json").exists()


def test_market_list_filters_revoked_entries(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, entries = _catalog(tmp_path, catalog_key, publisher_key, versions=("1.0.0", "2.0.0"))
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    _write_revocations(
        root / "revocations.json",
        catalog_key,
        [
            {
                "id": PACKAGE_ID,
                "version": "1.0.0",
                "package_digest": entries[0]["package_digest"],
            }
        ],
    )

    cli.main(["market", "list", "--catalog", str(root), "--market-keys", str(keys)])

    versions = [entry["version"] for entry in json.loads(capsys.readouterr().out)]
    assert versions == ["2.0.0"]


def test_market_show_skips_revoked_versions(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, entries = _catalog(tmp_path, catalog_key, publisher_key, versions=("1.0.0", "2.0.0"))
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    _write_revocations(
        root / "revocations.json",
        catalog_key,
        [
            {
                "id": PACKAGE_ID,
                "version": "2.0.0",
                "package_digest": entries[1]["package_digest"],
            }
        ],
    )

    cli.main(["market", "show", PACKAGE_ID, "--catalog", str(root), "--market-keys", str(keys)])
    assert json.loads(capsys.readouterr().out)["version"] == "1.0.0"

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "market",
                "show",
                PACKAGE_ID,
                "--version",
                "2.0.0",
                "--catalog",
                str(root),
                "--market-keys",
                str(keys),
            ]
        )
    assert exc.value.code == 1
    assert "market_revoked" in capsys.readouterr().err


def test_market_bundle_round_trips_revocations(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, _ = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        revoked=[{"id": PACKAGE_ID, "version": "9.9.9", "reason": "not in this catalog"}],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    bundle = tmp_path / "bundle.zip"

    cli.main(
        [
            "market",
            "bundle",
            "--out",
            str(bundle),
            "--catalog",
            str(root),
            "--market-keys",
            str(keys),
        ]
    )

    with zipfile.ZipFile(bundle) as archive:
        assert "revocations.json" in archive.namelist()
    _index, revocations, packages = read_market_bundle(
        bundle, MarketTrust.from_json(keys.read_text())
    )
    assert revocations is not None
    assert revocations.entries[0].version == "9.9.9"
    assert len(packages) == 1


def test_market_import_bundle_rejects_a_revoked_package(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, entries = _catalog(tmp_path, catalog_key, publisher_key)
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    _write_revocations(
        root / "revocations.json",
        catalog_key,
        [
            {
                "id": PACKAGE_ID,
                "version": "1.0.0",
                "package_digest": entries[0]["package_digest"],
                "reason": "malicious template",
            }
        ],
    )
    bundle = tmp_path / "bundle.zip"
    cli.main(
        [
            "market",
            "bundle",
            "--out",
            str(bundle),
            "--catalog",
            str(root),
            "--market-keys",
            str(keys),
        ]
    )
    target = tmp_path / "imported"

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "market",
                "import-bundle",
                str(bundle),
                "--market-keys",
                str(keys),
                "--target",
                "templates",
                "--target-dir",
                str(target),
            ]
        )

    assert exc.value.code == 1
    assert "market_revoked" in capsys.readouterr().err
    assert not (target / f"{PACKAGE_ID}-1.0.0.json").exists()


def test_market_revocations_reject_a_digest_mismatch(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, _ = _catalog(tmp_path, catalog_key, publisher_key)
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    _write_revocations(
        root / "revocations.json",
        catalog_key,
        [{"id": PACKAGE_ID, "version": "1.0.0", "package_digest": "0" * 64}],
    )

    with pytest.raises(SystemExit) as exc:
        _install(root, keys, tmp_path / "installed")

    assert exc.value.code == 1
    assert "market_mismatch" in capsys.readouterr().err


def test_market_revocations_reject_an_oversized_list(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    path = tmp_path / "revocations.json"
    path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "catalog_id": "official",
                "generated_at": NOW.isoformat(),
                "entries": [{"id": PACKAGE_ID, "version": f"1.0.{index}"} for index in range(4097)],
                "signature": "0" * 128,
                "key_id": "catalog-1",
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(MarketError) as exc:
        load_market_revocations_file(path, MarketTrust.from_json(keys.read_text()))

    assert exc.value.code == "market_limit"


def test_market_revocations_reject_a_malformed_file(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    path = tmp_path / "revocations.json"
    path.write_text("{}", encoding="utf-8")

    with pytest.raises(MarketError) as exc:
        load_market_revocations_file(path, MarketTrust.from_json(keys.read_text()))

    assert exc.value.code == "market_invalid"


def test_market_revocations_reject_a_file_over_one_mebibyte(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    path = tmp_path / "revocations.json"
    path.write_bytes(b" " * (1024 * 1024 + 1))

    with pytest.raises(MarketError) as exc:
        load_market_revocations_file(path, MarketTrust.from_json(keys.read_text()))

    assert exc.value.code == "market_limit"


def test_market_catalog_url_loads_revocations(monkeypatch, tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root, _ = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        revoked=[{"id": PACKAGE_ID, "version": "9.9.9"}],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    trust = MarketTrust.from_json(keys.read_text())
    raw_index = (root / "index.json").read_bytes()
    raw_revocations = (root / "revocations.json").read_bytes()
    monkeypatch.setattr(market_module, "_fetch_bytes", lambda url, limit: raw_index)
    monkeypatch.setattr(market_module, "_fetch_optional_bytes", lambda url, limit: raw_revocations)

    loaded = verify_market_index("https://example.com/dir/index.json", trust, with_revocations=True)

    assert loaded.revocations is not None
    assert loaded.revocations.entries[0].version == "9.9.9"

    monkeypatch.setattr(market_module, "_fetch_optional_bytes", lambda url, limit: None)
    missing = verify_market_index(
        "https://example.com/dir/index.json", trust, with_revocations=True
    )
    assert missing.revocations is None
