#!/usr/bin/env python3
"""Build and verify the Palimpsest assistant usage v2 private index."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


SUITE_ROOT = Path(__file__).resolve().parents[2]
PALIMPSEST_ROOT = Path(__file__).resolve().parents[1]
for path in (PALIMPSEST_ROOT, SUITE_ROOT / "switchboard", SUITE_ROOT):
    text = str(path)
    if text not in sys.path:
        sys.path.insert(0, text)

from suite.walls.assistant_usage.index import (
    DEFAULT_INDEX_ROOT,
    build_incremental_index_payload,
    build_index_payload,
    load_index,
    materialize_index,
    validate_index,
)
from suite.walls.assistant_usage.records import DEFAULT_TIMEZONE


def add_source_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--codex-sessions", type=Path, default=Path.home() / ".codex" / "sessions")
    parser.add_argument("--claude-projects", type=Path, default=Path.home() / ".claude" / "projects")
    parser.add_argument("--web-export-dir", type=Path, default=Path.home() / "Downloads")
    parser.add_argument("--index-root", type=Path, default=DEFAULT_INDEX_ROOT)
    parser.add_argument("--timezone", default=DEFAULT_TIMEZONE)
    parser.add_argument("--write-private", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--json", action="store_true")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    add_source_args(build)
    append = sub.add_parser("append")
    add_source_args(append)
    verify = sub.add_parser("verify")
    verify.add_argument("--index-root", type=Path, default=DEFAULT_INDEX_ROOT)
    verify.add_argument("--json", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.command == "verify":
        payload = load_index(args.index_root)
        validate_index(list(payload.get("rows") or []), payload.get("quality") or {})
        result = {"ok": True, "row_count": payload.get("row_count", 0), "index_root": str(args.index_root)}
        print(json.dumps(result, indent=2, sort_keys=True) if args.json else f"ok rows={result['row_count']}")
        return 0

    if args.command == "append":
        payload = build_incremental_index_payload(
            codex_sessions=args.codex_sessions,
            claude_projects=args.claude_projects,
            web_export_dir=args.web_export_dir,
            index_root=args.index_root,
            timezone_name=args.timezone,
        )
    else:
        payload = build_index_payload(
            codex_sessions=args.codex_sessions,
            claude_projects=args.claude_projects,
            web_export_dir=args.web_export_dir,
            timezone_name=args.timezone,
        )
    if args.write_private:
        materialize_index(payload, args.index_root)
    if args.verify:
        verify_payload = load_index(args.index_root) if args.write_private else payload
        validate_index(list(verify_payload.get("rows") or []), verify_payload.get("quality") or {})
    summary = {
        "ok": True,
        "row_count": payload["row_count"],
        "sources": payload["sources"],
        "quality": payload["quality"],
        "incremental": payload.get("incremental") or {},
        "index_root": str(args.index_root),
        "written": bool(args.write_private),
    }
    print(json.dumps(summary, indent=2, sort_keys=True) if args.json else f"ok rows={payload['row_count']} written={bool(args.write_private)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
