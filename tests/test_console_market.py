"""SLICE-377: the console browses a signed market and installs connectors."""

from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent.audit import ListAuditSink
from adk_agent.console import build_console_app
from adk_agent.core.market import (
    MarketIndex,
    MarketRevocations,
    catalog_digest,
    package_tree_digest,
    revocation_digest,
)
from adk_agent.registry import FileConnectorStore
from adk_agent.registry.market import MarketTrust, load_market_package
from adk_agent.registry.signing import sign_digest

AUTH = {"Authorization": "Bearer secret"}
NOW = datetime(2026, 12, 7, tzinfo=timezone.utc)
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


def _trust(catalog_key, publisher_key) -> MarketTrust:
    return MarketTrust.from_json(
        json.dumps(
            {
                "catalogs": {"official": {"catalog-1": _public_hex(catalog_key)}},
                "publishers": {"market-1": _public_hex(publisher_key)},
            }
        )
    )


def _package(
    tmp_path: Path,
    key,
    *,
    kind: str = "connector",
    package_id: str = "connector.sap.material",
    version: str = "1.0.0",
    asset_name: str = "openapi.json",
    asset_type: str = "openapi",
    data: bytes = OPENAPI,
) -> Path:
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


def _entry(package: Path) -> dict:
    loaded = load_market_package(package)
    market = loaded.package
    return {
        "id": market.id,
        "kind": market.kind,
        "version": market.version,
        "owner": market.owner,
        "summary": market.description,
        "platform": {"min": market.platform.min, "max": market.platform.max},
        "permissions": {"read_only": True},
        "data_classes": market.data_classes,
        "risk_level": market.risk_level,
        "package_digest": loaded.package_digest,
        "package_path": f"packages/{market.id}-{market.version}.zip",
    }


def _signed_index(catalog_key, entries: list[dict]) -> MarketIndex:
    document = {
        "schema_version": 1,
        "catalog_id": "official",
        "generated_at": NOW.isoformat(),
        "entries": entries,
        "signature": "0" * 128,
        "key_id": "catalog-1",
    }
    signature = sign_digest(catalog_digest(MarketIndex(**document)), catalog_key)
    return MarketIndex(**{**document, "signature": signature})


def _catalog(tmp_path: Path, catalog_key, publisher_key, specs: list[dict] | None = None) -> Path:
    root = tmp_path / "catalog"
    root.mkdir()
    entries = []
    for spec in specs or [{}]:
        package = _package(tmp_path, publisher_key, **spec)
        target = root / f"packages/{package.name}.zip"
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(package.rglob("*")):
                if path.is_file():
                    archive.write(path, path.relative_to(package).as_posix())
        entries.append(_entry(package))
    (root / "index.json").write_text(_signed_index(catalog_key, entries).model_dump_json())
    return root


def _app(tmp_path, *, catalog=None, trust=None, connectors=True, roles=("admin",), audit=None):
    catalog_dir = str(tmp_path / "connectors") if connectors else None
    return build_console_app(
        {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")},
        auth_token="secret",
        roles=list(roles),
        connectors=FileConnectorStore(tmp_path / "connectors") if connectors else None,
        market_catalog=catalog,
        market_trust=trust,
        market_install_dir=catalog_dir,
        audit_sink=audit,
    )


def test_console_market_catalog_requires_configuration(tmp_path):
    with TestClient(_app(tmp_path)) as client:
        listed = client.get("/api/market/catalog", headers=AUTH)

    assert listed.status_code == 404
    assert listed.json() == {"error": "market_not_configured"}


def test_console_market_catalog_lists_verified_entries(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(tmp_path, catalog_key, publisher_key)
    app = _app(tmp_path, catalog=str(catalog), trust=_trust(catalog_key, publisher_key))
    viewer = _app(
        tmp_path / "viewer",
        catalog=str(catalog),
        trust=_trust(catalog_key, publisher_key),
        roles=("requester",),
    )

    with TestClient(app) as client:
        listed = client.get("/api/market/catalog", headers=AUTH)
    with TestClient(viewer) as client:
        denied = client.get("/api/market/catalog", headers=AUTH)

    assert listed.status_code == 200
    payload = listed.json()
    assert payload["catalog_id"] == "official"
    assert [entry["id"] for entry in payload["entries"]] == ["connector.sap.material"]
    assert "package_path" not in payload["entries"][0]
    assert denied.status_code == 403
    assert denied.json() == {"error": "forbidden"}


def test_console_market_catalog_rejects_an_untrusted_index(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(tmp_path, catalog_key, publisher_key)
    other_key = _keypair()
    app = _app(tmp_path, catalog=str(catalog), trust=_trust(other_key, publisher_key))

    with TestClient(app) as client:
        listed = client.get("/api/market/catalog", headers=AUTH)

    assert listed.status_code == 403
    assert listed.json() == {"error": "market_untrusted"}
    assert "entries" not in listed.json()


def test_console_market_install_registers_a_disabled_connector(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(tmp_path, catalog_key, publisher_key)
    store_root = tmp_path / "connectors"
    sink = ListAuditSink()
    app = _app(
        tmp_path,
        catalog=str(catalog),
        trust=_trust(catalog_key, publisher_key),
        audit=sink,
    )

    with TestClient(app) as client:
        installed = client.post(
            "/api/market/install",
            json={"id": "connector.sap.material"},
            headers=AUTH,
        )
        listed = client.get("/api/connectors?tenant=local", headers=AUTH)

    assert installed.status_code == 201
    assert installed.json() == {
        "id": "connector.sap.material",
        "version": "1.0.0",
        "connector_id": "connector.sap.material",
    }
    [record] = listed.json()
    assert record["connector_id"] == "connector.sap.material"
    assert record["enabled"] is False
    state = json.loads((store_root / ".market/installed.json").read_text())
    assert state["connector.sap.material"] == "1.0.0"
    [event] = [item for item in sink.recent() if item.action == "market.install"]
    assert event.target == "official/connector.sap.material@1.0.0"
    assert event.status == "ok"


def test_console_market_install_rejects_a_non_connector(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [{"kind": "template", "package_id": "template.contract.review"}],
    )
    app = _app(tmp_path, catalog=str(catalog), trust=_trust(catalog_key, publisher_key))

    with TestClient(app) as client:
        installed = client.post(
            "/api/market/install",
            json={"id": "template.contract.review"},
            headers=AUTH,
        )

    assert installed.status_code == 400
    assert installed.json() == {"error": "market_invalid"}


def test_console_market_install_requires_a_file_store(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(tmp_path, catalog_key, publisher_key)
    app = _app(
        tmp_path,
        catalog=str(catalog),
        trust=_trust(catalog_key, publisher_key),
        connectors=False,
    )

    with TestClient(app) as client:
        installed = client.post(
            "/api/market/install",
            json={"id": "connector.sap.material"},
            headers=AUTH,
        )

    assert installed.status_code == 400
    assert installed.json() == {"error": "market_install_requires_file_store"}


def test_console_market_install_requires_force_to_replace(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(tmp_path, catalog_key, publisher_key)
    app = _app(tmp_path, catalog=str(catalog), trust=_trust(catalog_key, publisher_key))

    with TestClient(app) as client:
        first = client.post(
            "/api/market/install", json={"id": "connector.sap.material"}, headers=AUTH
        )
        second = client.post(
            "/api/market/install", json={"id": "connector.sap.material"}, headers=AUTH
        )
        forced = client.post(
            "/api/market/install",
            json={"id": "connector.sap.material", "force": True},
            headers=AUTH,
        )

    assert first.status_code == 201
    assert second.status_code == 400
    assert second.json() == {"error": "market_invalid"}
    assert forced.status_code == 201


def test_console_market_errors_map_to_status_codes(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    missing = _app(
        tmp_path,
        catalog=str(tmp_path / "absent"),
        trust=_trust(catalog_key, publisher_key),
    )
    with TestClient(missing) as client:
        unavailable = client.get("/api/market/catalog", headers=AUTH)

    denied_app = _app(tmp_path, catalog=str(tmp_path / "absent"), trust=None)
    with TestClient(denied_app) as client:
        not_configured = client.get("/api/market/catalog", headers=AUTH)

    assert unavailable.status_code == 502
    assert unavailable.json() == {"error": "market_unavailable"}
    assert not_configured.status_code == 404
    assert not_configured.json() == {"error": "market_not_configured"}


def _write_revocations(
    catalog: Path,
    key,
    entries: list[dict],
    *,
    catalog_id: str = "official",
    key_id: str = "catalog-1",
) -> Path:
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
    path = catalog / "revocations.json"
    path.write_text(MarketRevocations(**document).model_dump_json(), encoding="utf-8")
    return path


def _revoke(catalog: Path, key, *versions: str) -> Path:
    return _write_revocations(
        catalog,
        key,
        [
            {
                "id": "connector.sap.material",
                "version": version,
                "reason": "malicious connector",
            }
            for version in versions
        ],
    )


def _store_root(tmp_path: Path) -> Path:
    return tmp_path / "connectors"


def _assert_nothing_installed(tmp_path: Path) -> None:
    root = _store_root(tmp_path)
    assert not (root / "connector.sap.material.json").exists()
    assert not (root / ".market/installed.json").exists()


def test_console_market_catalog_hides_revoked_entries(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [{"version": "1.0.0"}, {"version": "2.0.0"}],
    )
    _revoke(catalog, catalog_key, "1.0.0")
    app = _app(tmp_path, catalog=str(catalog), trust=_trust(catalog_key, publisher_key))

    with TestClient(app) as client:
        listed = client.get("/api/market/catalog", headers=AUTH)

    assert listed.status_code == 200
    versions = [entry["version"] for entry in listed.json()["entries"]]
    assert versions == ["2.0.0"]


def test_console_market_revocation_tamper_fails_closed(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(tmp_path, catalog_key, publisher_key)
    path = _revoke(catalog, catalog_key, "1.0.0")
    document = json.loads(path.read_text(encoding="utf-8"))
    document["signature"] = ("1" if document["signature"][0] != "1" else "2") + "0" * 127
    path.write_text(json.dumps(document), encoding="utf-8")
    sink = ListAuditSink()
    app = _app(
        tmp_path,
        catalog=str(catalog),
        trust=_trust(catalog_key, publisher_key),
        audit=sink,
    )

    with TestClient(app) as client:
        listed = client.get("/api/market/catalog", headers=AUTH)
        installed = client.post(
            "/api/market/install", json={"id": "connector.sap.material"}, headers=AUTH
        )

    assert listed.status_code == 403
    assert listed.json() == {"error": "market_untrusted"}
    assert "entries" not in listed.json()
    assert installed.status_code == 403
    assert installed.json() == {"error": "market_untrusted"}
    _assert_nothing_installed(tmp_path)
    assert not [item for item in sink.recent() if item.action == "market.install"]


def test_console_market_revocation_malformed_fails_closed(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(tmp_path, catalog_key, publisher_key)
    (catalog / "revocations.json").write_text('{"schema_version": "bad"}', encoding="utf-8")
    app = _app(tmp_path, catalog=str(catalog), trust=_trust(catalog_key, publisher_key))

    with TestClient(app) as client:
        listed = client.get("/api/market/catalog", headers=AUTH)
        installed = client.post(
            "/api/market/install", json={"id": "connector.sap.material"}, headers=AUTH
        )

    assert listed.status_code == 400
    assert listed.json() == {"error": "market_invalid"}
    assert installed.status_code == 400
    assert installed.json() == {"error": "market_invalid"}
    _assert_nothing_installed(tmp_path)


def test_console_market_install_rejects_a_revoked_version(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(tmp_path, catalog_key, publisher_key)
    _revoke(catalog, catalog_key, "1.0.0")
    sink = ListAuditSink()
    app = _app(
        tmp_path,
        catalog=str(catalog),
        trust=_trust(catalog_key, publisher_key),
        audit=sink,
    )

    with TestClient(app) as client:
        installed = client.post(
            "/api/market/install", json={"id": "connector.sap.material"}, headers=AUTH
        )

    assert installed.status_code == 409
    assert installed.json() == {"error": "market_revoked"}
    _assert_nothing_installed(tmp_path)
    assert not [item for item in sink.recent() if item.action == "market.install"]


def test_console_market_install_refuses_revoked_highest_version(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [{"version": "1.0.0"}, {"version": "2.0.0"}],
    )
    _revoke(catalog, catalog_key, "2.0.0")
    app = _app(tmp_path, catalog=str(catalog), trust=_trust(catalog_key, publisher_key))

    with TestClient(app) as client:
        installed = client.post(
            "/api/market/install", json={"id": "connector.sap.material"}, headers=AUTH
        )

    assert installed.status_code == 409
    assert installed.json() == {"error": "market_revoked"}
    _assert_nothing_installed(tmp_path)


def test_console_market_install_keeps_existing_state_when_revoked(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [{"version": "1.0.0"}, {"version": "2.0.0"}],
    )
    app = _app(tmp_path, catalog=str(catalog), trust=_trust(catalog_key, publisher_key))
    root = _store_root(tmp_path)
    connector_path = root / "connector.sap.material.json"
    state_path = root / ".market/installed.json"

    with TestClient(app) as client:
        first = client.post(
            "/api/market/install",
            json={"id": "connector.sap.material", "version": "2.0.0"},
            headers=AUTH,
        )
        before = connector_path.read_bytes()
        state_before = state_path.read_bytes()

        _revoke(catalog, catalog_key, "2.0.0")
        forced = client.post(
            "/api/market/install",
            json={"id": "connector.sap.material", "version": "2.0.0", "force": True},
            headers=AUTH,
        )

        _revoke(catalog, catalog_key, "1.0.0", "2.0.0")
        downgraded = client.post(
            "/api/market/install",
            json={
                "id": "connector.sap.material",
                "version": "1.0.0",
                "force": True,
                "allow_downgrade": True,
            },
            headers=AUTH,
        )

    assert first.status_code == 201
    assert forced.status_code == 409
    assert forced.json() == {"error": "market_revoked"}
    assert downgraded.status_code == 409
    assert downgraded.json() == {"error": "market_revoked"}
    assert connector_path.read_bytes() == before
    assert state_path.read_bytes() == state_before
    assert json.loads(state_path.read_text())["connector.sap.material"] == "2.0.0"


def test_console_market_install_allows_unrevoked_with_revocations(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [{"version": "1.0.0"}, {"version": "2.0.0"}],
    )
    _revoke(catalog, catalog_key, "1.0.0")
    app = _app(tmp_path, catalog=str(catalog), trust=_trust(catalog_key, publisher_key))

    with TestClient(app) as client:
        installed = client.post(
            "/api/market/install", json={"id": "connector.sap.material"}, headers=AUTH
        )

    assert installed.status_code == 201
    assert installed.json()["version"] == "2.0.0"
    state = json.loads((_store_root(tmp_path) / ".market/installed.json").read_text())
    assert state["connector.sap.material"] == "2.0.0"


def test_console_market_vue_shows_revoked_error():
    web = Path(__file__).resolve().parents[1] / "web"
    source = (web / "src/views/MarketView.vue").read_text(encoding="utf-8")
    assert 'market_revoked: "该版本已被目录撤销，无法安装/升级。"' in source
    bundle = "".join(
        path.read_text(encoding="utf-8") for path in (web / "dist/assets").glob("*.js")
    )
    assert "该版本已被目录撤销" in bundle
