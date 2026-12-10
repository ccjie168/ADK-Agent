"""Semantic conformance for market packages (ADR-0059). No execution."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from pydantic import ValidationError

from ..core.eval import EvalSuiteSpec
from ..core.market import MarketError
from ..core.market_cli import CliToolSpec
from ..core.rbac import AccessPolicy

if TYPE_CHECKING:
    from .market import LoadedMarketPackage

_SECRET_PATTERNS = (
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
)
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
_WRITE_METHODS = {"post", "put", "patch", "delete", "options", "trace"}
_REQUIRED_ASSET = {
    "connector": "openapi",
    "template": "template",
    "policy": "policy",
    "eval": "eval",
    "cli": "cli",
}


def validate_market_conformance(loaded: LoadedMarketPackage) -> None:
    package = loaded.package
    _scan_secrets(loaded.files)
    if package.kind == "cli" and package.risk_level == "L1":
        raise MarketError("market_invalid", "cli packages need risk level L2 or higher")
    required = _REQUIRED_ASSET[package.kind]
    relevant = [asset for asset in package.assets if asset.type == required]
    if not relevant:
        raise MarketError("market_invalid", f"{package.kind} packages need an {required!r} asset")
    if package.kind == "cli" and (
        len(relevant) != 1 or {asset.type for asset in package.assets} != {"cli"}
    ):
        raise MarketError("market_invalid", "cli packages need exactly one cli asset")
    asset_paths = {asset.path for asset in package.assets}
    for asset in relevant:
        data = loaded.files[asset.path]
        if package.kind == "connector":
            _connector(asset.path, data)
        elif package.kind == "template":
            _template(asset.path, data, asset_paths)
        elif package.kind == "policy":
            _policy(asset.path, data)
        elif package.kind == "cli":
            _cli(asset.path, data)
        else:
            _eval(asset.path, data)


def _scan_secrets(files: Mapping[str, bytes]) -> None:
    for path, data in files.items():
        for text in _decoded_texts(data):
            if _contains_secret(text):
                raise MarketError("market_invalid", f"asset {path!r} contains a literal secret")
            try:
                document = json.loads(text)
            except ValueError:
                continue
            if _contains_secret(json.dumps(document, ensure_ascii=False)):
                raise MarketError("market_invalid", f"asset {path!r} contains a literal secret")


def _decoded_texts(data: bytes) -> list[str]:
    texts: list[str] = []
    seen: set[str] = set()
    for encoding in (
        "utf-8-sig",
        "utf-16",
        "utf-16-le",
        "utf-16-be",
        "utf-32",
        "utf-32-le",
        "utf-32-be",
    ):
        text = _decode(data, encoding)
        if text is None or text in seen:
            continue
        seen.add(text)
        texts.append(text)
    return texts


def _decode(data: bytes, encoding: str) -> str | None:
    try:
        return data.decode(encoding)
    except UnicodeDecodeError:
        return None


def _contains_secret(text: str) -> bool:
    return any(pattern.search(text) for pattern in _SECRET_PATTERNS)


def _load_json(path: str, data: bytes) -> object:
    try:
        return json.loads(data)
    except ValueError:
        raise MarketError("market_invalid", f"asset {path!r} is not valid JSON") from None


def _connector(path: str, data: bytes) -> None:
    document = _load_json(path, data)
    if not isinstance(document, dict):
        raise MarketError("market_invalid", f"asset {path!r} must be an OpenAPI object")
    version = document.get("openapi")
    if not isinstance(version, str) or not version.startswith("3."):
        raise MarketError("market_invalid", f"asset {path!r} is not OpenAPI 3.x")
    servers = document.get("servers")
    if not isinstance(servers, list) or not servers:
        raise MarketError("market_invalid", f"asset {path!r} has no servers")
    for server in servers:
        url = server.get("url") if isinstance(server, dict) else None
        if not isinstance(url, str):
            raise MarketError("market_invalid", f"asset {path!r} has an invalid server")
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if parts.scheme == "https":
            continue
        if parts.scheme == "http" and host in _LOOPBACK_HOSTS:
            continue
        raise MarketError("market_invalid", f"asset {path!r} server must be https or loopback http")
    if document.get("webhooks"):
        raise MarketError("market_invalid", f"asset {path!r} declares webhooks")
    paths = document.get("paths")
    if not isinstance(paths, dict) or not paths:
        raise MarketError("market_invalid", f"asset {path!r} has no paths")
    allowed = {"get", "head", "summary", "description", "servers", "parameters"}
    for item in paths.values():
        if not isinstance(item, dict):
            raise MarketError("market_invalid", f"asset {path!r} has an invalid path item")
        for key in item:
            lower = key.lower()
            if lower.startswith("x-"):
                continue
            if lower in _WRITE_METHODS or lower not in allowed:
                raise MarketError(
                    "market_invalid", f"asset {path!r} declares a non-read entry {key!r}"
                )


def _template(path: str, data: bytes, asset_paths: set[str]) -> None:
    from ..scenarios import ScenarioTemplate

    try:
        template = ScenarioTemplate.model_validate_json(data)
    except (ValidationError, ValueError):
        raise MarketError("market_invalid", f"asset {path!r} is not a valid template") from None
    for connector in template.connectors:
        if connector.openapi_spec is not None and connector.openapi_spec not in asset_paths:
            raise MarketError(
                "market_invalid",
                f"template connector {connector.connector_id!r} references "
                f"missing asset {connector.openapi_spec!r}",
            )


def _policy(path: str, data: bytes) -> None:
    try:
        policy = AccessPolicy.model_validate_json(data)
    except ValidationError:
        raise MarketError("market_invalid", f"asset {path!r} is not an AccessPolicy") from None
    for binding in policy.bindings:
        if binding.role == "admin" and any("*" in entry for entry in binding.allow):
            raise MarketError("market_invalid", f"asset {path!r} grants a wildcard admin binding")


def _eval(path: str, data: bytes) -> None:
    try:
        EvalSuiteSpec.model_validate_json(data)
    except ValidationError:
        raise MarketError("market_invalid", f"asset {path!r} is not an EvalSuiteSpec") from None


def _cli(path: str, data: bytes) -> None:
    document = _load_json(path, data)
    try:
        CliToolSpec.model_validate(document)
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first.get("loc", ())) or "cli"
        message = str(first.get("msg", "invalid cli asset"))
        raise MarketError(
            "market_invalid", f"asset {path!r} is not a valid cli tool: {location}: {message}"
        ) from None


__all__ = ["validate_market_conformance"]
