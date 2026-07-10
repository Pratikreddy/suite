"""Secret-safe API credential bootstrap and revocation CLI."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime, timedelta

from backend.db.connection import connect

from .security import ALLOWED_SCOPES, create_api_token, revoke_api_token


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m backend.api_v2")
    parser.add_argument(
        "--dsn-env",
        default="SUITE_POSTGRES_DSN",
        help="environment variable containing PostgreSQL DSN (never pass a DSN on argv)",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("token-create", help="create and print one token exactly once")
    create.add_argument("--principal", required=True)
    create.add_argument(
        "--role", required=True, choices=("reader", "operator", "administrator", "owner")
    )
    create.add_argument("--scope", action="append", required=True, choices=sorted(ALLOWED_SCOPES))
    create.add_argument("--label", required=True)
    create.add_argument("--expires-hours", type=int, default=24)
    create.add_argument("--description", default="")
    revoke = commands.add_parser("token-revoke", help="revoke by public credential UUID")
    revoke.add_argument("--credential-id", required=True)
    revoke.add_argument("--reason", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    dsn = os.environ.get(args.dsn_env, "").strip()
    if not dsn:
        print(json.dumps({"ok": False, "error": f"{args.dsn_env} is required"}), file=sys.stderr)
        return 2
    connection = connect(dsn)
    try:
        if args.command == "token-create":
            if not 1 <= args.expires_hours <= 24 * 365:
                raise ValueError("expires-hours must be between 1 and 8760")
            result = create_api_token(
                connection,
                principal_name=args.principal,
                role=args.role,
                scopes=args.scope,
                label=args.label,
                expires_at=datetime.now(UTC) + timedelta(hours=args.expires_hours),
                description=args.description,
            )
        else:
            result = {
                "revocation_id": revoke_api_token(
                    connection,
                    credential_id=args.credential_id,
                    reason=args.reason,
                ),
                "status": "revoked",
            }
    except (ValueError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}), file=sys.stderr)
        return 2
    finally:
        connection.close()
    print(json.dumps({"ok": True, **result}, sort_keys=True))
    return 0
