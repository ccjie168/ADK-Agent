#!/usr/bin/env python3
"""Build signed market packages and a catalog index from a source tree."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from adk_agent.core.market import (  # noqa: E402
    MarketError,
    MarketIndex,
    catalog_digest,
    package_tree_digest,
    safe_market_path,
)
from adk_agent.registry.market import (  # noqa: E402
    MarketTrust,
    verify_market_package_bytes,
)
from adk_agent.registry.signing import (  # noqa: E402
    PublishUnavailable,
    load_private_key,
    sign_digest,
)


def _public_hex(key) -> str:
    return key.public_key().public_bytes_raw().hex()


def _load_source(directory: Path) -> tuple[dict, dict[str, bytes]]:
    base = directory.resolve()
    manifest_path = directory / "market.json"
    if manifest_path.is_symlink() or not manifest_path.resolve().is_relative_to(base):
        raise MarketError("market_unsafe", f"{directory.name}: market.json escapes the source")
    try:
        raw = manifest_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        raise MarketError(
            "market_unavailable", f"{directory.name}: cannot read market.json"
        ) from None
    try:
        market = json.loads(raw)
    except ValueError:
        raise MarketError(
            "market_invalid", f"{directory.name}: market.json is not valid JSON"
        ) from None
    if not isinstance(market, dict):
        raise MarketError("market_invalid", f"{directory.name}: market.json must be an object")
    assets = market.get("assets")
    if not isinstance(assets, list) or not assets:
        raise MarketError("market_invalid", f"{directory.name}: market.json has no assets")
    files: dict[str, bytes] = {}
    declared: list[dict] = []
    for asset in assets:
        path = asset.get("path")
        kind = asset.get("type")
        if not isinstance(path, str) or not isinstance(kind, str):
            raise MarketError("market_invalid", f"{directory.name}: invalid asset entry")
        safe_market_path(path)
        target = directory / path
        if target.is_symlink() or not target.resolve().is_relative_to(base):
            raise MarketError(
                "market_unsafe", f"{directory.name}: asset {path!r} escapes the source"
            )
        data = target.read_bytes()
        files[path] = data
        declared.append({"path": path, "type": kind, "digest": hashlib.sha256(data).hexdigest()})
    market["assets"] = declared
    return market, files


def _sign_package(market: dict, files: dict[str, bytes], key, key_id: str) -> tuple[bytes, str]:
    market["key_id"] = key_id
    market["signature"] = "0" * 128
    market["created_at"] = datetime.now(timezone.utc).isoformat()
    members = {**files, "market.json": json.dumps(market).encode("utf-8")}
    digest = package_tree_digest(members)
    market["signature"] = sign_digest(digest, key)
    manifest = json.dumps(market, sort_keys=True).encode("utf-8")
    members["market.json"] = manifest
    return manifest, digest


def _package_zip(files: dict[str, bytes], manifest: bytes) -> bytes:
    with tempfile.SpooledTemporaryFile() as sink:
        with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(files):
                archive.writestr(path, files[path])
            archive.writestr("market.json", manifest)
        sink.seek(0)
        return sink.read()


def _entry(market: dict, digest: str) -> dict:
    return {
        "id": market["id"],
        "kind": market["kind"],
        "version": market["version"],
        "owner": market["owner"],
        "summary": market["description"],
        "platform": market["platform"],
        "permissions": {"read_only": True},
        "data_classes": market["data_classes"],
        "risk_level": market["risk_level"],
        "package_digest": digest,
        "package_path": f"packages/{market['id']}-{market['version']}.zip",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="build_market")
    parser.add_argument("--source", required=True, help="directory of package sources")
    parser.add_argument("--out", required=True, help="output catalog directory")
    parser.add_argument("--catalog-id", default="official")
    parser.add_argument("--catalog-key", required=True, help="catalog signing key (PEM)")
    parser.add_argument("--catalog-key-id", default="catalog-1")
    parser.add_argument("--publisher-key", required=True, help="publisher signing key (PEM)")
    parser.add_argument("--key-id", default="market-1")
    parser.add_argument("--force", action="store_true", help="replace an existing --out")
    args = parser.parse_args(argv)

    staging: Path | None = None
    try:
        catalog_key = load_private_key(args.catalog_key)
        publisher_key = load_private_key(args.publisher_key)
        trust = MarketTrust(
            {args.catalog_id: {args.catalog_key_id: bytes.fromhex(_public_hex(catalog_key))}},
            {args.key_id: bytes.fromhex(_public_hex(publisher_key))},
        )
        source = Path(args.source).resolve()
        if not source.is_dir():
            raise MarketError("market_invalid", "source must be a directory")
        out = Path(args.out).resolve()
        if out == source or source.is_relative_to(out) or out.is_relative_to(source):
            raise MarketError("market_invalid", "output must be outside the source tree")
        if out.exists() and not args.force:
            raise MarketError("market_invalid", "output exists; --force is required")
        out.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(dir=out.parent, prefix=f".{out.name}.tmp-"))
        packages = staging / "packages"
        packages.mkdir(parents=True, exist_ok=True)
        entries: list[dict] = []
        seen: set[tuple[str, str]] = set()
        for directory in sorted(path for path in source.iterdir() if path.is_dir()):
            if directory.is_symlink() or not directory.resolve().is_relative_to(source):
                raise MarketError(
                    "market_unsafe", f"{directory.name}: source package escapes the source"
                )
            market, files = _load_source(directory)
            identity = (market.get("id"), market.get("version"))
            if identity in seen:
                raise MarketError("market_invalid", f"duplicate package {identity}")
            seen.add(identity)
            manifest, digest = _sign_package(market, files, publisher_key, args.key_id)
            data = _package_zip(files, manifest)
            verify_market_package_bytes(data, trust)
            (packages / f"{market['id']}-{market['version']}.zip").write_bytes(data)
            entries.append(_entry(market, digest))
        if not entries:
            raise MarketError("market_invalid", "source tree has no packages")
        index = MarketIndex(
            schema_version=1,
            catalog_id=args.catalog_id,
            generated_at=datetime.now(timezone.utc),
            entries=entries,
            signature="0" * 128,
            key_id=args.catalog_key_id,
        )
        index = index.model_copy(
            update={"signature": sign_digest(catalog_digest(index), catalog_key)}
        )
        (staging / "index.json").write_text(index.model_dump_json(), encoding="utf-8")
        backup: Path | None = None
        if out.exists():
            backup = Path(tempfile.mkdtemp(dir=out.parent, prefix=f".{out.name}.old-"))
            backup.rmdir()
            os.replace(out, backup)
        try:
            os.replace(staging, out)
        except OSError:
            if backup is not None:
                os.replace(backup, out)
            raise
        if backup is not None:
            if backup.is_dir():
                shutil.rmtree(backup, ignore_errors=True)
            else:
                backup.unlink(missing_ok=True)
        staging = None
    except MarketError as exc:
        print(f"market build failed: {exc.code}: {exc}", file=sys.stderr)
        return 1
    except PublishUnavailable:
        print("market build failed: market_unavailable: signing key is unusable", file=sys.stderr)
        return 1
    except (OSError, UnicodeDecodeError):
        print(
            "market build failed: market_unavailable: cannot read source or write output",
            file=sys.stderr,
        )
        return 1
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
    print(f"built {len(entries)} packages into {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
