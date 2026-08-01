"""CLI for Father-only PostgreSQL search, derived Redis cache, and offline RAG."""

from __future__ import annotations

import argparse
import json
import os
import sys

from backend.db.connection import connect

from .cache import RedisClient, search_with_cache
from .father import FatherSearchError, search_father
from .rag import OfflineRagError, retrieve_offline


def _csv(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in str(value or "").split(",") if item.strip())


def _dsn(value: str | None) -> str:
    resolved = value or os.environ.get("SUITE_DATABASE_URL")
    if not resolved:
        raise FatherSearchError("database DSN is required via --dsn or SUITE_DATABASE_URL")
    return resolved


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("search", "cached-search", "rag"):
        command = commands.add_parser(name)
        command.add_argument("--query", required=True)
        command.add_argument("--limit", type=int, default=10 if name == "rag" else 25)
        command.add_argument("--privacy", default="private,internal,public_safe")
        command.add_argument("--sources", default="")
        command.add_argument("--kinds", default="")
        command.add_argument("--event-from")
        command.add_argument("--event-to")
        if name == "cached-search":
            command.add_argument("--redis-host", default="127.0.0.1")
            command.add_argument("--redis-port", type=int, default=6379)
            command.add_argument("--ttl-seconds", type=int, default=30)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    connection = None
    try:
        connection = connect(_dsn(args.dsn))
        kwargs = {
            "limit": args.limit,
            "privacy_levels": _csv(args.privacy),
            "source_systems": _csv(args.sources),
            "kinds": _csv(args.kinds),
            "event_from": args.event_from,
            "event_to": args.event_to,
        }
        if args.command == "search":
            result = search_father(connection, args.query, **kwargs)
        elif args.command == "cached-search":
            result = search_with_cache(
                connection,
                args.query,
                redis_client=RedisClient(host=args.redis_host, port=args.redis_port),
                ttl_seconds=args.ttl_seconds,
                **kwargs,
            )
        else:
            result = retrieve_offline(connection, args.query, **kwargs)
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
        return 0
    except (FatherSearchError, OfflineRagError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}), file=sys.stderr)
        return 2
    finally:
        if connection is not None:
            try:
                connection.rollback()
            except Exception:
                pass
            connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
