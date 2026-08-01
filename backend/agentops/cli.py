"""CLI for PostgreSQL-backed Agent Ops consumption artifacts."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .api import build_api_payload, write_api_payload
from .models import AgentOpsValidationError, OutputSpec, canonical_json
from .path_safety import DEFAULT_BUILD_ROOT
from .postgres import connect_from_env


def _spec(value: str) -> OutputSpec:
    kind, separator, path = value.partition("=")
    if not separator:
        raise argparse.ArgumentTypeError("output must use KIND=RELATIVE_PATH")
    try:
        return OutputSpec(kind, path)
    except AgentOpsValidationError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="suite-agentops",
        description="Build disposable files from PostgreSQL Agent Ops truth.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    build = subparsers.add_parser("build", help="build Markdown/JSON/context outputs")
    build.add_argument(
        "--output-root",
        default=str(DEFAULT_BUILD_ROOT),
        help="ignored build directory (inside this repo it must be under runtime/)",
    )
    build.add_argument(
        "--output",
        action="append",
        type=_spec,
        help="requested KIND=RELATIVE_PATH; repeat for multiple outputs",
    )
    build.add_argument("--status", action="append", dest="statuses")
    build.add_argument("--privacy", action="append", dest="privacy_levels")
    build.add_argument("--dry-run", action="store_true")
    subparsers.add_parser(
        "write",
        help="append one validated JSON request read only from standard input",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "build":
        body: dict[str, object] = {"dry_run": args.dry_run}
        if args.output:
            body["outputs"] = [
                {"kind": spec.kind, "relative_path": spec.relative_path}
                for spec in args.output
            ]
        if args.statuses:
            body["statuses"] = args.statuses
        if args.privacy_levels:
            body["privacy_levels"] = args.privacy_levels
    else:
        raw = sys.stdin.read(10_000_001)
        if len(raw.encode("utf-8")) > 10_000_000:
            print(canonical_json({"ok": False, "error": "write_body_too_large"}, pretty=True), end="")
            return 2
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(
                canonical_json(
                    {"ok": False, "error": "invalid_json", "detail": str(exc)},
                    pretty=True,
                ),
                end="",
            )
            return 2
        if not isinstance(decoded, dict):
            print(canonical_json({"ok": False, "error": "write_body_must_be_object"}, pretty=True), end="")
            return 2
        body = decoded

    try:
        connection = connect_from_env()
    except Exception:  # never echo connection details, which may include credentials
        print(canonical_json({"ok": False, "error": "database_connect_failed"}, pretty=True), end="")
        return 3
    try:
        if args.command == "build":
            status, payload = build_api_payload(
                connection,
                body,
                configured_output_root=Path(args.output_root),
            )
        else:
            status, payload = write_api_payload(connection, body)
    finally:
        connection.close()
    print(canonical_json(payload, pretty=True), end="")
    if status in {200, 201}:
        return 0
    return 3 if status == 503 else 2


if __name__ == "__main__":
    sys.exit(main())
