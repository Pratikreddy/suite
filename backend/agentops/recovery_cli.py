"""Administrative CLI for the frozen-to-v2 Agent Ops migration."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from backend.db.connection import connect

from .recovery import migrate_recovery, recovery_plan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="suite-agentops-recovery")
    parser.add_argument("--frozen-dsn-env", default="SUITE_RECOVERY_DATABASE_URL")
    parser.add_argument("--ledger", required=True, type=Path)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args(argv)
    frozen_dsn = os.environ.get(args.frozen_dsn_env, "").strip()
    target_dsn = os.environ.get("SUITE_DATABASE_URL", "").strip()
    if not frozen_dsn or not target_dsn:
        raise SystemExit("recovery and target PostgreSQL DSNs are required")
    frozen = connect(frozen_dsn)
    try:
        requests, plan = recovery_plan(frozen, args.ledger)
    finally:
        frozen.close()
    result: dict[str, object] = {"plan": plan, "applied": False}
    if args.apply:
        target = connect(target_dsn)
        try:
            result["result"] = migrate_recovery(target, requests, limit=args.limit)
        finally:
            target.close()
        result["applied"] = True
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
