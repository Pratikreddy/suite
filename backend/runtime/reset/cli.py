"""Safe reset preparation commands; no live destructive command exists here."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .cleanup import build_cleanup_inventory, verify_cleanup
from .errors import ResetError
from .prepare import prepare_disposable_database
from .util import load_json_object, write_new_private_json


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scratch-check")
    inventory = commands.add_parser("inventory")
    inventory.add_argument("--root", type=Path, required=True)
    inventory.add_argument("--output", type=Path)
    verify = commands.add_parser("verify-cleanup")
    verify.add_argument("--root", type=Path, required=True)
    verify.add_argument("--before", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "scratch-check":
            dsn = os.environ.get("SUITE_TEST_ADMIN_DSN", "").strip()
            if not dsn:
                raise ResetError("SUITE_TEST_ADMIN_DSN is required for the scratch-only check")
            payload = prepare_disposable_database(dsn)
        elif args.command == "inventory":
            payload = build_cleanup_inventory(args.root)
            if args.output:
                write_new_private_json(args.output, payload)
        else:
            payload = verify_cleanup(args.root, load_json_object(args.before))
        print(json.dumps(payload, indent=2, sort_keys=True, default=str))
        return 0 if payload.get("status") not in {"incomplete", "error"} else 3
    except (ResetError, OSError, ValueError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
