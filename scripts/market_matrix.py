#!/usr/bin/env python3
"""Print a read-only compatibility matrix for a signed market catalog (SLICE-400)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from adk_agent import __version__  # noqa: E402
from adk_agent.core.market import platform_supports  # noqa: E402
from adk_agent.core.market_cli import CliToolSpec  # noqa: E402
from adk_agent.core.scenarios import version_tuple  # noqa: E402
from adk_agent.registry.market import (  # noqa: E402
    LoadedMarketPackage,
    MarketError,
    MarketTrust,
    fetch_market_package,
    filter_revoked_entries,
    verify_market_index,
)


def _cli_requires(loaded: LoadedMarketPackage) -> dict[str, object]:
    asset = next(item for item in loaded.package.assets if item.type == "cli")
    spec = CliToolSpec.model_validate_json(loaded.files[asset.path])
    return {
        "os": list(spec.requires.os),
        "binaries": [
            {"name": binary.name, "version": binary.version} for binary in spec.requires.binaries
        ],
    }


def _format_requires(requires: dict[str, object] | None) -> str:
    if requires is None:
        return "-"
    binaries = ",".join(
        item["name"] + (item["version"] or "")
        for item in requires["binaries"]  # type: ignore[index]
    )
    return f"os={'/'.join(requires['os'])}; binaries={binaries}"  # type: ignore[arg-type]


def _matrix(catalog, trust: MarketTrust, platform_version: str) -> dict[str, object]:
    installable = filter_revoked_entries(catalog.index.entries, catalog.revocations)
    revoked = len(catalog.index.entries) - len(installable)
    rows: list[dict[str, object]] = []
    for entry in installable:
        supported = platform_supports(entry.platform, platform_version)
        requires = None
        if entry.kind == "cli" and supported:
            loaded = fetch_market_package(catalog, entry, trust, platform_version=platform_version)
            requires = _cli_requires(loaded)
        rows.append(
            {
                "id": entry.id,
                "kind": entry.kind,
                "version": entry.version,
                "platform": {"min": entry.platform.min, "max": entry.platform.max},
                "supported": supported,
                "requires": requires,
            }
        )
    supported_count = sum(1 for row in rows if row["supported"])
    return {
        "platform_version": platform_version,
        "total": len(rows),
        "supported": supported_count,
        "unsupported": len(rows) - supported_count,
        "revoked": revoked,
        "rows": rows,
    }


def _print_table(matrix: dict[str, object]) -> None:
    headers = ("supported", "id", "kind", "version", "platform", "requires")
    body = [
        (
            "yes" if row["supported"] else "no",
            row["id"],
            row["kind"],
            row["version"],
            f"{row['platform']['min']}-{row['platform']['max']}",
            _format_requires(row["requires"]),
        )
        for row in matrix["rows"]
    ]
    widths = [max(len(text) for text in column) for column in zip(headers, *body, strict=False)]
    for line in (headers, *body):
        print(
            "  ".join(text.ljust(width) for text, width in zip(line, widths, strict=False)).rstrip()
        )
    print(
        f"matrix: {matrix['total']} entries, {matrix['supported']} supported, "
        f"{matrix['unsupported']} unsupported, {matrix['revoked']} revoked"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="market_matrix")
    parser.add_argument("--catalog", required=True, help="catalog directory or URL")
    parser.add_argument("--market-keys", required=True, help="catalog and publisher keys")
    parser.add_argument("--platform-version", default=__version__, help="version to evaluate")
    parser.add_argument("--check", action="store_true", help="fail on unsupported entries")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)
    try:
        try:
            version_tuple(args.platform_version)
        except ValueError:
            raise MarketError(
                "market_invalid", "--platform-version is not a semver version"
            ) from None
        trust = MarketTrust.from_json(Path(args.market_keys).read_text(encoding="utf-8"))
        catalog = verify_market_index(args.catalog, trust, with_revocations=True)
        matrix = _matrix(catalog, trust, args.platform_version)
    except MarketError as exc:
        print(f"market matrix failed: {exc.code}: {exc}", file=sys.stderr)
        return 1
    except (OSError, UnicodeDecodeError) as exc:
        print(f"market matrix failed: market_unavailable: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(matrix, indent=2, sort_keys=True))
    else:
        _print_table(matrix)
    return 1 if args.check and matrix["unsupported"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
