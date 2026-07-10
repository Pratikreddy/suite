"""One-time administrative CLI for the frozen AI Chat recovery."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path

from backend.db.connection import connect
from backend.runtime.config import load_runtime_config

from .recovery import inspect_frozen_source, migrate_frozen_source


def _replace_database(dsn: str, database: str) -> str:
    from psycopg2.extensions import make_dsn, parse_dsn

    parts = parse_dsn(dsn)
    parts["dbname"] = database
    return make_dsn(**parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="suite-aichat-recovery")
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--source-database", default="suite_old_backend_20260710")
    parser.add_argument("--frozen-dump", required=True, type=Path)
    parser.add_argument("--idempotency-key", default="recover-aichats-20260710-frozen-v1")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    if args.source_database != "suite_old_backend_20260710":
        raise SystemExit("only the frozen suite_old_backend_20260710 database is accepted")
    root = Path(__file__).resolve().parents[2]
    os.environ.setdefault("SUITE_ROOT", str(root))
    config = load_runtime_config(args.env_file)
    source = connect(_replace_database(config.postgres_dsn, args.source_database))
    source.set_session(readonly=True)
    fingerprint = hashlib.sha256(args.frozen_dump.read_bytes()).hexdigest()
    try:
        plan = inspect_frozen_source(source)
        output: dict[str, object] = {"plan": plan, "applied": False, "dump_sha256": fingerprint}
        if args.apply:
            target = connect(config.postgres_dsn)
            try:
                output["result"] = migrate_frozen_source(
                    source, target, idempotency_key=args.idempotency_key,
                    input_fingerprint=fingerprint,
                )
            finally:
                target.close()
            output["applied"] = True
    finally:
        source.close()
    print(json.dumps(output, sort_keys=True, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
