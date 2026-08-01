"""CLI for explicit PostgreSQL collector preflight and bounded local JSON intake."""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Sequence

from backend.db.connection import connect

from .providers import FixtureProvider, LocalJsonProvider, UnconfiguredProvider
from .registry import LANES, lane_spec
from .service import preflight_collector, run_collector


def _dsn(explicit: str) -> str:
    value = explicit.strip() or os.environ.get("SUITE_DATABASE_URL", "").strip()
    if not value:
        raise SystemExit("--dsn or SUITE_DATABASE_URL is required; no SQLite/live fallback exists")
    return value


def _observed(value: str) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise SystemExit("--observed-at must include a timezone")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", default="")
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="Persist configured/unconfigured source truth")
    status.add_argument("--lane", required=True, choices=sorted(LANES))
    status.add_argument("--provider", default="")
    status.add_argument("--config-key", required=True)
    status.add_argument("--configured", action="store_true")

    run = sub.add_parser("run-json", help="Ingest one bounded JSON or JSONL source")
    run.add_argument("--lane", required=True, choices=sorted(LANES))
    run.add_argument("--input", required=True, type=Path)
    run.add_argument("--provider", default="")
    run.add_argument("--config-key", required=True)
    run.add_argument("--idempotency-key", required=True)
    run.add_argument("--limit", type=int, default=100)
    run.add_argument("--observed-at", default="")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    spec = lane_spec(args.lane)
    provider_name = (args.provider or spec.default_provider).strip()
    conn = connect(_dsn(args.dsn))
    try:
        if args.command == "status":
            if args.configured:
                provider = FixtureProvider(
                    (),
                    provider_name=provider_name,
                    configuration_key=args.config_key,
                )
            else:
                provider = UnconfiguredProvider(
                    provider_name=provider_name,
                    configuration_key=args.config_key,
                )
            status = preflight_collector(conn, args.lane, provider)
            print(
                json.dumps(
                    {
                        "status": status,
                        "lane": args.lane,
                        "provider": provider_name,
                        "configuration_key": args.config_key,
                    },
                    sort_keys=True,
                )
            )
            return 0

        provider = LocalJsonProvider(
            args.input,
            provider_name=provider_name,
            configuration_key=args.config_key,
        )
        result = run_collector(
            conn,
            args.lane,
            provider,
            idempotency_key=args.idempotency_key,
            limit=args.limit,
            observed_at=_observed(args.observed_at),
        )
        print(json.dumps(asdict(result), sort_keys=True, default=str))
        return 0 if result.status in {"success", "empty"} else 2
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
