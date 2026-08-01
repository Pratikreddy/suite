"""No-network CLI for model-gate validation, fake runs, review, and audit reads."""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from typing import Any

from .api import (
    receipt_api_payload,
    review_api_payload,
    run_api_payload,
    status_api_payload,
    validate_api_payload,
)
from .contracts import canonical_json
from .postgres import connect_from_env
from .providers import FakeProvider


MAX_STDIN_BYTES = 1_000_000


def _stdin_object() -> dict[str, Any]:
    raw = sys.stdin.read(MAX_STDIN_BYTES + 1)
    if len(raw.encode("utf-8")) > MAX_STDIN_BYTES:
        raise ValueError("stdin JSON exceeds 1000000 bytes")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("stdin JSON must be an object")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="suite-model-gate",
        description="Validate and review PostgreSQL model receipts; no network provider is bundled.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate", help="validate stdin request without a provider call or write")
    commands.add_parser("run-fake", help="run explicit no-network fake provider from stdin")
    commands.add_parser("review", help="append one review transition from stdin")
    commands.add_parser("status", help="read admin receipt state totals")
    receipt = commands.add_parser("receipt", help="read one admin receipt")
    receipt.add_argument("receipt_id")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command in {"validate", "review", "run-fake"}:
            body = _stdin_object()
        else:
            body = {}
    except (ValueError, json.JSONDecodeError) as exc:
        print(canonical_json({"ok": False, "error": "invalid_json", "detail": str(exc)}))
        return 2
    try:
        connection = connect_from_env()
    except Exception:
        print(canonical_json({"ok": False, "error": "database_connect_failed"}))
        return 3
    try:
        if args.command == "validate":
            status, payload = validate_api_payload(connection, body)
        elif args.command == "review":
            status, payload = review_api_payload(connection, body)
        elif args.command == "status":
            status, payload = status_api_payload(connection)
        elif args.command == "receipt":
            status, payload = receipt_api_payload(connection, args.receipt_id)
        else:
            request_body = body.get("request")
            fake = body.get("fake_provider")
            if not isinstance(request_body, dict) or not isinstance(fake, dict):
                status, payload = 400, {
                    "ok": False,
                    "error": "run_fake_requires_request_and_fake_provider_objects",
                }
            else:
                provider = FakeProvider(
                    normalized_output=fake.get("normalized_output", {}),
                    raw_output=fake.get("raw_output"),
                    model_id=str(fake.get("model_id") or "fake/suite-model"),
                    tokens_input=int(fake.get("tokens_input", 11)),
                    tokens_output=int(fake.get("tokens_output", 7)),
                    tokens_total=int(fake.get("tokens_total", 23)),
                    token_details=fake.get("token_details", {}),
                    cost_usd=Decimal(str(fake.get("cost_usd", "0"))),
                    fail_reason=str(fake.get("fail_reason") or ""),
                )
                status, payload = run_api_payload(connection, request_body, provider)
    finally:
        connection.close()
    print(canonical_json(payload))
    if status in {200, 201}:
        return 0
    return 3 if status == 503 else 2


if __name__ == "__main__":
    raise SystemExit(main())
