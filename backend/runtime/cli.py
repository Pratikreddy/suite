"""The one root production command surface for Suite."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from backend.db.migrate import MigrationError
from backend.db.connection import connect
from backend.quality.identity_time_audit import CleanlinessAuditError, run_cleanliness_audit
from backend.x.history_migration import XHistoryMigrationError, migrate_history

from .config import RuntimeConfigError, load_runtime_config
from .dependencies import DependencyError, install_dependencies
from .infra import InfraError
from .processes import ProcessOwnershipError
from .supervisor import (
    SupervisorError,
    check_runtime,
    migrate_configured_database,
    runtime_status,
    setup_runtime,
    start_runtime,
    stop_runtime,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", default=".env")
    parser.add_argument("--json", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("setup", help="Validate config/tools/pins and create runtime dirs")
    setup.add_argument("--install-dependencies", action="store_true")
    commands.add_parser("check", help="Verify configuration and current readiness")
    commands.add_parser("migrate", help="Migrate only the configured PostgreSQL database")
    commands.add_parser("start", help="Start infra and the closed managed service set")
    commands.add_parser("stop", help="Stop only proven owned process groups and project infra")
    commands.add_parser("status", help="Show process identity and readiness")
    commands.add_parser(
        "cleanliness",
        help="Audit Child/Father identities, folding ratios, source lanes, and timestamps",
    )
    x_history = commands.add_parser(
        "x-history",
        help="Verify or append the SQLite X version history to PostgreSQL",
    )
    x_history.add_argument("--sqlite-path", required=True)
    x_history.add_argument("--apply", action="store_true")
    logs = commands.add_parser("logs", help="Read a managed service log")
    logs.add_argument("service", nargs="?", default="")
    logs.add_argument("--lines", type=int, default=100)
    return parser


def _render(payload: Any, json_output: bool) -> None:
    if json_output:
        print(json.dumps(payload, indent=2, sort_keys=True, default=str))
        return
    if isinstance(payload, dict) and set(payload) >= {"status"}:
        print(f"Suite: {payload['status']}")
    print(json.dumps(payload, indent=2, sort_keys=True, default=str))


def _logs(config: Any, service: str, lines: int) -> dict[str, Any]:
    allowed = {"web", "orchestrator"}
    if not service:
        return {
            "status": "ok",
            "services": sorted(allowed),
            "log_dir": str(config.log_dir),
        }
    if service not in allowed:
        raise RuntimeConfigError(f"unknown managed log service: {service}")
    path = config.log_dir / f"{service}.log"
    if not path.is_file():
        return {"status": "empty", "service": service, "path": str(path), "lines": []}
    bounded = max(1, min(int(lines), 5000))
    selected = path.read_text(encoding="utf-8", errors="replace").splitlines()[-bounded:]
    return {"status": "ok", "service": service, "path": str(path), "lines": selected}


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        config = load_runtime_config(args.env_file)
        if args.command == "setup":
            if args.install_dependencies:
                install_dependencies(config)
            payload = setup_runtime(config)
        elif args.command == "check":
            payload = check_runtime(config)
        elif args.command == "migrate":
            payload = migrate_configured_database(config)
        elif args.command == "start":
            payload = start_runtime(config)
        elif args.command == "stop":
            payload = stop_runtime(config)
        elif args.command == "status":
            payload = runtime_status(config)
        elif args.command == "cleanliness":
            connection = connect(config.postgres_dsn)
            try:
                payload = run_cleanliness_audit(connection)
            finally:
                connection.close()
        elif args.command == "x-history":
            payload = migrate_history(
                sqlite_path=Path(args.sqlite_path),
                dsn=config.postgres_dsn,
                apply=bool(args.apply),
            )
        else:
            payload = _logs(config, args.service, args.lines)
        _render(payload, args.json)
        if args.command in {"status", "check", "cleanliness"} and payload.get("status") not in {"ok", "ready", "clean"}:
            return 3
        if args.command == "x-history" and not payload.get("ok"):
            return 3
        return 0
    except (
        RuntimeConfigError,
        DependencyError,
        InfraError,
        ProcessOwnershipError,
        SupervisorError,
        MigrationError,
        CleanlinessAuditError,
        XHistoryMigrationError,
    ) as exc:
        error = {
            "status": "error",
            "error_code": str(getattr(exc, "error_code", "runtime_error")),
            "error": str(exc),
            "command": args.command,
        }
        print(json.dumps(error, indent=2, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
