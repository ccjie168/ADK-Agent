"""Marketplace package loading and publisher trust (ADR-0059)."""

from __future__ import annotations

import asyncio
import errno
import hashlib
import io
import json
import logging
import os
import socket
import stat
import sys
import tempfile
import threading
import time
import zipfile
import zlib
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

from pydantic import ValidationError

from ..core.market import (
    MAX_COMPRESSION_RATIO,
    MAX_MEMBER_BYTES,
    MAX_MEMBERS,
    MAX_REVOCATIONS_BYTES,
    MAX_TOTAL_BYTES,
    MarketError,
    MarketIndex,
    MarketIndexEntry,
    MarketPackage,
    MarketRevocationEntry,
    MarketRevocations,
    catalog_digest,
    package_tree_digest,
    platform_supports,
    revocation_digest,
    safe_market_path,
)
from ..core.market_cli import CliToolSpec
from .signing import verify_digest

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LoadedMarketPackage:
    package: MarketPackage
    package_digest: str
    files: Mapping[str, bytes]


class MarketTrust:
    """Trusted keys grouped by role and catalog id."""

    def __init__(
        self,
        catalogs: Mapping[str, Mapping[str, bytes]],
        publishers: Mapping[str, bytes],
    ) -> None:
        self._catalogs = {catalog_id: dict(keys) for catalog_id, keys in catalogs.items()}
        self._publishers = dict(publishers)

    @classmethod
    def from_json(cls, text: str) -> MarketTrust:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            raise MarketError("market_invalid", "market keys must be a JSON object") from None
        if not isinstance(data, dict):
            raise MarketError("market_invalid", "market keys must be a JSON object")
        if set(data) != {"catalogs", "publishers"}:
            raise MarketError(
                "market_invalid",
                "market keys need exactly the 'catalogs' and 'publishers' groups",
            )
        catalogs_raw = data["catalogs"]
        publishers_raw = data["publishers"]
        if not isinstance(catalogs_raw, dict) or not isinstance(publishers_raw, dict):
            raise MarketError("market_invalid", "market key groups must be objects")
        catalogs: dict[str, dict[str, bytes]] = {}
        for catalog_id, group in catalogs_raw.items():
            if not isinstance(catalog_id, str) or not catalog_id:
                raise MarketError("market_invalid", "catalog ids must be non-empty strings")
            if not isinstance(group, dict):
                raise MarketError("market_invalid", "catalog key groups must be objects")
            catalogs[catalog_id] = {key_id: _key_bytes(value) for key_id, value in group.items()}
        publishers = {key_id: _key_bytes(value) for key_id, value in publishers_raw.items()}
        return cls(catalogs, publishers)

    def verify_publisher(self, digest: str, signature: str, key_id: str) -> None:
        key_bytes = self._publishers.get(key_id)
        if key_bytes is None:
            raise MarketError("market_untrusted", "publisher key id is not trusted")
        _verify_key(key_bytes, digest, signature, "publisher")

    def verify_catalog(self, catalog_id: str, digest: str, signature: str, key_id: str) -> None:
        group = self._catalogs.get(catalog_id)
        if group is None:
            raise MarketError("market_invalid", f"catalog {catalog_id!r} is not configured")
        key_bytes = group.get(key_id)
        if key_bytes is None:
            raise MarketError("market_untrusted", "catalog key id is not trusted")
        _verify_key(key_bytes, digest, signature, "catalog")


def _verify_key(key_bytes: bytes, digest: str, signature: str, role: str) -> None:
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

        public_key = Ed25519PublicKey.from_public_bytes(key_bytes)
    except ImportError:
        raise MarketError("market_unavailable", "cryptography is not installed") from None
    except Exception:
        raise MarketError(
            "market_untrusted", "trusted key is not a valid Ed25519 public key"
        ) from None
    if not verify_digest(digest, signature, public_key):
        raise MarketError("market_untrusted", f"{role} signature is invalid")


def _key_bytes(value: object) -> bytes:
    if not isinstance(value, str) or len(value) != 64:
        raise MarketError("market_invalid", "market keys must be 64 hex characters")
    try:
        return bytes.fromhex(value)
    except ValueError:
        raise MarketError("market_invalid", "market keys must be 64 hex characters") from None


def load_market_package(path: str | Path) -> LoadedMarketPackage:
    root = Path(path)
    if root.is_symlink():
        raise MarketError("market_unsafe", "package path is a symlink")
    if root.is_dir():
        files = _read_directory(root)
    elif root.is_file() and zipfile.is_zipfile(root):
        files = _read_archive(root)
    elif root.exists():
        raise MarketError("market_unavailable", "package is neither a directory nor a zip")
    else:
        raise MarketError("market_unavailable", "package path does not exist")
    return _build_package(files)


def verify_market_package(
    path: str | Path,
    trust: MarketTrust,
    *,
    platform_version: str | None = None,
) -> LoadedMarketPackage:
    loaded = load_market_package(path)
    package = loaded.package
    trust.verify_publisher(loaded.package_digest, package.signature, package.key_id)
    version = platform_version or _installed_version()
    if not platform_supports(package.platform, version):
        raise MarketError(
            "market_invalid",
            f"package supports {package.platform.min}..{package.platform.max}, "
            f"platform is {version}",
        )
    from .market_conformance import validate_market_conformance

    validate_market_conformance(loaded)
    return loaded


def _installed_version() -> str:
    from .. import __version__

    return __version__


def load_market_package_bytes(data: bytes) -> LoadedMarketPackage:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except (OSError, zipfile.BadZipFile) as exc:
        raise MarketError("market_unavailable", f"cannot open archive: {exc}") from None
    with archive:
        files = _read_zip(archive)
    return _build_package(files)


def verify_market_package_bytes(
    data: bytes,
    trust: MarketTrust,
    *,
    platform_version: str | None = None,
) -> LoadedMarketPackage:
    loaded = load_market_package_bytes(data)
    package = loaded.package
    trust.verify_publisher(loaded.package_digest, package.signature, package.key_id)
    version = platform_version or _installed_version()
    if not platform_supports(package.platform, version):
        raise MarketError(
            "market_invalid",
            f"package supports {package.platform.min}..{package.platform.max}, "
            f"platform is {version}",
        )
    from .market_conformance import validate_market_conformance

    validate_market_conformance(loaded)
    return loaded


MAX_INDEX_BYTES = 1024 * 1024
STATE_DIR = ".market"
STATE_FILE = "installed.json"
LOCK_FILE = "install.lock"
META_FILE = "state.meta.json"
META_SCHEMA_VERSION = 1
WRITER_TOOL = "adk-agent"
# ADR-0062: fixed timeout, intentionally not a CLI flag.
LOCK_TIMEOUT_SECONDS = 30.0
_PROCESS_LOCKS: dict[str, threading.Lock] = {}
_PROCESS_LOCKS_GUARD = threading.Lock()
TARGET_KINDS = {
    "connectors": "connector",
    "templates": "template",
    "policies": "policy",
    "evals": "eval",
    "cli": "cli",
}
_HOST_OS = {"linux": "linux", "darwin": "darwin", "win32": "windows"}


@dataclass(frozen=True)
class LoadedMarketCatalog:
    index: MarketIndex
    catalog_digest: str
    base: str
    raw: bytes
    revocations: MarketRevocations | None = None
    revocations_raw: bytes | None = None


def load_market_index(source: str | Path) -> LoadedMarketCatalog:
    text = str(source)
    if text.startswith(("http://", "https://")):
        _check_catalog_url(text)
        raw = _fetch_bytes(text, MAX_INDEX_BYTES)
        parts = urlsplit(text)
        directory = parts.path.rsplit("/", 1)[0]
        base = urlunsplit(
            (parts.scheme, parts.netloc, f"{directory}/" if directory else "/", "", "")
        )
    else:
        root = Path(source)
        path = root / "index.json" if root.is_dir() else root
        try:
            if path.stat().st_size > MAX_INDEX_BYTES:
                raise MarketError("market_limit", "catalog index exceeds 1 MiB")
            raw = path.read_bytes()
        except OSError as exc:
            raise MarketError("market_unavailable", f"cannot read index: {exc}") from None
        if len(raw) > MAX_INDEX_BYTES:
            raise MarketError("market_limit", "catalog index exceeds 1 MiB")
        base = str(path.parent)
    return _build_catalog(raw, base)


def verify_market_index(
    source: str | Path, trust: MarketTrust, *, with_revocations: bool = False
) -> LoadedMarketCatalog:
    catalog = load_market_index(source)
    trust.verify_catalog(
        catalog.index.catalog_id,
        catalog.catalog_digest,
        catalog.index.signature,
        catalog.index.key_id,
    )
    if with_revocations:
        discovered = load_catalog_revocations(catalog, trust)
        if discovered is not None:
            revocations, raw = discovered
            catalog = replace(catalog, revocations=revocations, revocations_raw=raw)
    return catalog


def load_catalog_revocations(
    catalog: LoadedMarketCatalog, trust: MarketTrust
) -> tuple[MarketRevocations, bytes] | None:
    """Load, verify and scope the optional ``revocations.json`` beside the index."""
    if catalog.base.startswith(("http://", "https://")):
        url = catalog.base.rstrip("/") + "/revocations.json"
        _check_catalog_url(url)
        raw = _fetch_optional_bytes(url, MAX_REVOCATIONS_BYTES)
        if raw is None:
            return None
    else:
        path = Path(catalog.base) / "revocations.json"
        try:
            size = path.stat().st_size
            if size > MAX_REVOCATIONS_BYTES:
                raise MarketError("market_limit", "revocations exceed 1 MiB")
            raw = path.read_bytes()
        except FileNotFoundError:
            return None
        except MarketError:
            raise
        except OSError as exc:
            raise MarketError("market_unavailable", f"cannot read revocations: {exc}") from None
        if len(raw) > MAX_REVOCATIONS_BYTES:
            raise MarketError("market_limit", "revocations exceed 1 MiB")
    return _build_revocations(raw, trust, catalog.index.catalog_id), raw


def load_market_revocations_file(path: str | Path, trust: MarketTrust) -> MarketRevocations:
    """Load an explicitly requested revocation file; a missing file is an error."""
    source = Path(path)
    try:
        if source.stat().st_size > MAX_REVOCATIONS_BYTES:
            raise MarketError("market_limit", "revocations exceed 1 MiB")
        raw = source.read_bytes()
    except MarketError:
        raise
    except OSError as exc:
        raise MarketError("market_unavailable", f"cannot read revocations: {exc}") from None
    return _build_revocations(raw, trust)


def _build_revocations(
    raw: bytes,
    trust: MarketTrust,
    expected_catalog_id: str | None = None,
) -> MarketRevocations:
    if len(raw) > MAX_REVOCATIONS_BYTES:
        raise MarketError("market_limit", "revocations exceed 1 MiB")
    try:
        revocations = MarketRevocations.model_validate_json(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        if first.get("type") == "too_long" and first.get("loc") == ("entries",):
            raise MarketError("market_limit", "revocations exceed 4096 entries") from None
        raise MarketError(
            "market_invalid", f"{first.get('loc', ())}: {first.get('msg', 'invalid')}"
        ) from None
    trust.verify_catalog(
        revocations.catalog_id,
        revocation_digest(revocations),
        revocations.signature,
        revocations.key_id,
    )
    if expected_catalog_id is not None and revocations.catalog_id != expected_catalog_id:
        raise MarketError("market_mismatch", "revocations catalog_id does not match the catalog")
    return revocations


def _revocation_for(
    revocations: MarketRevocations | None, package_id: str, version: str
) -> MarketRevocationEntry | None:
    if revocations is None:
        return None
    for entry in revocations.entries:
        if entry.id == package_id and entry.version == version:
            return entry
    return None


def _raise_revoked(entry: MarketRevocationEntry, package_digest: str | None) -> None:
    if entry.package_digest is not None and entry.package_digest != package_digest:
        raise MarketError(
            "market_mismatch",
            f"revocation digest for {entry.id}@{entry.version} does not match the package",
        )
    detail = f"{entry.id}@{entry.version} is revoked"
    if entry.reason:
        detail = f"{detail}: {entry.reason}"
    raise MarketError("market_revoked", detail)


def enforce_not_revoked(
    revocations: MarketRevocations | None,
    package_id: str,
    version: str,
    package_digest: str | None,
) -> None:
    entry = _revocation_for(revocations, package_id, version)
    if entry is not None:
        _raise_revoked(entry, package_digest)


def filter_revoked_entries(
    entries: Iterable[MarketIndexEntry], revocations: MarketRevocations | None
) -> list[MarketIndexEntry]:
    if revocations is None:
        return list(entries)
    kept: list[MarketIndexEntry] = []
    for entry in entries:
        revocation = _revocation_for(revocations, entry.id, entry.version)
        if revocation is None:
            kept.append(entry)
            continue
        if revocation.package_digest is not None and (
            revocation.package_digest != entry.package_digest
        ):
            raise MarketError(
                "market_mismatch",
                f"revocation digest for {entry.id}@{entry.version} "
                "does not match the catalog entry",
            )
    return kept


def select_market_entry(
    catalog: LoadedMarketCatalog,
    package_id: str,
    version: str | None = None,
    *,
    skip_revoked: bool = True,
    enforce_revocations: bool = True,
) -> MarketIndexEntry:
    matches = [entry for entry in catalog.index.entries if entry.id == package_id]
    if version is not None:
        matches = [entry for entry in matches if entry.version == version]
        if not matches:
            raise MarketError("market_invalid", f"catalog has no {package_id!r} entry")
        entry = max(matches, key=lambda item: _version_key(item.version))
        if enforce_revocations:
            enforce_not_revoked(catalog.revocations, entry.id, entry.version, entry.package_digest)
        return entry
    if skip_revoked:
        matches = filter_revoked_entries(matches, catalog.revocations)
        if not matches:
            raise MarketError("market_invalid", f"catalog has no {package_id!r} entry")
    elif not matches:
        raise MarketError("market_invalid", f"catalog has no {package_id!r} entry")
    entry = max(matches, key=lambda item: _version_key(item.version))
    if enforce_revocations:
        enforce_not_revoked(catalog.revocations, entry.id, entry.version, entry.package_digest)
    return entry


def fetch_market_package(
    catalog: LoadedMarketCatalog,
    entry: MarketIndexEntry,
    trust: MarketTrust,
    *,
    platform_version: str | None = None,
) -> LoadedMarketPackage:
    if catalog.base.startswith(("http://", "https://")):
        url = urljoin(catalog.base.rstrip("/") + "/", entry.package_path)
        _check_catalog_url(url)
        data = _fetch_bytes(url, MAX_TOTAL_BYTES + MAX_INDEX_BYTES)
        loaded = verify_market_package_bytes(data, trust, platform_version=platform_version)
    else:
        loaded = verify_market_package(
            Path(catalog.base) / entry.package_path,
            trust,
            platform_version=platform_version,
        )
    _check_identity(entry, loaded)
    return loaded


async def install_market_package(
    entry: MarketIndexEntry,
    loaded: LoadedMarketPackage,
    *,
    target: str,
    target_dir: str | Path,
    force: bool = False,
    allow_downgrade: bool = False,
    cli_path: str | None = None,
) -> Path:
    if TARGET_KINDS.get(target) != entry.kind:
        raise MarketError("market_invalid", f"target {target!r} does not accept {entry.kind!r}")
    package = loaded.package
    _check_identity(entry, loaded)
    directory = Path(target_dir)
    directory.mkdir(parents=True, exist_ok=True)
    async with _install_lock(directory, LOCK_TIMEOUT_SECONDS):
        state = _read_state(directory)
        _warn_about_meta(directory, state)
        current = state.get(package.id)
        if (
            current is not None
            and _version_key(current) > _version_key(package.version)
            and not allow_downgrade
        ):
            raise MarketError(
                "market_invalid",
                f"{package.id} {current} is installed; --allow-downgrade is required",
            )
        if target == "connectors":
            path = await _install_connector(directory, package, loaded.files, force)
        elif target == "cli":
            path = _install_cli(directory, package, loaded.files, force, cli_path=cli_path)
        else:
            path = _install_asset(directory, package, loaded.files, force, TARGET_KINDS[target])
        state[package.id] = package.version
        _write_state(directory, state)
        _write_meta(directory, state)
    return path


def write_market_bundle(catalog: LoadedMarketCatalog, trust: MarketTrust, out: str | Path) -> Path:
    if catalog.base.startswith(("http://", "https://")):
        raise MarketError("market_invalid", "bundles need a local catalog directory")
    revocations_raw = catalog.revocations_raw
    if revocations_raw is None:
        discovered = load_catalog_revocations(catalog, trust)
        if discovered is not None:
            revocations_raw = discovered[1]
    target = Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=".market-bundle-")
    os.close(fd)
    tmp = Path(name)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("index.json", catalog.raw)
            if revocations_raw is not None:
                archive.writestr("revocations.json", revocations_raw)
            for entry in catalog.index.entries:
                source = Path(catalog.base) / entry.package_path
                data = source.read_bytes()
                loaded = verify_market_package_bytes(data, trust)
                _check_identity(entry, loaded)
                archive.writestr(entry.package_path, data)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)
    return target


def read_market_bundle(
    path: str | Path, trust: MarketTrust
) -> tuple[
    MarketIndex,
    MarketRevocations | None,
    list[tuple[MarketIndexEntry, LoadedMarketPackage]],
]:
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise MarketError("market_unavailable", f"cannot open bundle: {exc}") from None
    with archive:
        files = _read_zip(archive)
    raw = files.get("index.json")
    if raw is None:
        raise MarketError("market_invalid", "bundle has no index.json")
    catalog = _build_catalog(raw, "")
    trust.verify_catalog(
        catalog.index.catalog_id,
        catalog.catalog_digest,
        catalog.index.signature,
        catalog.index.key_id,
    )
    raw_revocations = files.get("revocations.json")
    expected = {"index.json"} | {entry.package_path for entry in catalog.index.entries}
    if raw_revocations is not None:
        expected.add("revocations.json")
    if set(files) != expected:
        raise MarketError("market_mismatch", "bundle members do not match the catalog")
    revocations = (
        _build_revocations(raw_revocations, trust, catalog.index.catalog_id)
        if raw_revocations is not None
        else None
    )
    loaded: list[tuple[MarketIndexEntry, LoadedMarketPackage]] = []
    for entry in catalog.index.entries:
        package = verify_market_package_bytes(files[entry.package_path], trust)
        _check_identity(entry, package)
        enforce_not_revoked(revocations, entry.id, entry.version, package.package_digest)
        loaded.append((entry, package))
    return catalog.index, revocations, loaded


def _build_catalog(raw: bytes, base: str) -> LoadedMarketCatalog:
    try:
        index = MarketIndex.model_validate_json(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise MarketError(
            "market_invalid", f"{first.get('loc', ())}: {first.get('msg', 'invalid')}"
        ) from None
    return LoadedMarketCatalog(
        index=index, catalog_digest=catalog_digest(index), base=base, raw=raw
    )


def _check_catalog_url(url: str) -> None:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.username is not None or parts.password is not None:
        raise MarketError("market_unsafe", "catalog URLs must not carry credentials")
    if parts.scheme == "https":
        return
    if parts.scheme == "http" and host in {"127.0.0.1", "localhost", "::1"}:
        return
    raise MarketError("market_unsafe", "catalog URLs must be https or loopback http")


def _fetch_bytes(url: str, limit: int) -> bytes:
    try:
        import httpx
    except ImportError:
        raise MarketError("market_unavailable", "httpx is not installed") from None
    chunks: list[bytes] = []
    total = 0
    try:
        with (
            httpx.Client(trust_env=False, follow_redirects=False, timeout=10.0) as client,
            client.stream("GET", url) as response,
        ):
            if response.status_code != 200:
                raise MarketError("market_unavailable", f"{url} returned {response.status_code}")
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > limit:
                    raise MarketError("market_limit", "downloaded content exceeds its cap")
                chunks.append(chunk)
    except httpx.HTTPError as exc:
        raise MarketError("market_unavailable", f"cannot fetch {url}: {exc}") from None
    return b"".join(chunks)


def _fetch_optional_bytes(url: str, limit: int) -> bytes | None:
    """Fetch an optional same-directory file; HTTP 404 means it does not exist."""
    try:
        import httpx
    except ImportError:
        raise MarketError("market_unavailable", "httpx is not installed") from None
    chunks: list[bytes] = []
    total = 0
    try:
        with (
            httpx.Client(trust_env=False, follow_redirects=False, timeout=10.0) as client,
            client.stream("GET", url) as response,
        ):
            if response.status_code == 404:
                return None
            if response.status_code != 200:
                raise MarketError("market_unavailable", f"{url} returned {response.status_code}")
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > limit:
                    raise MarketError("market_limit", "downloaded content exceeds its cap")
                chunks.append(chunk)
    except httpx.HTTPError as exc:
        raise MarketError("market_unavailable", f"cannot fetch {url}: {exc}") from None
    return b"".join(chunks)


def _check_identity(entry: MarketIndexEntry, loaded: LoadedMarketPackage) -> None:
    package = loaded.package
    if (package.id, package.kind, package.version) != (entry.id, entry.kind, entry.version):
        raise MarketError("market_mismatch", "package identity does not match the catalog entry")
    if loaded.package_digest != entry.package_digest:
        raise MarketError("market_mismatch", "package digest does not match the catalog entry")


def _version_key(value: str) -> tuple[int, int, int, int, tuple[tuple[int, object], ...]]:
    version = value.split("+", 1)[0]
    core, _, prerelease = version.partition("-")
    try:
        major, minor, patch = (int(part) for part in core.split("."))
    except ValueError:
        raise MarketError("market_invalid", f"invalid semver {value!r}") from None
    if not prerelease:
        return (major, minor, patch, 1, ())
    identifiers: list[tuple[int, object]] = []
    for part in prerelease.split("."):
        if part.isascii() and part.isdigit():
            try:
                identifiers.append((0, int(part)))
            except ValueError:
                raise MarketError("market_invalid", f"invalid semver {value!r}") from None
        else:
            identifiers.append((1, part))
    return (major, minor, patch, 0, tuple(identifiers))


async def _install_connector(
    directory: Path,
    package: MarketPackage,
    files: Mapping[str, bytes],
    force: bool,
) -> Path:
    from ..core.connectors import ConnectorStoreError
    from ..tools.openapi_import import OpenApiImportError, import_openapi
    from .connectors import FileConnectorStore

    assets = [asset for asset in package.assets if asset.type == "openapi"]
    if not assets:
        raise MarketError("market_invalid", "connector packages need an openapi asset")
    try:
        document = json.loads(files[assets[0].path])
    except ValueError:
        raise MarketError("market_invalid", "openapi asset is not valid JSON") from None
    try:
        imported = import_openapi(document, package.id)
    except OpenApiImportError as exc:
        raise MarketError("market_invalid", f"openapi: {exc.code}") from None
    spec = imported.connector.model_copy(
        update={
            "enabled": False,
            "risk_level": package.risk_level,
            "data_classes": package.data_classes,
        }
    )
    path = directory / f"{spec.connector_id}.json"
    backup = path.read_bytes() if path.exists() else None
    if backup is not None and not force:
        raise MarketError("market_invalid", f"{path.name} exists; --force is required")
    if backup is not None:
        path.unlink()
    try:
        await FileConnectorStore(directory).add(spec)
    except ConnectorStoreError as exc:
        if backup is not None:
            _atomic_write(path, backup)
        raise MarketError("market_mismatch", f"connector store rejected the asset: {exc}") from None
    return path


def _install_asset(
    directory: Path,
    package: MarketPackage,
    files: Mapping[str, bytes],
    force: bool,
    kind: str,
) -> Path:
    asset = next(asset for asset in package.assets if asset.type == kind)
    path = directory / f"{package.id}-{package.version}{Path(asset.path).suffix}"
    if path.exists() and not force:
        raise MarketError("market_invalid", f"{path.name} exists; --force is required")
    _atomic_write(path, files[asset.path])
    return path


def _install_cli(
    directory: Path,
    package: MarketPackage,
    files: Mapping[str, bytes],
    force: bool,
    *,
    cli_path: str | None,
) -> Path:
    asset = next(asset for asset in package.assets if asset.type == "cli")
    try:
        spec = CliToolSpec.model_validate_json(files[asset.path])
    except ValidationError:
        raise MarketError("market_invalid", "cli asset is not a valid cli tool") from None
    if cli_path is not None:
        _check_cli_requirements(spec, cli_path)
    payload = {
        "id": package.id,
        "version": package.version,
        "risk_level": package.risk_level,
        "data_classes": list(package.data_classes),
        "network_hosts": list(package.permissions.network_hosts),
        "spec": spec.model_dump(mode="json", exclude_none=True),
    }
    path = directory / f"{package.id}.json"
    if path.exists() and not force:
        raise MarketError("market_invalid", f"{path.name} exists; --force is required")
    text = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    _atomic_write(path, text.encode("utf-8"))
    return path


def _check_cli_requirements(spec: CliToolSpec, cli_path: str) -> None:
    host = _HOST_OS.get(sys.platform)
    if host is None:
        raise MarketError("market_invalid", f"unsupported host OS {sys.platform!r}")
    requires = spec.requires
    if host not in requires.os:
        raise MarketError(
            "market_invalid",
            f"requires.os {requires.os} does not include {host!r}",
        )
    directories = [part for part in cli_path.split(os.pathsep) if part]
    for binary in requires.binaries:
        if not _binary_resolves(binary.name, directories):
            raise MarketError(
                "market_invalid",
                f"requires.binaries {binary.name!r} is not in --cli-path",
            )


def _binary_resolves(name: str, directories: list[str]) -> bool:
    candidates = (
        [Path(name)]
        if os.path.isabs(name)
        else [Path(directory) / name for directory in directories]
    )
    for candidate in candidates:
        if os.name == "nt":
            if candidate.suffix.lower() != ".exe":
                candidate = candidate.with_name(candidate.name + ".exe")
            if candidate.is_file():
                return True
        elif candidate.is_file() and os.access(candidate, os.X_OK):
            return True
    return False


def _process_lock_for(target_dir: str | Path) -> threading.Lock:
    """In-process lock keyed by the resolved target directory (ADR-0062)."""
    key = str(Path(target_dir).resolve())
    with _PROCESS_LOCKS_GUARD:
        return _PROCESS_LOCKS.setdefault(key, threading.Lock())


@dataclass
class _HeldInstallLock:
    process_lock: threading.Lock
    fd: int | None

    def release(self) -> None:
        fd, self.fd = self.fd, None
        if fd is not None:
            try:
                _release_and_close(fd)
            except OSError:
                logger.warning("market.state_lock_release_failed")
        self.process_lock.release()


@asynccontextmanager
async def _install_lock(target_dir: Path, timeout: float) -> AsyncIterator[None]:
    """Serialize read-check-write for one target directory across threads/processes.

    The in-process lock and the OS lock share a single monotonic deadline, so the
    worst-case wait is ``timeout`` rather than ``2 * timeout``. Acquisition runs in
    a worker thread; if this coroutine is cancelled while the worker is still
    acquiring, the worker finishes and whatever it acquired is released, so a
    cancelled install cannot leak a held lock.
    """
    deadline = time.monotonic() + max(timeout, 0.0)
    loop = asyncio.get_running_loop()
    acquiring = loop.run_in_executor(None, _acquire_all, target_dir, timeout, deadline)
    try:
        handle = await asyncio.shield(acquiring)
    except asyncio.CancelledError:
        with suppress(BaseException):
            held = await asyncio.shield(acquiring)
            await loop.run_in_executor(None, held.release)
        raise
    try:
        yield
    finally:
        await loop.run_in_executor(None, handle.release)


def _acquire_all(target_dir: Path, timeout: float, deadline: float) -> _HeldInstallLock:
    process_lock = _process_lock_for(target_dir)
    remaining = deadline - time.monotonic()
    if not process_lock.acquire(True, max(remaining, 0.0)):
        raise MarketError(
            "market_lock_timeout",
            f"install lock for {target_dir} is busy after {timeout:g}s",
        )
    try:
        fd = _open_and_lock(target_dir, timeout, deadline)
    except BaseException:
        process_lock.release()
        raise
    return _HeldInstallLock(process_lock, fd)


def _open_and_lock(target_dir: Path, timeout: float, deadline: float) -> int:
    lock_path = target_dir / STATE_DIR / LOCK_FILE
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    except OSError as exc:
        raise MarketError("market_lock_unavailable", f"cannot create install lock: {exc}") from None
    try:
        _acquire_os_lock(fd, timeout, deadline)
    except BaseException:
        os.close(fd)
        raise
    try:
        _prepare_lock_file(fd)
    except OSError as exc:
        with suppress(OSError):
            _release_and_close(fd)
        raise MarketError(
            "market_lock_unavailable", f"cannot prepare install lock: {exc}"
        ) from None
    return fd


def _prepare_lock_file(fd: int) -> None:
    """Materialise the one-byte lock range Windows msvcrt needs, under the lock."""
    if os.name != "nt":
        return
    if os.fstat(fd).st_size == 0:
        os.lseek(fd, 0, os.SEEK_SET)
        os.write(fd, b"\0")


def _acquire_os_lock(fd: int, timeout: float, deadline: float) -> None:
    delay = 0.01
    while True:
        try:
            _try_os_lock(fd)
            return
        except OSError as exc:
            if not _is_lock_busy_error(exc):
                raise MarketError(
                    "market_lock_unavailable", f"cannot take install lock: {exc}"
                ) from None
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise MarketError(
                    "market_lock_timeout", f"install lock is busy after {timeout:g}s"
                ) from None
            time.sleep(min(delay, remaining))
            delay = min(delay * 2, 0.2)


def _try_os_lock(fd: int) -> None:
    if os.name == "nt":
        import msvcrt

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)  # type: ignore[attr-defined]


def _release_and_close(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)  # type: ignore[attr-defined]
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)  # type: ignore[attr-defined]
    finally:
        os.close(fd)


def _is_lock_busy_error(exc: OSError) -> bool:
    """True only for lock contention at the platform lock call.

    Windows ``msvcrt.locking(LK_NBLCK)`` reports contention as ``EACCES`` (13) or
    ``EDEADLK``; POSIX ``flock(LOCK_NB)`` reports it as ``EAGAIN``/``EWOULDBLOCK``.
    ``EACCES``/``EPERM`` from opening or writing the lock file are permission
    errors and are mapped to ``market_lock_unavailable`` by the caller, never
    treated as busy here.
    """
    if os.name == "nt":
        return exc.errno in (errno.EACCES, getattr(errno, "EDEADLK", -1))
    busy = {
        errno.EAGAIN,
        getattr(errno, "EWOULDBLOCK", errno.EAGAIN),
        getattr(errno, "EDEADLK", -1),
    }
    return exc.errno in busy


def _state_bytes(state: Mapping[str, str]) -> bytes:
    payload = json.dumps(dict(sorted(state.items())), indent=2, sort_keys=True) + "\n"
    return payload.encode("utf-8")


def _state_digest(state: Mapping[str, str]) -> str:
    return hashlib.sha256(_state_bytes(state)).hexdigest()


def _read_meta(directory: Path) -> dict[str, object] | None:
    path = directory / STATE_DIR / META_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _warn_about_meta(directory: Path, state: Mapping[str, str]) -> None:
    """Multi-writer hints only: log, never block or repair (ADR-0062)."""
    meta = _read_meta(directory)
    if meta is None:
        return
    writer = meta.get("writer")
    if isinstance(writer, dict):
        previous_host = writer.get("host")
        current_host = socket.gethostname()
        if isinstance(previous_host, str) and previous_host and previous_host != current_host:
            logger.warning(
                "market.state_multi_writer previous_host=%s current_host=%s path=%s",
                previous_host,
                current_host,
                directory,
            )
    stored_digest = meta.get("state_digest")
    actual_digest = _state_digest(state)
    if isinstance(stored_digest, str) and stored_digest != actual_digest:
        logger.warning(
            "market.state_meta_mismatch path=%s stored=%s actual=%s",
            directory,
            stored_digest,
            actual_digest,
        )


def _write_meta(directory: Path, state: Mapping[str, str]) -> None:
    meta = {
        "schema_version": META_SCHEMA_VERSION,
        "writer": {
            "host": socket.gethostname(),
            "pid": os.getpid(),
            "tool": WRITER_TOOL,
        },
        "written_at": datetime.now(timezone.utc).isoformat(),
        "state_digest": _state_digest(state),
    }
    payload = json.dumps(meta, indent=2, sort_keys=True) + "\n"
    try:
        _atomic_write(directory / STATE_DIR / META_FILE, payload.encode("utf-8"))
    except OSError as exc:
        # Meta is an advisory hint, so a failed hint write must not fail the install.
        logger.warning("market.state_meta_unavailable path=%s error=%s", directory, exc)


def _state_path(directory: Path) -> Path:
    return directory / STATE_DIR / STATE_FILE


def _read_state(directory: Path) -> dict[str, str]:
    path = _state_path(directory)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except UnicodeDecodeError:
        raise MarketError("market_invalid", "state file is not valid UTF-8") from None
    except OSError as exc:
        raise MarketError("market_unavailable", f"cannot read state file: {exc}") from None
    try:
        data = json.loads(text)
    except ValueError:
        raise MarketError("market_invalid", "state file is not valid JSON") from None
    if not isinstance(data, dict) or any(
        not isinstance(key, str) or not isinstance(value, str) for key, value in data.items()
    ):
        raise MarketError("market_invalid", "state file must map package ids to versions")
    for value in data.values():
        _version_key(value)
    return dict(data)


def _write_state(directory: Path, state: Mapping[str, str]) -> None:
    _atomic_write(_state_path(directory), _state_bytes(state))


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".market-")
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _read_directory(root: Path) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    total = 0
    base = root.resolve()
    for entry in sorted(root.rglob("*")):
        if entry.is_symlink():
            raise MarketError("market_unsafe", f"symlink member {entry.name!r}")
        if not entry.resolve().is_relative_to(base):
            raise MarketError("market_unsafe", f"member {entry.name!r} escapes the package root")
        if entry.is_dir():
            continue
        if not entry.is_file():
            raise MarketError("market_unsafe", f"non-file member {entry.name!r}")
        relative = entry.relative_to(root).as_posix()
        safe_market_path(relative)
        size = entry.stat().st_size
        if size > MAX_MEMBER_BYTES:
            raise MarketError("market_limit", f"member {relative!r} exceeds the size cap")
        if len(files) >= MAX_MEMBERS:
            raise MarketError("market_limit", "package has too many members")
        if total + size > MAX_TOTAL_BYTES:
            raise MarketError("market_limit", "package exceeds the total size cap")
        total += size
        try:
            files[relative] = entry.read_bytes()
        except OSError as exc:
            raise MarketError("market_unavailable", f"cannot read {relative!r}: {exc}") from None
    return files


def _read_archive(path: Path) -> dict[str, bytes]:
    try:
        archive = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile) as exc:
        raise MarketError("market_unavailable", f"cannot open archive: {exc}") from None
    with archive:
        return _read_zip(archive)


def _read_zip(archive: zipfile.ZipFile) -> dict[str, bytes]:
    entries = [info for info in archive.infolist() if not info.is_dir()]
    for info in entries:
        safe_market_path(info.filename)
    names = _strip_wrapper([info.filename for info in entries])
    if len(entries) > MAX_MEMBERS:
        raise MarketError("market_limit", "package has too many members")
    if len({name.lower() for name in names}) != len(names):
        raise MarketError("market_mismatch", "package has duplicate or case-colliding members")
    files: dict[str, bytes] = {}
    total = 0
    for info, name in zip(entries, names, strict=True):
        if info.flag_bits & 0x1:
            raise MarketError("market_unsafe", "encrypted members are not accepted")
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode):
            raise MarketError("market_unsafe", f"symlink member {name!r}")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise MarketError("market_unsafe", f"unsupported compression for {name!r}")
        safe_market_path(name)
        if info.file_size > MAX_MEMBER_BYTES:
            raise MarketError("market_limit", f"member {name!r} exceeds the size cap")
        if info.file_size == 0:
            ratio = 0.0
        elif info.compress_size == 0:
            ratio = float("inf")
        else:
            ratio = info.file_size / info.compress_size
        if ratio > MAX_COMPRESSION_RATIO:
            raise MarketError("market_limit", f"member {name!r} exceeds the compression ratio cap")
        if total + info.file_size > MAX_TOTAL_BYTES:
            raise MarketError("market_limit", "package exceeds the total size cap")
        total += info.file_size
        try:
            files[name] = archive.read(info)
        except (OSError, RuntimeError, zipfile.BadZipFile, zlib.error) as exc:
            raise MarketError("market_unavailable", f"cannot read {name!r}: {exc}") from None
    return files


def _strip_wrapper(names: list[str]) -> list[str]:
    if "market.json" in names:
        return names
    first_segments = {name.split("/", 1)[0] for name in names}
    if len(first_segments) != 1:
        return names
    prefix = next(iter(first_segments))
    if not prefix or any(not name.startswith(f"{prefix}/") for name in names):
        return names
    return [name[len(prefix) + 1 :] for name in names]


def _build_package(files: Mapping[str, bytes]) -> LoadedMarketPackage:
    raw = files.get("market.json")
    if raw is None:
        raise MarketError("market_invalid", "package has no market.json")
    names = list(files)
    if len({name.lower() for name in names}) != len(names):
        raise MarketError("market_mismatch", "package has case-colliding members")
    try:
        package = MarketPackage.model_validate_json(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise MarketError(
            "market_invalid", f"{first.get('loc', ())}: {first.get('msg', 'invalid')}"
        ) from None
    declared = {"market.json"} | {asset.path for asset in package.assets}
    if set(files) != declared:
        missing = sorted(declared - set(files))
        extra = sorted(set(files) - declared)
        if missing:
            raise MarketError("market_mismatch", f"declared assets are missing: {missing}")
        raise MarketError("market_mismatch", f"package has undeclared members: {extra}")
    for asset in package.assets:
        actual = hashlib.sha256(files[asset.path]).hexdigest()
        if actual != asset.digest:
            raise MarketError("market_mismatch", f"asset {asset.path!r} digest does not match")
    return LoadedMarketPackage(
        package=package,
        package_digest=package_tree_digest(files),
        files=files,
    )


__all__ = [
    "LoadedMarketPackage",
    "MarketError",
    "MarketTrust",
    "load_market_package",
    "verify_market_package",
]
