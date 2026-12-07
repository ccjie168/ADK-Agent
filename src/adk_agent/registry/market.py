"""Marketplace package loading and publisher trust (ADR-0059)."""

from __future__ import annotations

import hashlib
import json
import stat
import zipfile
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from ..core.market import (
    MAX_COMPRESSION_RATIO,
    MAX_MEMBER_BYTES,
    MAX_MEMBERS,
    MAX_TOTAL_BYTES,
    MarketError,
    MarketPackage,
    package_tree_digest,
    platform_supports,
    safe_market_path,
)
from .signing import verify_digest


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
            raise MarketError("market_untrusted", "publisher signature is invalid")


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
    return loaded


def _installed_version() -> str:
    from .. import __version__

    return __version__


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
                raise MarketError(
                    "market_limit", f"member {name!r} exceeds the compression ratio cap"
                )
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
