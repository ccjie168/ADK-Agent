"""SLICE-392: per-target-dir install lock and multi-writer hints (ADR-0062)."""

from __future__ import annotations

import asyncio
import errno
import hashlib
import json
import os
import socket
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from google.adk.agents import LlmAgent

from adk_agent import cli
from adk_agent.audit import ListAuditSink
from adk_agent.console import build_console_app
from adk_agent.core.market import (
    MarketError,
    MarketIndex,
    MarketIndexEntry,
    catalog_digest,
    package_tree_digest,
)
from adk_agent.registry import FileConnectorStore
from adk_agent.registry import market as market_module
from adk_agent.registry.market import (
    MarketTrust,
    install_market_package,
    load_market_package,
    verify_market_index,
    write_market_bundle,
)
from adk_agent.registry.signing import sign_digest

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)
AUTH = {"Authorization": "Bearer secret"}
OPENAPI = (
    b'{"openapi": "3.0.0", "info": {"title": "sap", "version": "1"}, '
    b'"servers": [{"url": "https://sap.example.com"}], '
    b'"paths": {"/items": {"get": {"operationId": "listItems"}}}}'
)
TEMPLATE = Path("templates/scenarios/support-ticket.json").read_bytes()
POSIX_ONLY = pytest.mark.skipif(os.name == "nt", reason="POSIX advisory locks only")

REPO_ROOT = Path(__file__).resolve().parents[1]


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
    kind: str = "template",
    package_id: str = "template.acme.ticket",
    version: str = "1.0.0",
    asset_name: str = "scenario.json",
    asset_type: str = "template",
    data: bytes = TEMPLATE,
) -> Path:
    root = tmp_path / f"{package_id}-{version}"
    root.mkdir(parents=True)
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
    market["signature"] = sign_digest(package_tree_digest(members), key)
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


def _catalog(tmp_path: Path, catalog_key, publisher_key, specs: list[dict]) -> Path:
    root = tmp_path / "catalog"
    root.mkdir()
    entries = []
    for index, spec in enumerate(specs):
        spec = {"package_id": f"template.acme.pkg{index}", **spec}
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


def _loaded(tmp_path: Path, key, **kwargs) -> tuple[MarketIndexEntry, object]:
    package = _package(tmp_path, key, **kwargs)
    loaded = load_market_package(package)
    market = loaded.package
    entry = MarketIndexEntry(
        id=market.id,
        kind=market.kind,
        version=market.version,
        owner=market.owner,
        summary=market.description,
        platform=market.platform,
        permissions={"read_only": True},
        data_classes=market.data_classes,
        risk_level=market.risk_level,
        package_digest=loaded.package_digest,
        package_path=f"packages/{market.id}-{market.version}.zip",
    )
    return entry, loaded


def _install(entry, loaded, target_dir: Path):
    return asyncio.run(
        install_market_package(entry, loaded, target="templates", target_dir=target_dir)
    )


def test_concurrent_installs_serialize_without_lost_update(tmp_path, monkeypatch):
    publisher = _keypair()
    left = _loaded(
        tmp_path / "left",
        publisher,
        kind="connector",
        package_id="connector.acme.left",
        asset_name="openapi.json",
        asset_type="openapi",
        data=OPENAPI,
    )
    right = _loaded(
        tmp_path / "right",
        publisher,
        kind="connector",
        package_id="connector.acme.right",
        asset_name="openapi.json",
        asset_type="openapi",
        data=OPENAPI,
    )
    real_connector = market_module._install_connector

    async def slow_connector(directory, package, files, force):
        # Force both writers to interleave around the awaited connector import.
        await asyncio.sleep(0.05)
        return await real_connector(directory, package, files, force)

    monkeypatch.setattr(market_module, "_install_connector", slow_connector)
    target_dir = tmp_path / "connectors"

    async def run_both():
        await asyncio.gather(
            install_market_package(left[0], left[1], target="connectors", target_dir=target_dir),
            install_market_package(right[0], right[1], target="connectors", target_dir=target_dir),
        )

    asyncio.run(run_both())

    state = json.loads((target_dir / ".market/installed.json").read_text(encoding="utf-8"))
    assert set(state) == {"connector.acme.left", "connector.acme.right"}


def test_lock_timeout_fails_closed_without_writes(tmp_path, monkeypatch):
    publisher = _keypair()
    entry, loaded = _loaded(tmp_path, publisher)
    target_dir = tmp_path / "templates"
    target_dir.mkdir()
    monkeypatch.setattr(market_module, "LOCK_TIMEOUT_SECONDS", 0.1)
    held = market_module._process_lock_for(target_dir)
    assert held.acquire(blocking=False)
    try:
        with pytest.raises(MarketError) as raised:
            _install(entry, loaded, target_dir)
    finally:
        held.release()

    assert raised.value.code == "market_lock_timeout"
    assert not (target_dir / "template.acme.ticket-1.0.0.json").exists()
    assert not (target_dir / ".market/installed.json").exists()


def test_unsupported_lock_backend_fails_closed(tmp_path, monkeypatch):
    publisher = _keypair()
    entry, loaded = _loaded(tmp_path, publisher)
    target_dir = tmp_path / "templates"
    monkeypatch.setattr(market_module, "LOCK_TIMEOUT_SECONDS", 0.1)

    def unsupported(fd):
        raise OSError(errno.ENOTSUP, "advisory locks are not supported")

    monkeypatch.setattr(market_module, "_try_os_lock", unsupported)

    with pytest.raises(MarketError) as raised:
        _install(entry, loaded, target_dir)

    assert raised.value.code == "market_lock_unavailable"
    assert not (target_dir / "template.acme.ticket-1.0.0.json").exists()
    assert not (target_dir / ".market/installed.json").exists()


POSIX_HOLDER = """
import fcntl
import sys
import time

handle = open(sys.argv[1], "a+b")
fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
print("locked", flush=True)
time.sleep(float(sys.argv[2]))
"""


@POSIX_ONLY
def test_posix_lock_timeout_across_processes(tmp_path, monkeypatch):
    publisher = _keypair()
    entry, loaded = _loaded(tmp_path, publisher)
    target_dir = tmp_path / "templates"
    state_dir = target_dir / ".market"
    state_dir.mkdir(parents=True)
    lock_path = state_dir / "install.lock"
    lock_path.touch()

    holder = subprocess.Popen(
        [sys.executable, "-c", POSIX_HOLDER, str(lock_path), "10"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline().strip() == "locked"
        monkeypatch.setattr(market_module, "LOCK_TIMEOUT_SECONDS", 0.2)
        with pytest.raises(MarketError) as raised:
            _install(entry, loaded, target_dir)
    finally:
        holder.kill()
        holder.wait(timeout=10)

    assert raised.value.code == "market_lock_timeout"
    assert not (target_dir / "template.acme.ticket-1.0.0.json").exists()
    assert not (state_dir / "installed.json").exists()


@POSIX_ONLY
def test_posix_concurrent_cli_installs_keep_every_entry(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    ids = [f"template.acme.pkg{index}" for index in range(4)]
    root = _catalog(
        tmp_path, catalog_key, publisher_key, [{"package_id": package_id} for package_id in ids]
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    target_dir = tmp_path / "templates"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    command = [
        sys.executable,
        "-m",
        "adk_agent.cli",
        "market",
        "install",
        "--catalog",
        str(root),
        "--market-keys",
        str(keys),
        "--target",
        "templates",
        "--target-dir",
        str(target_dir),
    ]
    processes = [
        subprocess.Popen(
            command + [package_id],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            text=True,
        )
        for package_id in ids
    ]
    for process in processes:
        stdout, stderr = process.communicate(timeout=120)
        assert process.returncode == 0, stderr or stdout

    state = json.loads((target_dir / ".market/installed.json").read_text(encoding="utf-8"))
    assert set(state) == set(ids)


def test_state_meta_records_the_writer(tmp_path):
    publisher = _keypair()
    entry, loaded = _loaded(tmp_path, publisher)
    target_dir = tmp_path / "templates"

    _install(entry, loaded, target_dir)

    installed = (target_dir / ".market/installed.json").read_bytes()
    meta = json.loads((target_dir / ".market/state.meta.json").read_text(encoding="utf-8"))
    assert meta["schema_version"] == 1
    assert meta["writer"]["host"] == socket.gethostname()
    assert meta["writer"]["pid"] == os.getpid()
    assert meta["writer"]["tool"] == "adk-agent"
    assert datetime.fromisoformat(meta["written_at"])
    assert meta["state_digest"] == hashlib.sha256(installed).hexdigest()


def _write_meta(target_dir: Path, *, host: str, state_digest: str) -> None:
    state_dir = target_dir / ".market"
    state_dir.mkdir(parents=True, exist_ok=True)
    meta = {
        "schema_version": 1,
        "writer": {"host": host, "pid": 1, "tool": "adk-agent"},
        "written_at": NOW.isoformat(),
        "state_digest": state_digest,
    }
    (state_dir / "state.meta.json").write_text(json.dumps(meta), encoding="utf-8")


EMPTY_STATE_DIGEST = hashlib.sha256(b"{}\n").hexdigest()


def test_state_meta_multi_writer_only_logs(tmp_path, caplog):
    publisher = _keypair()
    entry, loaded = _loaded(tmp_path, publisher)
    target_dir = tmp_path / "templates"
    _write_meta(target_dir, host="another-host", state_digest=EMPTY_STATE_DIGEST)

    with caplog.at_level("WARNING", logger="adk_agent.registry.market"):
        _install(entry, loaded, target_dir)

    assert "market.state_multi_writer" in caplog.text
    assert (target_dir / "template.acme.ticket-1.0.0.json").exists()
    state = json.loads((target_dir / ".market/installed.json").read_text(encoding="utf-8"))
    assert state == {"template.acme.ticket": "1.0.0"}


def test_state_meta_digest_mismatch_only_logs(tmp_path, caplog):
    publisher = _keypair()
    entry, loaded = _loaded(tmp_path, publisher)
    target_dir = tmp_path / "templates"
    _write_meta(
        target_dir,
        host=socket.gethostname(),
        state_digest="0" * 64,
    )

    with caplog.at_level("WARNING", logger="adk_agent.registry.market"):
        _install(entry, loaded, target_dir)

    assert "market.state_meta_mismatch" in caplog.text
    assert (target_dir / "template.acme.ticket-1.0.0.json").exists()


def test_import_bundle_summary_reports_partial_failure(tmp_path, capsys):
    catalog_key, publisher_key = _keypair(), _keypair()
    root = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {"package_id": "template.acme.first"},
            {"package_id": "template.acme.second"},
        ],
    )
    keys = _keys_file(tmp_path, catalog_key, publisher_key)
    trust = _trust(catalog_key, publisher_key)
    catalog = verify_market_index(root, trust)
    bundle = write_market_bundle(catalog, trust, tmp_path / "bundle.zip")
    target_dir = tmp_path / "templates"
    target_dir.mkdir()
    # Make the second package fail on the existing-file check without --force.
    (target_dir / "template.acme.second-1.0.0.json").write_text("{}", encoding="utf-8")

    with pytest.raises(SystemExit) as raised:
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
                str(target_dir),
                "--json",
            ]
        )

    assert raised.value.code == 1
    captured = capsys.readouterr()
    summary = json.loads(captured.out.strip().splitlines()[-1])
    assert summary["ok"] is False
    assert summary["imported"] == 1
    assert [item["id"] for item in summary["succeeded"]] == ["template.acme.first"]
    assert [item["id"] for item in summary["failed"]] == ["template.acme.second"]
    assert summary["failed"][0]["error"] == "market_invalid"
    assert (target_dir / "template.acme.first-1.0.0.json").exists()


def _console_app(tmp_path, catalog: Path, trust: MarketTrust):
    return build_console_app(
        {"probe": LlmAgent(name="probe", model="gemini-2.5-pro", instruction="x")},
        auth_token="secret",
        roles=["admin"],
        connectors=FileConnectorStore(tmp_path / "connectors"),
        market_catalog=str(catalog),
        market_trust=trust,
        market_install_dir=str(tmp_path / "connectors"),
        audit_sink=ListAuditSink(),
    )


def _console_catalog(tmp_path):
    catalog_key, publisher_key = _keypair(), _keypair()
    catalog = _catalog(
        tmp_path,
        catalog_key,
        publisher_key,
        [
            {
                "package_id": "connector.sap.material",
                "kind": "connector",
                "asset_name": "openapi.json",
                "asset_type": "openapi",
                "data": OPENAPI,
            }
        ],
    )
    return catalog, _trust(catalog_key, publisher_key)


def _console_install_status(tmp_path, monkeypatch, code: str) -> tuple[int, dict]:
    catalog, trust = _console_catalog(tmp_path)

    async def fail(*args, **kwargs):
        raise MarketError(code, "lock failure")

    monkeypatch.setattr("adk_agent.console.install_market_package", fail)
    app = _console_app(tmp_path, catalog, trust)
    with TestClient(app) as client:
        response = client.post(
            "/api/market/install",
            json={"id": "connector.sap.material"},
            headers=AUTH,
        )
    return response.status_code, response.json()


def test_console_market_lock_timeout_maps_to_409(tmp_path, monkeypatch):
    status, body = _console_install_status(tmp_path, monkeypatch, "market_lock_timeout")
    assert status == 409
    assert body == {"error": "market_lock_timeout"}


def test_console_market_lock_unavailable_maps_to_503(tmp_path, monkeypatch):
    status, body = _console_install_status(tmp_path, monkeypatch, "market_lock_unavailable")
    assert status == 503
    assert body == {"error": "market_lock_unavailable"}


# SLICE-397: lock-acquisition hardening (single deadline, cancellation, classification).


class _FakeClock:
    """Deterministic clock so the shared 30s-budget test never sleeps for real."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(seconds, 0.0)


class _FakeProcessLock:
    def __init__(self, clock: _FakeClock, wait: float) -> None:
        self._clock = clock
        self._wait = wait
        self.held = False

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        self._clock.now += self._wait
        self.held = True
        return True

    def release(self) -> None:
        self.held = False


def _busy_errno() -> int:
    # msvcrt.locking reports cross-process contention as EACCES; flock uses EAGAIN.
    return errno.EACCES if os.name == "nt" else errno.EAGAIN


def test_process_and_os_lock_wait_share_one_deadline(tmp_path, monkeypatch):
    publisher = _keypair()
    entry, loaded = _loaded(tmp_path, publisher)
    target_dir = tmp_path / "templates"
    clock = _FakeClock()
    fake_lock = _FakeProcessLock(clock, wait=0.8)

    monkeypatch.setattr(
        market_module,
        "time",
        SimpleNamespace(monotonic=clock.monotonic, sleep=clock.sleep),
    )
    monkeypatch.setattr(market_module, "_process_lock_for", lambda target: fake_lock)
    monkeypatch.setattr(market_module, "LOCK_TIMEOUT_SECONDS", 1.0)

    def always_busy(fd):
        raise OSError(_busy_errno(), "lock is busy")

    monkeypatch.setattr(market_module, "_try_os_lock", always_busy)

    start = clock.now
    with pytest.raises(MarketError) as raised:
        _install(entry, loaded, target_dir)

    elapsed = clock.now - start
    assert raised.value.code == "market_lock_timeout"
    # 0.8s on the in-process lock leaves only 0.2s of the shared 1.0s budget for
    # the OS lock. The old two-deadline code would spend a fresh 1.0s (=> ~1.8s).
    assert elapsed <= 1.0 + 0.35
    assert elapsed >= 0.9
    assert not (target_dir / "template.acme.ticket-1.0.0.json").exists()
    assert not (target_dir / ".market/installed.json").exists()


def test_cancelled_acquisition_releases_locks_and_allows_reinstall(tmp_path, monkeypatch):
    publisher = _keypair()
    entry, loaded = _loaded(tmp_path, publisher)
    target_dir = tmp_path / "templates"
    process_lock = market_module._process_lock_for(target_dir)
    assert process_lock.acquire(blocking=False)
    monkeypatch.setattr(market_module, "LOCK_TIMEOUT_SECONDS", 0.5)

    async def scenario():
        task = asyncio.create_task(
            install_market_package(entry, loaded, target="templates", target_dir=target_dir)
        )
        await asyncio.sleep(0.1)  # worker is now blocked on the held process lock
        task.cancel()
        await asyncio.sleep(0)  # let the cancellation reach the acquisition await
        process_lock.release()  # unblock the worker so a leaked acquire can surface
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    # The cancelled acquisition must not leave the in-process lock held.
    assert not process_lock.locked()
    assert not (target_dir / "template.acme.ticket-1.0.0.json").exists()
    assert not (target_dir / ".market/installed.json").exists()

    # A later install on the same target must not be blocked by a leaked lock.
    monkeypatch.setattr(market_module, "LOCK_TIMEOUT_SECONDS", 5.0)
    _install(entry, loaded, target_dir)
    assert (target_dir / "template.acme.ticket-1.0.0.json").exists()


def test_lock_error_classification_is_platform_specific():
    classify = market_module._is_lock_busy_error
    assert classify(OSError(errno.EPERM, "permission")) is False
    assert classify(OSError(errno.ENOLCK, "no locks")) is False
    assert classify(OSError(errno.ENOTSUP, "unsupported")) is False
    if os.name == "nt":
        # msvcrt.locking(LK_NBLCK) contention is EACCES (errno 13) on Windows.
        assert classify(OSError(errno.EACCES, "msvcrt contention")) is True
    else:
        assert classify(OSError(errno.EACCES, "permission")) is False
        assert classify(OSError(errno.EAGAIN, "flock contention")) is True


@pytest.mark.parametrize("code", [errno.EPERM, errno.ENOLCK, errno.ENOTSUP])
def test_permission_and_unsupported_lock_errors_map_to_unavailable(tmp_path, monkeypatch, code):
    publisher = _keypair()
    entry, loaded = _loaded(tmp_path, publisher)
    target_dir = tmp_path / "templates"
    monkeypatch.setattr(market_module, "LOCK_TIMEOUT_SECONDS", 0.1)

    def unsupported(fd):
        raise OSError(code, os.strerror(code))

    monkeypatch.setattr(market_module, "_try_os_lock", unsupported)

    with pytest.raises(MarketError) as raised:
        _install(entry, loaded, target_dir)

    assert raised.value.code == "market_lock_unavailable"
    assert not (target_dir / "template.acme.ticket-1.0.0.json").exists()
    assert not (target_dir / ".market/installed.json").exists()


@POSIX_ONLY
def test_posix_flock_permission_error_maps_to_unavailable(tmp_path, monkeypatch):
    publisher = _keypair()
    entry, loaded = _loaded(tmp_path, publisher)
    target_dir = tmp_path / "templates"
    monkeypatch.setattr(market_module, "LOCK_TIMEOUT_SECONDS", 0.1)

    def permission(fd):
        raise OSError(errno.EACCES, "permission denied")

    monkeypatch.setattr(market_module, "_try_os_lock", permission)

    with pytest.raises(MarketError) as raised:
        _install(entry, loaded, target_dir)

    assert raised.value.code == "market_lock_unavailable"
    assert not (target_dir / "template.acme.ticket-1.0.0.json").exists()


def test_lock_file_byte_matches_documented_platform_behavior(tmp_path):
    publisher = _keypair()
    entry, loaded = _loaded(tmp_path, publisher)
    target_dir = tmp_path / "templates"

    _install(entry, loaded, target_dir)

    lock_path = target_dir / ".market/install.lock"
    assert lock_path.exists()
    # POSIX flock needs no byte; Windows msvcrt locks a one-byte range.
    assert lock_path.stat().st_size == (1 if os.name == "nt" else 0)
