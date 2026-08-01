"""Operator CLI for PostgreSQL jobs and explicit outbox delivery."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from backend.db.connection import connect

from .broker import BrokerError, RpkBroker
from .models import JobValidationError
from .repository import (
    JobDatabaseError,
    cancel_job,
    dispatch_outbox,
    get_job,
    list_job_events,
    replay_dead_letter,
    replay_outbox,
    submit_job,
)
from .worker import BUILTIN_HANDLERS, run_one


def _dsn(value: str | None) -> str:
    resolved = value or os.environ.get("SUITE_DATABASE_URL")
    if not resolved:
        raise JobValidationError("database DSN is required via --dsn or SUITE_DATABASE_URL")
    return resolved


def _object(value: str, name: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise JobValidationError(f"{name} must be valid JSON") from exc
    if not isinstance(parsed, dict):
        raise JobValidationError(f"{name} must be a JSON object")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn")
    commands = parser.add_subparsers(dest="command", required=True)

    submit = commands.add_parser("submit")
    submit.add_argument("--idempotency-key", required=True)
    submit.add_argument("--job-type", required=True)
    submit.add_argument("--lane", required=True)
    submit.add_argument("--lock-scope", default="")
    submit.add_argument("--payload-json", default="{}")
    submit.add_argument("--priority", type=int, default=100)
    submit.add_argument("--max-attempts", type=int, default=3)
    submit.add_argument("--base-backoff-ms", type=int, default=1000)
    submit.add_argument("--max-backoff-ms", type=int, default=60000)
    submit.add_argument("--timeout-seconds", type=int, default=300)

    status = commands.add_parser("status")
    status.add_argument("--job-id", required=True)
    events = commands.add_parser("events")
    events.add_argument("--job-id", required=True)
    cancel = commands.add_parser("cancel")
    cancel.add_argument("--job-id", required=True)
    cancel.add_argument("--reason", required=True)

    run = commands.add_parser("run-once")
    run.add_argument("--worker-id", required=True)
    run.add_argument("--lease-seconds", type=int, default=30)

    dispatch = commands.add_parser("dispatch-outbox")
    dispatch.add_argument("--limit", type=int, default=100)
    dispatch.add_argument(
        "--container",
        help="Redpanda container override; defaults to the configured Compose project",
    )
    dispatch.add_argument("--brokers", default="127.0.0.1:19092")
    dispatch.add_argument("--timeout-seconds", type=int, default=8)

    replay = commands.add_parser("replay-dead-letter")
    replay.add_argument("--job-id", required=True)
    replay.add_argument("--replay-key", required=True)
    outbox = commands.add_parser("replay-outbox")
    outbox.add_argument("--outbox-id", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    connection = None
    try:
        connection = connect(_dsn(args.dsn))
        if args.command == "submit":
            request = {
                "idempotency_key": args.idempotency_key,
                "job_type": args.job_type,
                "lane": args.lane,
                "payload": _object(args.payload_json, "payload-json"),
                "priority": args.priority,
                "max_attempts": args.max_attempts,
                "base_backoff_ms": args.base_backoff_ms,
                "max_backoff_ms": args.max_backoff_ms,
                "timeout_seconds": args.timeout_seconds,
            }
            if args.lock_scope:
                request["lock_scope"] = args.lock_scope
            job, created = submit_job(connection, request)
            result = {"status": "ok", "created": created, "job": job}
        elif args.command == "status":
            result = {"status": "ok", "job": get_job(connection, args.job_id)}
        elif args.command == "events":
            result = {"status": "ok", "events": list_job_events(connection, args.job_id)}
        elif args.command == "cancel":
            job, changed = cancel_job(connection, job_id_value=args.job_id, reason=args.reason)
            result = {"status": "ok", "changed": changed, "job": job}
        elif args.command == "run-once":
            result = run_one(
                connection,
                handlers=BUILTIN_HANDLERS,
                worker_id=args.worker_id,
                lease_seconds=args.lease_seconds,
            )
        elif args.command == "dispatch-outbox":
            broker = RpkBroker(
                container=args.container,
                brokers=args.brokers,
                timeout_seconds=args.timeout_seconds,
            )
            result = dispatch_outbox(connection, broker, limit=args.limit)
        elif args.command == "replay-dead-letter":
            job, created = replay_dead_letter(
                connection,
                job_id_value=args.job_id,
                replay_key=args.replay_key,
            )
            result = {"status": "ok", "created": created, "job": job}
        else:
            result = {"status": "ok", "outbox": replay_outbox(connection, args.outbox_id)}
        print(json.dumps(result, indent=2, sort_keys=True, default=str))
        return 0
    except (JobValidationError, JobDatabaseError, BrokerError) as exc:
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
