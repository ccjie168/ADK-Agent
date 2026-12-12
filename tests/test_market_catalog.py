"""SLICE-375: signed catalog, list/show, install, bundle and downgrade."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from adk_agent import cli
from adk_agent.core.market import MarketError, MarketIndex, catalog_digest
from adk_agent.registry import market as market_module
from adk_agent.registry.market import (
    LoadedMarketCatalog,
    load_market_index,
    select_market_entry,
    verify_market_index,
)
from adk_agent.registry.signing import sign_digest

NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)
TEMPLATE_DATA = Path("templates/scenarios/support-ticket.json").read_text(encoding="utf-8").encode()


def _keypair():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.generate()


def _public_hex(key) -> str:
    return key.public_key().public_bytes_raw().hex()


def _keys_file(tmp_path: Path, catalog_key, publisher_key) -> Path:
    path = tmp_path / "market-keys.json"
    path.write_text(
        json.dumps(
            {
                "catalogs": {"official": {"catalog-1": _public_hex(catalog_key)}},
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
    kind: str = "connector",
    package_id: str = "connector.sap.material",
    version: str = "1.0.0",
    asset_name: str = "openapi.json",
    asset_type: str = "openapi",
    data: bytes = b'{"openapi": "3.0.0", "info": {"title": "sap", "version": "1"}, "servers": [{"url": "https://sap.example.com"}], "paths": {"/items": {"get": {"operationId": "listItems"}}}}',
) -> Path:
    from adk_agent.core.market import package_tree_digest

    root = tmp_path / f"{package_id}-{version}"
    root.mkdir()
    market = {
        "schema_version": 1,
        "id": package_id,
        "kind": kind,
        "version": version,
        "owner": "ADK First Party",
        "description": "read-only asset",
        "license": "Apache-2.0",
        "platform": {"min": "0.1.0", "max": "0.2.0"},
        "permissions": {"read_only": True, "network_hosts": [], "secrets": []},
        "data_classes": ["internal"],
        "risk_level": "L2",
        "assets": [
            {"path": asset_name, "type": asset_type, "digest": hashlib.sha256(data).hexdigest()}
        ],
        "key_id": "market-1",
        "signature": "0" * 128,
        "created_at": NOW.isoformat(),
    }
    members = {asset_name: data, "market.json": json.dumps(market).encode()}
    digest = package_tree_digest(members)
    market["signature"] = sign_digest(digest, key)
    (root / asset_name).write_bytes(data)
    (root / "market.json").write_text(json.dumps(market), encoding="utf-8")
    return root


def _zip_package(source: Path, target: Path) -> bytes:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(source).as_posix())
    return target.read_bytes()


def _entry(package: Path, *, version: str | None = None, digest: str | None = None) -> dict:
    from adk_agent.registry.market import load_market_package

    loaded = load_market_package(package)
    market = loaded.package
    return {
        "id": market.id,
        "kind": market.kind,
        "version": version or market.version,
        "owner": market.owner,
        "summary": market.description,
        "platform": {"min": market.platform.min, "max": market.platform.max},
        "permissions": {"read_only": True},
        "data_classes": market.data_classes,
        "risk_level": market.risk_level,
        "package_digest": digest or loaded.package_digest,
        "package_path": f"packages/{market.id}-{market.version}.zip",
    }


def _signed_index(catalog_key, entries: list[dict], *, catalog_id="official", generated_at=NOW):
    document = {
        "schema_version": 1,
        "catalog_id": catalog_id,
        "generated_at": generated_at.isoformat(),
        "entries": entries,
        "signature": "0" * 128,
        "key_id": "catalog-1",
    }
    index = MarketIndex(**document)
    document["signature"] = sign_digest(catalog_digest(index), catalog_key)
    return MarketIndex(**document)


def _catalog(tmp_path: Path, catalog_key, publisher_key, specs: list[dict]) -> Path:
    root = tmp_path / "catalog"
    root.mkdir(parents=True)
    entries = []
    for spec in specs:
        package = _package(tmp_path, publisher_key, **spec)
        target = root / f"packages/{package.name}.zip"
        target.parent.mkdir(parents=True, exist_ok=True)
        _zip_package(package, target)
        entries.append(_entry(package))
    (root / "index.json").write_text(
        _signed_index(catalog_key, entries).model_dump_json(), encoding="utf-8"
    )
    return root


def test_market_index_accepts_a_signed_catalog(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(tmp_path, catalog_key, publisher_key, [{}])
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    from adk_agent.registry.market import MarketTrust

    loaded = verify_market_index(root, MarketTrust.from_json(keys.read_text()))

    assert loaded.index.catalog_id == "official"
    assert len(loaded.catalog_digest) == 64


def test_catalog_digest_excludes_signature_and_generated_at(tmp_path):
    key = _keypair()
    entries = [
        {
            "id": "connector.sap.material",
            "kind": "connector",
            "version": "1.0.0",
            "owner": "ADK",
            "summary": "sap",
            "platform": {"min": "0.1.0", "max": "0.2.0"},
            "permissions": {"read_only": True},
            "data_classes": ["internal"],
            "risk_level": "L2",
            "package_digest": "a" * 64,
            "package_path": "packages/sap.zip",
        }
    ]
    first = _signed_index(key, entries)
    second = _signed_index(key, entries, generated_at=datetime(2026, 12, 8, tzinfo=timezone.utc))
    changed = _signed_index(key, [{**entries[0], "summary": "changed"}])

    assert catalog_digest(first) == catalog_digest(second)
    assert catalog_digest(first) != catalog_digest(changed)


def test_market_index_rejects_a_tampered_entry(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(tmp_path, catalog_key, publisher_key, [{}])
    from adk_agent.registry.market import MarketTrust

    document = json.loads((root / "index.json").read_text())
    document["entries"][0]["summary"] = "tampered"
    (root / "index.json").write_text(json.dumps(document), encoding="utf-8")
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    with pytest.raises(MarketError) as exc:
        verify_market_index(root, MarketTrust.from_json(keys.read_text()))

    assert exc.value.code == "market_untrusted"


def test_catalog_trust_requires_the_named_catalog_group(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(tmp_path, catalog_key, publisher_key, [{}])
    from adk_agent.registry.market import MarketTrust

    wrong = {
        "catalogs": {"official": {"catalog-1": _public_hex(_keypair())}},
        "publishers": {"market-1": _public_hex(publisher_key)},
    }
    with pytest.raises(MarketError) as exc:
        verify_market_index(root, MarketTrust.from_json(json.dumps(wrong)))
    assert exc.value.code == "market_untrusted"

    publisher_only = {
        "catalogs": {},
        "publishers": {"market-1": _public_hex(publisher_key)},
    }
    with pytest.raises(MarketError) as unused:
        verify_market_index(root, MarketTrust.from_json(json.dumps(publisher_only)))
    assert unused.value.code == "market_invalid"


def test_catalog_rejects_an_unknown_catalog_id(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = tmp_path / "catalog"
    root.mkdir()
    package = _package(tmp_path, publisher_key)
    target = root / "packages/sap.zip"
    target.parent.mkdir()
    _zip_package(package, target)
    document = _signed_index(catalog_key, [_entry(package)], catalog_id="corp")
    (root / "index.json").write_text(document.model_dump_json(), encoding="utf-8")
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    from adk_agent.registry.market import MarketTrust

    with pytest.raises(MarketError) as exc:
        verify_market_index(root, MarketTrust.from_json(keys.read_text()))

    assert exc.value.code == "market_invalid"


def test_catalog_rejects_http_non_loopback():
    with pytest.raises(MarketError) as exc:
        load_market_index("http://example.com/index.json")

    assert exc.value.code == "market_unsafe"


def test_catalog_entry_paths_must_be_safe(tmp_path):
    key = _keypair()
    entry = {
        "id": "connector.sap.material",
        "kind": "connector",
        "version": "1.0.0",
        "owner": "ADK",
        "summary": "sap",
        "platform": {"min": "0.1.0", "max": "0.2.0"},
        "permissions": {"read_only": True},
        "data_classes": ["internal"],
        "risk_level": "L2",
        "package_digest": "a" * 64,
        "package_path": "../sap.zip",
    }

    with pytest.raises(ValidationError):
        _signed_index(key, [entry])


def test_catalog_rejects_a_bad_signature(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(tmp_path, catalog_key, publisher_key, [{}])
    document = json.loads((root / "index.json").read_text())
    document["signature"] = "00" * 64
    (root / "index.json").write_text(json.dumps(document), encoding="utf-8")
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    from adk_agent.registry.market import MarketTrust

    with pytest.raises(MarketError) as exc:
        verify_market_index(root, MarketTrust.from_json(keys.read_text()))

    assert exc.value.code == "market_untrusted"


def test_market_list_prints_verified_entries(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(tmp_path, catalog_key, publisher_key, [{}])
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    cli.main(["market", "list", "--catalog", str(root), "--market-keys", str(keys)])

    entries = json.loads(capsys.readouterr().out)
    assert [entry["id"] for entry in entries] == ["connector.sap.material"]


def test_market_show_selects_the_requested_version(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = tmp_path / "catalog"
    root.mkdir()
    entries = []
    for version in ("1.0.0", "2.0.0"):
        package = _package(tmp_path, publisher_key, version=version)
        target = root / f"packages/{package.name}.zip"
        target.parent.mkdir(parents=True, exist_ok=True)
        _zip_package(package, target)
        entries.append(_entry(package))
    (root / "index.json").write_text(
        _signed_index(catalog_key, entries).model_dump_json(), encoding="utf-8"
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    cli.main(
        [
            "market",
            "show",
            "connector.sap.material",
            "--version",
            "1.0.0",
            "--catalog",
            str(root),
            "--market-keys",
            str(keys),
        ]
    )

    assert json.loads(capsys.readouterr().out)["version"] == "1.0.0"


def test_market_list_rejects_an_untrusted_catalog(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(tmp_path, catalog_key, publisher_key, [{}])
    wrong = _keys_file(tmp_path, _keypair(), publisher_key)

    with pytest.raises(SystemExit) as exc:
        cli.main(["market", "list", "--catalog", str(root), "--market-keys", str(wrong)])

    assert exc.value.code == 1
    assert "market_untrusted" in capsys.readouterr().err


def _install(catalog: Path, keys: Path, target: str, target_dir: Path, *extra: str):
    cli.main(
        [
            "market",
            "install",
            "template.support.ticket",
            "--catalog",
            str(catalog),
            "--market-keys",
            str(keys),
            "--target",
            target,
            "--target-dir",
            str(target_dir),
            *extra,
        ]
    )


def test_market_install_template_copies_the_asset(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
            }
        ],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    _install(root, keys, "templates", tmp_path / "templates")

    installed = tmp_path / "templates/template.support.ticket-1.0.0.json"
    assert installed.read_bytes() == TEMPLATE_DATA


def test_market_install_policy_and_eval(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "policy",
                "package_id": "policy.acme.readonly",
                "asset_name": "policy.json",
                "asset_type": "policy",
                "data": b'{"version": "1", "bindings": []}',
            },
            {
                "kind": "eval",
                "package_id": "eval.acme.smoke",
                "asset_name": "eval.json",
                "asset_type": "eval",
                "data": b'{"suite_id": "s", "version": "1", "agent": "a", "cases": [{"id": "c", "input": "i", "expected": "o"}]}',
            },
        ],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    for package_id, target in (
        ("policy.acme.readonly", "policies"),
        ("eval.acme.smoke", "evals"),
    ):
        cli.main(
            [
                "market",
                "install",
                package_id,
                "--catalog",
                str(root),
                "--market-keys",
                str(keys),
                "--target",
                target,
                "--target-dir",
                str(tmp_path / target),
            ]
        )

    assert (tmp_path / "policies/policy.acme.readonly-1.0.0.json").exists()
    assert (tmp_path / "evals/eval.acme.smoke-1.0.0.json").exists()


def test_market_install_connector_is_disabled(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(tmp_path, catalog_key, publisher_key, [{}])
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    cli.main(
        [
            "market",
            "install",
            "connector.sap.material",
            "--catalog",
            str(root),
            "--market-keys",
            str(keys),
            "--target",
            "connectors",
            "--target-dir",
            str(tmp_path / "connectors"),
        ]
    )

    stored = json.loads((tmp_path / "connectors/connector.sap.material.json").read_text())
    assert stored["enabled"] is False


def test_market_install_rejects_identity_mismatch(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = tmp_path / "catalog"
    root.mkdir()
    package = _package(
        tmp_path,
        publisher_key,
        kind="template",
        package_id="template.x.y",
        asset_name="scenario.json",
        asset_type="template",
        data=TEMPLATE_DATA,
    )
    target = root / "packages/template.x.y-1.0.0.zip"
    target.parent.mkdir()
    _zip_package(package, target)
    entry = _entry(package, version="2.0.0")
    (root / "index.json").write_text(
        _signed_index(catalog_key, [entry]).model_dump_json(), encoding="utf-8"
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "market",
                "install",
                "template.x.y",
                "--catalog",
                str(root),
                "--market-keys",
                str(keys),
                "--target",
                "templates",
                "--target-dir",
                str(tmp_path / "templates"),
            ]
        )

    assert exc.value.code == 1


def test_market_install_records_the_installed_version(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
            }
        ],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    _install(root, keys, "templates", tmp_path / "templates")

    state = json.loads((tmp_path / "templates/.market/installed.json").read_text())
    assert state == {"template.support.ticket": "1.0.0"}


def test_market_install_refuses_a_downgrade(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = tmp_path / "catalog"
    root.mkdir()
    entries = []
    for version in ("1.0.0", "2.0.0"):
        package = _package(
            tmp_path,
            publisher_key,
            kind="template",
            package_id="template.support.ticket",
            version=version,
            asset_name="scenario.json",
            asset_type="template",
            data=TEMPLATE_DATA,
        )
        target = root / f"packages/template.support.ticket-{version}.zip"
        target.parent.mkdir(parents=True, exist_ok=True)
        _zip_package(package, target)
        entries.append(_entry(package))
    (root / "index.json").write_text(
        _signed_index(catalog_key, entries).model_dump_json(), encoding="utf-8"
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    directory = tmp_path / "templates"

    _install(root, keys, "templates", directory, "--version", "2.0.0")
    with pytest.raises(SystemExit) as exc:
        _install(root, keys, "templates", directory, "--version", "1.0.0")
    assert exc.value.code == 1

    _install(root, keys, "templates", directory, "--version", "1.0.0", "--allow-downgrade")
    state = json.loads((directory / ".market/installed.json").read_text())
    assert state == {"template.support.ticket": "1.0.0"}


def test_market_install_refuses_to_overwrite_without_force(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
            }
        ],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    directory = tmp_path / "templates"

    _install(root, keys, "templates", directory)
    with pytest.raises(SystemExit) as exc:
        _install(root, keys, "templates", directory)
    assert exc.value.code == 1

    _install(root, keys, "templates", directory, "--force")


def test_market_bundle_contains_index_and_referenced_packages_only(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(tmp_path, catalog_key, publisher_key, [{}])
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    out = tmp_path / "bundle.zip"

    cli.main(
        [
            "market",
            "bundle",
            "--out",
            str(out),
            "--catalog",
            str(root),
            "--market-keys",
            str(keys),
        ]
    )

    with zipfile.ZipFile(out) as archive:
        names = sorted(archive.namelist())
    assert names == ["index.json", "packages/connector.sap.material-1.0.0.zip"]


def test_market_import_bundle_verifies_and_installs(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
            }
        ],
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
    directory = tmp_path / "imported"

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
            str(directory),
        ]
    )

    assert (directory / "template.support.ticket-1.0.0.json").exists()


def test_market_import_bundle_rejects_unreferenced_members(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
            }
        ],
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
    with zipfile.ZipFile(bundle, "a") as extra:
        extra.writestr("extra.txt", "not referenced")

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
                str(tmp_path / "imported"),
            ]
        )

    assert exc.value.code == 1
    assert "market_mismatch" in capsys.readouterr().err


def test_market_import_bundle_rejects_a_tampered_package(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
            }
        ],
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
    with zipfile.ZipFile(bundle) as source:
        members = {name: source.read(name) for name in source.namelist()}
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as rewrite:
        for name, data in members.items():
            rewrite.writestr(name, b"not a zip" if name.startswith("packages/") else data)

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
                str(tmp_path / "imported"),
            ]
        )

    assert exc.value.code == 1
    assert "market_unavailable" in capsys.readouterr().err


def test_catalog_url_resolves_packages_under_the_index_directory(monkeypatch):
    key = _keypair()
    entry = {
        "id": "connector.sap.material",
        "kind": "connector",
        "version": "1.0.0",
        "owner": "ADK",
        "summary": "sap",
        "platform": {"min": "0.1.0", "max": "0.2.0"},
        "permissions": {"read_only": True},
        "data_classes": ["internal"],
        "risk_level": "L2",
        "package_digest": "a" * 64,
        "package_path": "packages/sap.zip",
    }
    raw = _signed_index(key, [entry]).model_dump_json().encode()
    monkeypatch.setattr(market_module, "_fetch_bytes", lambda url, limit: raw)

    catalog = load_market_index("https://example.com/dir/index.json")

    assert catalog.base == "https://example.com/dir/"


def test_market_install_keeps_the_connector_store_readable(tmp_path):
    import asyncio

    from adk_agent.registry import FileConnectorStore

    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(tmp_path, catalog_key, publisher_key, [{}])
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    directory = tmp_path / "connectors"

    cli.main(
        [
            "market",
            "install",
            "connector.sap.material",
            "--catalog",
            str(root),
            "--market-keys",
            str(keys),
            "--target",
            "connectors",
            "--target-dir",
            str(directory),
        ]
    )

    specs = asyncio.run(FileConnectorStore(directory).list(None))
    assert [spec.connector_id for spec in specs] == ["connector.sap.material"]


def test_market_install_rejects_a_digest_mismatch(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = tmp_path / "catalog"
    root.mkdir()
    package = _package(
        tmp_path,
        publisher_key,
        kind="template",
        package_id="template.x.y",
        asset_name="scenario.json",
        asset_type="template",
        data=TEMPLATE_DATA,
    )
    target = root / "packages/template.x.y-1.0.0.zip"
    target.parent.mkdir()
    _zip_package(package, target)
    entry = _entry(package, digest="b" * 64)
    (root / "index.json").write_text(
        _signed_index(catalog_key, [entry]).model_dump_json(), encoding="utf-8"
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "market",
                "install",
                "template.x.y",
                "--catalog",
                str(root),
                "--market-keys",
                str(keys),
                "--target",
                "templates",
                "--target-dir",
                str(tmp_path / "templates"),
            ]
        )

    assert exc.value.code == 1
    assert "market_mismatch" in capsys.readouterr().err


def test_market_install_rejects_a_malformed_state_file(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
            }
        ],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    directory = tmp_path / "templates"
    (directory / ".market").mkdir(parents=True)
    (directory / ".market/installed.json").write_text("not json", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        _install(root, keys, "templates", directory)

    assert exc.value.code == 1
    assert "market_invalid" in capsys.readouterr().err


def test_market_import_bundle_rejects_duplicate_members(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
            }
        ],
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
    with zipfile.ZipFile(bundle, "a") as extra:
        extra.writestr("index.json", b"duplicate")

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
                str(tmp_path / "imported"),
            ]
        )

    assert exc.value.code == 1
    assert "market_mismatch" in capsys.readouterr().err


def test_market_install_rejects_a_non_utf8_state_file(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
            }
        ],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    directory = tmp_path / "templates"
    (directory / ".market").mkdir(parents=True)
    (directory / ".market/installed.json").write_bytes(b"\xff\xfe\x00")

    with pytest.raises(SystemExit) as exc:
        _install(root, keys, "templates", directory)

    assert exc.value.code == 1
    assert "market_invalid" in capsys.readouterr().err


def test_catalog_url_accepts_a_bare_host(monkeypatch):
    key = _keypair()
    entry = {
        "id": "connector.sap.material",
        "kind": "connector",
        "version": "1.0.0",
        "owner": "ADK",
        "summary": "sap",
        "platform": {"min": "0.1.0", "max": "0.2.0"},
        "permissions": {"read_only": True},
        "data_classes": ["internal"],
        "risk_level": "L2",
        "package_digest": "a" * 64,
        "package_path": "packages/sap.zip",
    }
    raw = _signed_index(key, [entry]).model_dump_json().encode()
    monkeypatch.setattr(market_module, "_fetch_bytes", lambda url, limit: raw)

    catalog = load_market_index("https://example.com")

    assert catalog.base == "https://example.com/"


def test_market_select_prefers_the_highest_prerelease():
    key = _keypair()
    entries = [
        {
            "id": "connector.sap.material",
            "kind": "connector",
            "version": version,
            "owner": "ADK",
            "summary": "sap",
            "platform": {"min": "0.1.0", "max": "0.2.0"},
            "permissions": {"read_only": True},
            "data_classes": ["internal"],
            "risk_level": "L2",
            "package_digest": "a" * 64,
            "package_path": "packages/sap.zip",
        }
        for version in ("1.0.0-rc.2", "1.0.0-rc.10")
    ]
    index = _signed_index(key, entries)
    catalog = LoadedMarketCatalog(index=index, catalog_digest="", base="", raw=b"")

    assert select_market_entry(catalog, "connector.sap.material").version == "1.0.0-rc.10"


def test_market_state_version_with_unicode_digit_does_not_crash(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
            }
        ],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    directory = tmp_path / "templates"
    (directory / ".market").mkdir(parents=True)
    (directory / ".market/installed.json").write_text(
        json.dumps({"template.support.ticket": "1.0.0-\u00b2"}), encoding="utf-8"
    )

    _install(root, keys, "templates", directory)

    assert (directory / "template.support.ticket-1.0.0.json").exists()


def test_market_install_rejects_an_oversized_state_version(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
            }
        ],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    directory = tmp_path / "templates"
    (directory / ".market").mkdir(parents=True)
    (directory / ".market/installed.json").write_text(
        json.dumps({"template.support.ticket": "1.0.0-rc." + "9" * 5000}),
        encoding="utf-8",
    )

    with pytest.raises(SystemExit) as exc:
        _install(root, keys, "templates", directory)

    assert exc.value.code == 1
    assert "market_invalid" in capsys.readouterr().err


def test_market_version_key_ignores_build_metadata():
    assert market_module._version_key("1.0.0-rc.1+build.5") == market_module._version_key(
        "1.0.0-rc.1+build.10"
    )
    assert market_module._version_key("1.0.0+b1") == market_module._version_key("1.0.0+b2")


HOST_OS = {"linux": "linux", "darwin": "darwin", "win32": "windows"}.get(sys.platform, "linux")
OTHER_OS = "darwin" if HOST_OS != "darwin" else "linux"


def _cli_spec(*, os_list=None, binaries=None) -> dict:
    return {
        "schema_version": 1,
        "command": "kubectl",
        "requires": {
            "binaries": [
                {"name": name, "version": ">=1.28,<2"} for name in (binaries or ["kubectl"])
            ],
            "os": os_list or ["linux", "darwin", "windows"],
        },
        "subcommands": [
            {
                "name": "get",
                "args": {"resource": {"enum": ["pods", "deployments"]}},
                "flags": [],
                "read_only": True,
            }
        ],
        "output": "text",
        "timeout_seconds": 20,
        "max_output_bytes": 1048576,
        "env": {},
    }


def _cli_sources(spec: dict) -> list[dict]:
    return [
        {
            "kind": "cli",
            "package_id": "cli.acme.kubectl",
            "asset_name": "cli.json",
            "asset_type": "cli",
            "data": json.dumps(spec).encode(),
        }
    ]


def _install_cli(catalog: Path, keys: Path, target_dir: Path, *extra: str):
    cli.main(
        [
            "market",
            "install",
            "cli.acme.kubectl",
            "--catalog",
            str(catalog),
            "--market-keys",
            str(keys),
            "--target",
            "cli",
            "--target-dir",
            str(target_dir),
            *extra,
        ]
    )


def _fake_binary(directory: Path, name: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (f"{name}.exe" if os.name == "nt" else name)
    path.write_bytes(b"")
    if os.name != "nt":
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def test_market_install_cli_writes_the_gateway_file(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    spec = _cli_spec()
    root = _catalog(tmp_path, catalog_key, publisher_key, _cli_sources(spec))
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    directory = tmp_path / "cli-tools"

    _install_cli(root, keys, directory)

    payload = json.loads((directory / "cli.acme.kubectl.json").read_text(encoding="utf-8"))
    assert payload == {
        "id": "cli.acme.kubectl",
        "version": "1.0.0",
        "risk_level": "L2",
        "data_classes": ["internal"],
        "network_hosts": [],
        "spec": spec,
    }
    assert sorted(path.name for path in directory.iterdir()) == [
        ".market",
        "cli.acme.kubectl.json",
    ]
    state = json.loads((directory / ".market/installed.json").read_text(encoding="utf-8"))
    assert state == {"cli.acme.kubectl": "1.0.0"}


def test_market_install_cli_rejects_a_wrong_target(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    cli_root = _catalog(tmp_path / "cli", catalog_key, publisher_key, _cli_sources(_cli_spec()))
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "market",
                "install",
                "cli.acme.kubectl",
                "--catalog",
                str(cli_root),
                "--market-keys",
                str(keys),
                "--target",
                "templates",
                "--target-dir",
                str(tmp_path / "templates"),
            ]
        )
    assert exc.value.code == 1
    assert "market_invalid" in capsys.readouterr().err

    template_root = _catalog(
        tmp_path / "template",
        catalog_key,
        publisher_key,
        [
            {
                "kind": "template",
                "package_id": "template.support.ticket",
                "asset_name": "scenario.json",
                "asset_type": "template",
                "data": TEMPLATE_DATA,
            }
        ],
    )
    with pytest.raises(SystemExit) as exc:
        cli.main(
            [
                "market",
                "install",
                "template.support.ticket",
                "--catalog",
                str(template_root),
                "--market-keys",
                str(keys),
                "--target",
                "cli",
                "--target-dir",
                str(tmp_path / "cli-tools"),
            ]
        )
    assert exc.value.code == 1
    assert "market_invalid" in capsys.readouterr().err


def test_market_install_cli_honors_force_and_downgrade(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [{**_cli_sources(_cli_spec())[0], "version": version} for version in ("1.0.0", "2.0.0")],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    directory = tmp_path / "cli-tools"

    _install_cli(root, keys, directory, "--version", "2.0.0")
    with pytest.raises(SystemExit) as downgrade:
        _install_cli(root, keys, directory, "--version", "1.0.0")
    assert downgrade.value.code == 1
    assert "market_invalid" in capsys.readouterr().err

    _install_cli(root, keys, directory, "--version", "1.0.0", "--allow-downgrade", "--force")
    state = json.loads((directory / ".market/installed.json").read_text(encoding="utf-8"))
    assert state == {"cli.acme.kubectl": "1.0.0"}

    with pytest.raises(SystemExit) as exists:
        _install_cli(root, keys, directory, "--version", "2.0.0")
    assert exists.value.code == 1
    assert "market_invalid" in capsys.readouterr().err

    _install_cli(root, keys, directory, "--version", "2.0.0", "--force")
    payload = json.loads((directory / "cli.acme.kubectl.json").read_text(encoding="utf-8"))
    assert payload["version"] == "2.0.0"
    state = json.loads((directory / ".market/installed.json").read_text(encoding="utf-8"))
    assert state == {"cli.acme.kubectl": "2.0.0"}


def test_market_install_cli_checks_os_and_binaries(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    bin_dir = tmp_path / "bin"

    wrong_os = _catalog(
        tmp_path / "wrong-os",
        catalog_key,
        publisher_key,
        _cli_sources(_cli_spec(os_list=[OTHER_OS])),
    )
    with pytest.raises(SystemExit) as os_error:
        _install_cli(wrong_os, keys, tmp_path / "wrong-os-tools", "--cli-path", str(bin_dir))
    assert os_error.value.code == 1
    assert "requires.os" in capsys.readouterr().err

    missing_binary = _catalog(
        tmp_path / "missing-binary",
        catalog_key,
        publisher_key,
        _cli_sources(_cli_spec(os_list=[HOST_OS])),
    )
    with pytest.raises(SystemExit) as binary_error:
        _install_cli(
            missing_binary,
            keys,
            tmp_path / "missing-binary-tools",
            "--cli-path",
            str(bin_dir),
        )
    assert binary_error.value.code == 1
    assert "requires.binaries" in capsys.readouterr().err

    present = _catalog(
        tmp_path / "present",
        catalog_key,
        publisher_key,
        _cli_sources(_cli_spec(os_list=[HOST_OS])),
    )
    _fake_binary(bin_dir, "kubectl")
    _install_cli(present, keys, tmp_path / "present-tools", "--cli-path", str(bin_dir))
    assert (tmp_path / "present-tools/cli.acme.kubectl.json").is_file()


def test_market_install_cli_rejects_a_non_executable_binary(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        _cli_sources(_cli_spec(os_list=[HOST_OS])),
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "kubectl").write_bytes(b"")

    with pytest.raises(SystemExit) as exc:
        _install_cli(root, keys, tmp_path / "cli-tools", "--cli-path", str(bin_dir))

    assert exc.value.code == 1
    assert "requires.binaries" in capsys.readouterr().err


def test_market_install_cli_skips_the_binary_check_without_cli_path(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        _cli_sources(_cli_spec(os_list=[OTHER_OS])),
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    _install_cli(root, keys, tmp_path / "cli-tools")

    assert (tmp_path / "cli-tools/cli.acme.kubectl.json").is_file()


def test_market_install_cli_rejects_a_non_conforming_package(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    spec = _cli_spec()
    spec["subcommands"][0]["read_only"] = False
    root = _catalog(tmp_path, catalog_key, publisher_key, _cli_sources(spec))
    keys = _keys_file(tmp_path, catalog_key, publisher_key)

    with pytest.raises(SystemExit) as exc:
        _install_cli(root, keys, tmp_path / "cli-tools")

    assert exc.value.code == 1
    assert "market_invalid" in capsys.readouterr().err
