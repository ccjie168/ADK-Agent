#!/usr/bin/env python3
"""Verify a market catalog and every package (ADR-0059)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from adk_agent.registry.market import (  # noqa: E402
    MarketError,
    MarketTrust,
    fetch_market_package,
    verify_market_index,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="check_market")
    parser.add_argument("--catalog", required=True, help="catalog directory or URL")
    parser.add_argument("--market-keys", required=True, help="catalog and publisher keys")
    args = parser.parse_args(argv)
    try:
        trust = MarketTrust.from_json(Path(args.market_keys).read_text(encoding="utf-8"))
        catalog = verify_market_index(args.catalog, trust)
        for entry in catalog.index.entries:
            fetch_market_package(catalog, entry, trust)
    except MarketError as exc:
        print(f"market check failed: {exc.code}: {exc}", file=sys.stderr)
        return 1
    except (OSError, UnicodeDecodeError) as exc:
        print(f"market check failed: market_unavailable: {exc}", file=sys.stderr)
        return 1
    print(f"verified {len(catalog.index.entries)} entries")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
