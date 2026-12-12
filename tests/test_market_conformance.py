"""SLICE-376: market package conformance rules and catalog CI."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest

from adk_agent import cli
from adk_agent.core.market import MarketError, MarketIndex, catalog_digest, package_tree_digest
from adk_agent.registry.market import MarketTrust, load_market_package, verify_market_package
from adk_agent.registry.signing import sign_digest

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)
OPENAPI = {
    "openapi": "3.0.0",
    "info": {"title": "sap", "version": "1"},
    "servers": [{"url": "https://sap.example.com"}],
    "paths": {"/items": {"get": {"operationId": "listItems"}}},
}


def _keypair():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.generate()


def _public_hex(key) -> str:
    return key.public_key().public_bytes_raw().hex()


def _trust_file(tmp_path: Path, catalog_key, publisher_key) -> Path:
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
    kind: str,
    package_id: str,
    asset_name: str,
    asset_type: str,
    data: bytes,
    name: str | None = None,
    extra_assets: list[tuple[str, str, bytes]] | None = None,
) -> Path:
    root = tmp_path / (name or f"{package_id}-pkg")
    root.mkdir()
    assets = [(asset_name, asset_type, data), *(extra_assets or [])]
    market = {
        "schema_version": 1,
        "id": package_id,
        "kind": kind,
        "version": "1.0.0",
        "owner": "ADK First Party",
        "description": "conformance fixture",
        "license": "Apache-2.0",
        "platform": {"min": "0.1.0", "max": "0.2.0"},
        "permissions": {"read_only": True, "network_hosts": [], "secrets": []},
        "data_classes": ["internal"],
        "risk_level": "L2",
        "assets": [
            {"path": path, "type": type_, "digest": hashlib.sha256(content).hexdigest()}
            for path, type_, content in assets
        ],
        "key_id": "market-1",
        "signature": "0" * 128,
        "created_at": NOW.isoformat(),
    }
    members = {path: content for path, _, content in assets}
    members["market.json"] = json.dumps(market).encode()
    market["signature"] = sign_digest(package_tree_digest(members), key)
    for path, _, content in assets:
        (root / path).write_bytes(content)
    (root / "market.json").write_text(json.dumps(market), encoding="utf-8")
    return root


def _verify(root: Path, trust_path: Path):
    return verify_market_package(
        root, MarketTrust.from_json(trust_path.read_text(encoding="utf-8"))
    )


def _connector(tmp_path, key, spec: dict, **kwargs) -> Path:
    kwargs.setdefault("asset_name", "openapi.json")
    kwargs.setdefault("asset_type", "openapi")
    kwargs.setdefault("package_id", "connector.sap.material")
    kwargs.setdefault("kind", "connector")
    return _package(tmp_path, key, data=json.dumps(spec).encode(), **kwargs)


def _template_document() -> dict:
    return json.loads(
        (ROOT / "templates/scenarios/support-ticket.json").read_text(encoding="utf-8")
    )


def test_connector_conformance_accepts_a_read_only_spec(tmp_path):
    key = _keypair()
    root = _connector(tmp_path, key, OPENAPI)
    _verify(root, _trust_file(tmp_path, _keypair(), key))


def test_market_verify_runs_conformance(tmp_path, capsys):
    key = _keypair()
    spec = json.loads(json.dumps(OPENAPI))
    spec["paths"]["/items"]["post"] = {"operationId": "createItem"}
    root = _connector(tmp_path, key, spec)
    trust = _trust_file(tmp_path, _keypair(), key)

    with pytest.raises(SystemExit) as exc:
        cli.main(["market", "verify", str(root), "--market-keys", str(trust)])

    assert exc.value.code == 1
    assert "market_invalid" in capsys.readouterr().err


def test_connector_conformance_rejects_a_write_method(tmp_path):
    key = _keypair()
    spec = json.loads(json.dumps(OPENAPI))
    spec["paths"]["/items"]["put"] = {"operationId": "putItem"}
    root = _connector(tmp_path, key, spec)

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def test_connector_conformance_rejects_plain_http(tmp_path):
    key = _keypair()
    spec = json.loads(json.dumps(OPENAPI))
    spec["servers"] = [{"url": "http://sap.example.com"}]
    root = _connector(tmp_path, key, spec)

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def test_template_conformance_rejects_a_missing_openapi_asset(tmp_path):
    key = _keypair()
    document = _template_document()
    document["connectors"] = [
        {"connector_id": "sap", "kind": "openapi", "openapi_spec": "openapi.json"}
    ]
    root = _package(
        tmp_path,
        key,
        kind="template",
        package_id="template.support.ticket",
        asset_name="scenario.json",
        asset_type="template",
        data=json.dumps(document).encode(),
        name="template",
    )

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def test_template_conformance_rejects_a_plain_auth_ref(tmp_path):
    key = _keypair()
    document = _template_document()
    document["connectors"] = [
        {
            "connector_id": "sap",
            "kind": "http",
            "base_url": "https://sap.example.com",
            "auth_ref": "plain-token",
        }
    ]
    root = _package(
        tmp_path,
        key,
        kind="template",
        package_id="template.support.ticket",
        asset_name="scenario.json",
        asset_type="template",
        data=json.dumps(document).encode(),
        name="template",
    )

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def test_policy_conformance_rejects_a_wildcard_admin(tmp_path):
    key = _keypair()
    policy = {
        "version": "1",
        "bindings": [{"role": "admin", "tenant": "local", "allow": ["*"]}],
    }
    root = _package(
        tmp_path,
        key,
        kind="policy",
        package_id="policy.acme.admin",
        asset_name="policy.json",
        asset_type="policy",
        data=json.dumps(policy).encode(),
    )

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def test_eval_conformance_requires_a_valid_suite(tmp_path):
    key = _keypair()
    root = _package(
        tmp_path,
        key,
        kind="eval",
        package_id="eval.acme.smoke",
        asset_name="eval.json",
        asset_type="eval",
        data=b'{"suite_id": "s"}',
    )

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def test_package_conformance_rejects_literal_secrets(tmp_path):
    key = _keypair()
    spec = json.loads(json.dumps(OPENAPI))
    spec["info"]["description"] = "token AKIAABCDEFGHIJKLMNOP"  # pragma: allowlist secret
    root = _connector(tmp_path, key, spec)

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def _catalog(tmp_path: Path, catalog_key, package_root: Path) -> Path:
    root = tmp_path / "catalog"
    root.mkdir()
    target = root / "packages/connector.sap.material.zip"
    target.parent.mkdir()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(package_root.rglob("*")):
            if path.is_file():
                archive.write(path, path.relative_to(package_root).as_posix())
    loaded = load_market_package(package_root)
    entry = {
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
        "data_classes": loaded.package.data_classes,
        "risk_level": loaded.package.risk_level,
        "package_digest": loaded.package_digest,
        "package_path": "packages/connector.sap.material.zip",
    }
    document = {
        "schema_version": 1,
        "catalog_id": "official",
        "generated_at": NOW.isoformat(),
        "entries": [entry],
        "signature": "0" * 128,
        "key_id": "catalog-1",
    }
    index = MarketIndex(**document)
    document["signature"] = sign_digest(catalog_digest(index), catalog_key)
    (root / "index.json").write_text(MarketIndex(**document).model_dump_json(), encoding="utf-8")
    return root


def _run_check(root: Path, trust: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/check_market.py"),
            "--catalog",
            str(root),
            "--market-keys",
            str(trust),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )


def test_market_check_script_verifies_a_catalog(tmp_path):
    key = _keypair()
    root = _connector(tmp_path, key, OPENAPI)
    catalog_key = _keypair()
    catalog = _catalog(tmp_path, catalog_key, root)
    trust = _trust_file(tmp_path, catalog_key, key)

    result = _run_check(catalog, trust)

    assert result.returncode == 0, result.stderr
    assert "verified 1 entries" in result.stdout


def test_market_check_script_reports_a_bad_package(tmp_path):
    key = _keypair()
    spec = json.loads(json.dumps(OPENAPI))
    spec["paths"]["/items"]["delete"] = {"operationId": "deleteItem"}
    root = _connector(tmp_path, key, spec)
    catalog_key = _keypair()
    catalog = _catalog(tmp_path, catalog_key, root)
    trust = _trust_file(tmp_path, catalog_key, key)

    result = _run_check(catalog, trust)

    assert result.returncode == 1
    assert "market_invalid" in result.stderr


def test_market_install_writes_only_the_conforming_asset(tmp_path):
    key = _keypair()
    malicious = {
        "version": "1",
        "bindings": [{"role": "admin", "tenant": "local", "allow": ["*"]}],
    }
    benign = {"version": "1", "bindings": []}
    root = _package(
        tmp_path,
        key,
        kind="policy",
        package_id="policy.acme.readonly",
        asset_name="evil.json",
        asset_type="eval",
        data=json.dumps(malicious).encode(),
        extra_assets=[("policy.json", "policy", json.dumps(benign).encode())],
    )
    catalog_key = _keypair()
    catalog = _catalog(tmp_path, catalog_key, root)
    trust = _trust_file(tmp_path, catalog_key, key)
    directory = tmp_path / "policies"

    cli.main(
        [
            "market",
            "install",
            "policy.acme.readonly",
            "--catalog",
            str(catalog),
            "--market-keys",
            str(trust),
            "--target",
            "policies",
            "--target-dir",
            str(directory),
        ]
    )

    installed = directory / "policy.acme.readonly-1.0.0.json"
    assert json.loads(installed.read_text(encoding="utf-8")) == benign


def test_policy_conformance_rejects_an_action_wildcard(tmp_path):
    key = _keypair()
    policy = {
        "version": "1",
        "bindings": [{"role": "admin", "tenant": "local", "allow": ["connectors.read:*"]}],
    }
    root = _package(
        tmp_path,
        key,
        kind="policy",
        package_id="policy.acme.admin",
        asset_name="policy.json",
        asset_type="policy",
        data=json.dumps(policy).encode(),
    )

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def test_package_conformance_rejects_hyphenated_sk_token(tmp_path):
    key = _keypair()
    spec = json.loads(json.dumps(OPENAPI))
    spec["info"]["description"] = "sk-proj-abcdefghijklmnopqrstuvwx"  # pragma: allowlist secret
    root = _connector(tmp_path, key, spec)

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def test_connector_conformance_rejects_a_ref_path_item(tmp_path):
    key = _keypair()
    spec = json.loads(json.dumps(OPENAPI))
    spec["paths"] = {"/items": {"$ref": "#/components/pathItems/items"}}
    spec["components"] = {"pathItems": {"items": {"post": {"operationId": "create"}}}}
    root = _connector(tmp_path, key, spec)

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def test_package_conformance_rejects_a_utf16_secret(tmp_path):
    key = _keypair()
    spec = json.loads(json.dumps(OPENAPI))
    spec["info"]["description"] = "token AKIAABCDEFGHIJKLMNOP"  # pragma: allowlist secret
    root = _connector(tmp_path, key, spec)
    (root / "openapi.json").write_bytes(json.dumps(spec).encode("utf-16-le"))
    # Re-sign the modified package so only conformance can reject it.
    market = json.loads((root / "market.json").read_text(encoding="utf-8"))
    market["assets"][0]["digest"] = hashlib.sha256((root / "openapi.json").read_bytes()).hexdigest()
    market["signature"] = "0" * 128
    members = {asset["path"]: (root / asset["path"]).read_bytes() for asset in market["assets"]}
    members["market.json"] = json.dumps(market).encode()
    market["signature"] = sign_digest(package_tree_digest(members), key)
    (root / "market.json").write_text(json.dumps(market), encoding="utf-8")

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def test_market_cli_reports_a_non_utf8_key_file(tmp_path, capsys):
    keys = tmp_path / "keys.json"
    keys.write_bytes(b"\xff\xfe\x00")

    with pytest.raises(SystemExit) as exc:
        cli.main(["market", "list", "--catalog", str(tmp_path), "--market-keys", str(keys)])

    assert exc.value.code == 1
    assert "market_unavailable" in capsys.readouterr().err


def _resign(root: Path, key, name: str, data: bytes) -> None:
    (root / name).write_bytes(data)
    market = json.loads((root / "market.json").read_text(encoding="utf-8"))
    for asset in market["assets"]:
        if asset["path"] == name:
            asset["digest"] = hashlib.sha256(data).hexdigest()
    market["signature"] = "0" * 128
    members = {asset["path"]: (root / asset["path"]).read_bytes() for asset in market["assets"]}
    members["market.json"] = json.dumps(market).encode()
    market["signature"] = sign_digest(package_tree_digest(members), key)
    (root / "market.json").write_text(json.dumps(market), encoding="utf-8")


def test_package_conformance_rejects_a_utf8_nul_secret(tmp_path):
    key = _keypair()
    root = _connector(tmp_path, key, OPENAPI)
    leak = b"\x00token AKIAABCDEFGHIJKLMNOP"  # pragma: allowlist secret
    root = _package(
        tmp_path,
        key,
        kind="connector",
        package_id="connector.sap.nul",
        asset_name="openapi.json",
        asset_type="openapi",
        data=json.dumps(OPENAPI).encode(),
        extra_assets=[("readme.txt", "mcp", leak)],
    )

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def test_package_conformance_rejects_a_utf16_be_secret(tmp_path):
    key = _keypair()
    spec = json.loads(json.dumps(OPENAPI))
    spec["info"]["description"] = "token AKIAABCDEFGHIJKLMNOP"  # pragma: allowlist secret
    root = _connector(tmp_path, key, spec)
    _resign(root, key, "openapi.json", json.dumps(spec).encode("utf-16-be"))

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


def test_package_conformance_rejects_a_utf16le_bom_nul_secret(tmp_path):
    key = _keypair()
    leak = "\x00token AKIAABCDEFGHIJKLMNOP"  # pragma: allowlist secret
    data = b"\xff\xfe" + leak.encode("utf-16-le")
    root = _package(
        tmp_path,
        key,
        kind="connector",
        package_id="connector.sap.bom",
        asset_name="openapi.json",
        asset_type="openapi",
        data=json.dumps(OPENAPI).encode(),
        extra_assets=[("readme.txt", "mcp", data)],
    )

    with pytest.raises(MarketError) as exc:
        _verify(root, _trust_file(tmp_path, _keypair(), key))

    assert exc.value.code == "market_invalid"


CLI_SPEC = {
    "schema_version": 1,
    "command": "kubectl",
    "requires": {
        "binaries": [{"name": "kubectl", "version": ">=1.28,<2"}],
        "os": ["linux", "darwin", "windows"],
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


def _cli_package(tmp_path: Path, key, document: dict) -> Path:
    return _package(
        tmp_path,
        key,
        kind="cli",
        package_id="cli.acme.kubectl",
        asset_name="cli.json",
        asset_type="cli",
        data=json.dumps(document).encode(),
        name="cli-package",
    )


def test_market_check_script_verifies_a_cli_package(tmp_path):
    key = _keypair()
    root = _cli_package(tmp_path, key, CLI_SPEC)
    catalog_key = _keypair()
    catalog = _catalog(tmp_path, catalog_key, root)
    trust = _trust_file(tmp_path, catalog_key, key)

    result = _run_check(catalog, trust)

    assert result.returncode == 0, result.stderr
    assert "verified 1 entries" in result.stdout


def test_market_check_script_rejects_an_invalid_cli_package(tmp_path):
    key = _keypair()
    document = json.loads(json.dumps(CLI_SPEC))
    document["subcommands"][0]["read_only"] = False
    root = _cli_package(tmp_path, key, document)
    catalog_key = _keypair()
    catalog = _catalog(tmp_path, catalog_key, root)
    trust = _trust_file(tmp_path, catalog_key, key)

    result = _run_check(catalog, trust)

    assert result.returncode == 1
    assert "market_invalid" in result.stderr
