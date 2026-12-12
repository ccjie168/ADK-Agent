"""Marketplace package contract (ADR-0059). No I/O."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .release import canonical_digest

MARKET_SCHEMA_VERSION = 1
MARKET_KINDS = ("connector", "template", "policy", "eval", "cli")
MAX_MEMBERS = 256
MAX_MEMBER_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100
MAX_REVOCATIONS = 4096
MAX_REVOCATIONS_BYTES = 1024 * 1024

_ID = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_VERSION = re.compile(r"^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$")
_KEY_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SIGNATURE = re.compile(r"^[0-9a-f]{128}$")
_WINDOWS_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{index}" for index in range(1, 10)),
    *(f"LPT{index}" for index in range(1, 10)),
}
_DIGEST_FIELDS = ("signature", "created_at")


class MarketError(RuntimeError):
    """A package is invalid, untrusted, mismatched, unsafe or over a limit."""

    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def safe_market_path(name: str) -> str:
    """Return a relative POSIX member path or raise ``market_unsafe``."""
    if not name:
        raise MarketError("market_unsafe", "member path is empty")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in name):
        raise MarketError("market_unsafe", "member path has a control character")
    if "\\" in name:
        raise MarketError("market_unsafe", "member path uses a backslash")
    if name.startswith("/"):
        raise MarketError("market_unsafe", "member path is absolute")
    if re.match(r"^[A-Za-z]:", name):
        raise MarketError("market_unsafe", "member path has a drive letter")
    if ":" in name:
        raise MarketError("market_unsafe", "member path has a colon")
    parts = name.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            raise MarketError("market_unsafe", "member path has an empty or relative segment")
        if part != part.rstrip(" ."):
            raise MarketError("market_unsafe", "member path ends with a dot or space")
        if part.split(".")[0].upper() in _WINDOWS_RESERVED:
            raise MarketError("market_unsafe", "member path uses a reserved device name")
    return name


def _version_tuple(value: str) -> tuple[int, int, int]:
    core = value.split("-", 1)[0].split("+", 1)[0]
    major, minor, patch = (int(part) for part in core.split("."))
    return major, minor, patch


class MarketPlatform(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min: str
    max: str

    @field_validator("min", "max")
    @classmethod
    def _version(cls, value: str) -> str:
        if not _VERSION.match(value):
            raise ValueError("platform bounds must be semver")
        return value

    @model_validator(mode="after")
    def _ordered(self) -> MarketPlatform:
        if _version_tuple(self.min) > _version_tuple(self.max):
            raise ValueError("platform min must not exceed max")
        return self


class MarketPermissions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    read_only: bool
    network_hosts: list[str] = Field(max_length=32)
    secrets: list[str] = Field(max_length=32)

    @field_validator("read_only")
    @classmethod
    def _read_only(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("market v1 accepts read-only packages only")
        return value

    @field_validator("secrets")
    @classmethod
    def _secret_refs(cls, value: list[str]) -> list[str]:
        for item in value:
            if not item.startswith("secret://") or len(item) <= len("secret://"):
                raise ValueError("market secrets must be secret:// references")
        return value


class MarketAsset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str
    type: Literal["openapi", "mcp", "template", "policy", "eval", "cli"]
    digest: str

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        try:
            return safe_market_path(value)
        except MarketError as exc:
            raise ValueError(exc.detail or exc.code) from None

    @field_validator("digest")
    @classmethod
    def _digest(cls, value: str) -> str:
        if not _SHA256.match(value):
            raise ValueError("asset digest must be 64 lowercase hex characters")
        return value


class MarketPackage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    id: str
    kind: Literal["connector", "template", "policy", "eval", "cli"]
    version: str
    owner: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=200)
    license: str = Field(min_length=1, max_length=100)
    platform: MarketPlatform
    permissions: MarketPermissions
    data_classes: list[Literal["public", "internal", "confidential", "restricted"]] = Field(
        min_length=1, max_length=4
    )
    risk_level: Literal["L1", "L2", "L3", "L4"]
    assets: list[MarketAsset] = Field(min_length=1, max_length=128)
    signature: str
    key_id: str
    created_at: datetime

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _ID.match(value) or len(value.split(".")) < 3:
            raise ValueError("id must be lowercase, at least three segments, and safe")
        return value

    @field_validator("version")
    @classmethod
    def _package_version(cls, value: str) -> str:
        if not _VERSION.match(value):
            raise ValueError("version must be semver")
        return value

    @field_validator("signature")
    @classmethod
    def _signature(cls, value: str) -> str:
        if not _SIGNATURE.match(value):
            raise ValueError("signature must be 128 lowercase hex characters")
        return value

    @field_validator("key_id")
    @classmethod
    def _key_id(cls, value: str) -> str:
        if not _KEY_ID.match(value):
            raise ValueError("key_id is not a safe key id")
        return value

    @field_validator("created_at")
    @classmethod
    def _created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _identity(self) -> MarketPackage:
        if not self.id.startswith(f"{self.kind}."):
            raise ValueError("id must start with '<kind>.'")
        paths = [asset.path for asset in self.assets]
        if len({path.lower() for path in paths}) != len(paths):
            raise ValueError("asset paths must be unique")
        return self


class MarketEntryPermissions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    read_only: bool

    @field_validator("read_only")
    @classmethod
    def _read_only(cls, value: bool) -> bool:
        if value is not True:
            raise ValueError("market v1 catalogs list read-only packages only")
        return value


class MarketIndexEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    kind: Literal["connector", "template", "policy", "eval", "cli"]
    version: str
    owner: str = Field(min_length=1, max_length=200)
    summary: str = Field(min_length=1, max_length=200)
    platform: MarketPlatform
    permissions: MarketEntryPermissions
    data_classes: list[Literal["public", "internal", "confidential", "restricted"]] = Field(
        min_length=1, max_length=4
    )
    risk_level: Literal["L1", "L2", "L3", "L4"]
    package_digest: str
    package_path: str

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _ID.match(value) or len(value.split(".")) < 3:
            raise ValueError("id must be lowercase, at least three segments, and safe")
        return value

    @field_validator("version")
    @classmethod
    def _entry_version(cls, value: str) -> str:
        if not _VERSION.match(value):
            raise ValueError("version must be semver")
        return value

    @field_validator("package_digest")
    @classmethod
    def _digest(cls, value: str) -> str:
        if not _SHA256.match(value):
            raise ValueError("package_digest must be 64 lowercase hex characters")
        return value

    @field_validator("package_path")
    @classmethod
    def _path(cls, value: str) -> str:
        try:
            return safe_market_path(value)
        except MarketError as exc:
            raise ValueError(exc.detail or exc.code) from None

    @model_validator(mode="after")
    def _identity(self) -> MarketIndexEntry:
        if not self.id.startswith(f"{self.kind}."):
            raise ValueError("id must start with '<kind>.'")
        return self


class MarketIndex(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    catalog_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    generated_at: datetime
    entries: list[MarketIndexEntry] = Field(min_length=1, max_length=1000)
    signature: str
    key_id: str

    @field_validator("signature")
    @classmethod
    def _signature(cls, value: str) -> str:
        if not _SIGNATURE.match(value):
            raise ValueError("signature must be 128 lowercase hex characters")
        return value

    @field_validator("key_id")
    @classmethod
    def _key_id(cls, value: str) -> str:
        if not _KEY_ID.match(value):
            raise ValueError("key_id is not a safe key id")
        return value

    @field_validator("generated_at")
    @classmethod
    def _generated_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _unique_entries(self) -> MarketIndex:
        keys = [(entry.id, entry.version) for entry in self.entries]
        if len(set(keys)) != len(keys):
            raise ValueError("catalog entries must be unique by (id, version)")
        return self


class MarketRevocationEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    version: str
    package_digest: str | None = None
    reason: str | None = Field(default=None, min_length=1, max_length=200)
    revoked_at: datetime | None = None

    @field_validator("id")
    @classmethod
    def _id(cls, value: str) -> str:
        if not _ID.match(value) or len(value.split(".")) < 3:
            raise ValueError("id must be lowercase, at least three segments, and safe")
        return value

    @field_validator("version")
    @classmethod
    def _version(cls, value: str) -> str:
        if not _VERSION.match(value):
            raise ValueError("version must be semver")
        return value

    @field_validator("package_digest")
    @classmethod
    def _digest(cls, value: str | None) -> str | None:
        if value is not None and not _SHA256.match(value):
            raise ValueError("package_digest must be 64 lowercase hex characters")
        return value

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str | None) -> str | None:
        if value is not None and any(ord(char) < 0x20 or ord(char) == 0x7F for char in value):
            raise ValueError("reason must not contain control characters")
        return value

    @field_validator("revoked_at")
    @classmethod
    def _revoked_at(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("revoked_at must be timezone-aware")
        return value


class MarketRevocations(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    catalog_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    generated_at: datetime
    entries: list[MarketRevocationEntry] = Field(max_length=MAX_REVOCATIONS)
    signature: str
    key_id: str

    @field_validator("signature")
    @classmethod
    def _signature(cls, value: str) -> str:
        if not _SIGNATURE.match(value):
            raise ValueError("signature must be 128 lowercase hex characters")
        return value

    @field_validator("key_id")
    @classmethod
    def _key_id(cls, value: str) -> str:
        if not _KEY_ID.match(value):
            raise ValueError("key_id is not a safe key id")
        return value

    @field_validator("generated_at")
    @classmethod
    def _generated_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _unique_entries(self) -> MarketRevocations:
        keys = [(entry.id, entry.version) for entry in self.entries]
        if len(set(keys)) != len(keys):
            raise ValueError("revocations must be unique by (id, version)")
        return self


def revocation_payload(revocations: MarketRevocations) -> dict[str, Any]:
    payload = revocations.model_dump(mode="json")
    for key in ("signature", "generated_at"):
        payload.pop(key, None)
    return payload


def revocation_digest(revocations: MarketRevocations) -> str:
    return canonical_digest(revocation_payload(revocations))


def catalog_payload(index: MarketIndex) -> dict[str, Any]:
    payload = index.model_dump(mode="json")
    for key in ("signature", "generated_at"):
        payload.pop(key, None)
    return payload


def catalog_digest(index: MarketIndex) -> str:
    return canonical_digest(catalog_payload(index))


def _normalized_manifest(raw: bytes) -> bytes:
    try:
        document = json.loads(raw)
    except ValueError:
        raise MarketError("market_invalid", "market.json is not valid JSON") from None
    if not isinstance(document, dict):
        raise MarketError("market_invalid", "market.json must be an object")
    payload = {key: value for key, value in document.items() if key not in _DIGEST_FIELDS}
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )


def package_tree_digest(files: Mapping[str, bytes]) -> str:
    """Digest the member set and bytes; ``market.json`` is normalized first."""
    lines: list[bytes] = []
    for path in sorted(files):
        safe_market_path(path)
        data = files[path]
        if path == "market.json":
            data = _normalized_manifest(data)
        lines.append(
            path.encode("utf-8") + b"\0" + hashlib.sha256(data).hexdigest().encode("ascii") + b"\n"
        )
    return hashlib.sha256(b"".join(lines)).hexdigest()


def platform_supports(platform: MarketPlatform, version: str) -> bool:
    try:
        current = _version_tuple(version)
    except ValueError:
        return False
    return _version_tuple(platform.min) <= current <= _version_tuple(platform.max)


__all__ = [
    "MARKET_KINDS",
    "MARKET_SCHEMA_VERSION",
    "MAX_COMPRESSION_RATIO",
    "MAX_MEMBER_BYTES",
    "MAX_MEMBERS",
    "MAX_REVOCATIONS",
    "MAX_REVOCATIONS_BYTES",
    "MAX_TOTAL_BYTES",
    "MarketAsset",
    "MarketEntryPermissions",
    "MarketError",
    "MarketIndex",
    "MarketIndexEntry",
    "MarketPackage",
    "MarketPermissions",
    "MarketPlatform",
    "MarketRevocationEntry",
    "MarketRevocations",
    "catalog_digest",
    "catalog_payload",
    "package_tree_digest",
    "platform_supports",
    "revocation_digest",
    "revocation_payload",
    "safe_market_path",
]
