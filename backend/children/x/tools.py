#!/usr/bin/env python3
"""X child tools."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.children.shared import tool

TOOLS = [
    tool(
        "x_pull",
        label="Collect fresh X",
        table="x",
        mechanism="full_tool",
        status="active",
        action_path="/api/palimpsest/actions/x/sync",
        entrypoint="backend/children/x/tools.py --max-posts 100",
        notes="Runs the existing collector, then syncs x rows into Suite.",
    ),
]


def _json_or_tail(text: str) -> dict[str, Any]:
    try:
        payload = json.loads(text or "{}")
    except json.JSONDecodeError:
        return {"stdout_tail": (text or "")[-2000:]}
    return payload if isinstance(payload, dict) else {"payload": payload}


def collect_and_sync(max_posts: int = 100) -> dict[str, Any]:
    from backend.sync import manager as suite_data_sync
    from backend.api import read_api as R

    env = os.environ.copy()
    env.update(R._twit_env())
    cmd = [str(R.TWIT_PYTHON), "-m", "twit", "collect", "fresh", "--max-posts", str(max_posts)]
    proc = subprocess.run(cmd, cwd=str(R.TWIT_ROOT), env=env, capture_output=True, text=True)
    collect = _json_or_tail(proc.stdout)
    result: dict[str, Any] = {
        "status": "collect_failed" if proc.returncode else "ok",
        "collect_returncode": proc.returncode,
        "collect_command": cmd,
        "collect": collect,
        "stderr_tail": (proc.stderr or "")[-2000:],
    }
    if proc.returncode == 0:
        result["sync"] = suite_data_sync.sync_table("x", dry_run=False)
    return result


def media_quality_backfill(limit: int = 0) -> dict[str, Any]:
    from backend.sync import manager as suite_data_sync

    result = suite_data_sync.x_media_quality_backfill(limit=limit)
    if result.get("upgraded"):
        result["sync"] = suite_data_sync.sync_table("x", dry_run=False)
    return result


def import_archive(archive_path: str, download_media: bool = True) -> dict[str, Any]:
    from backend.sync import manager as suite_data_sync
    from backend.api import read_api as R

    env = os.environ.copy()
    env.update(R._twit_env())
    cmd = [str(R.TWIT_PYTHON), "-m", "twit", "import-archive", archive_path]
    if not download_media:
        cmd.append("--no-media-copy")
    proc = subprocess.run(cmd, cwd=str(R.TWIT_ROOT), env=env, capture_output=True, text=True)
    result: dict[str, Any] = {
        "status": "import_failed" if proc.returncode else "ok",
        "import_returncode": proc.returncode,
        "import_command": cmd,
        "import": _json_or_tail(proc.stdout),
        "stderr_tail": (proc.stderr or "")[-2000:],
    }
    if proc.returncode == 0:
        result["sync"] = suite_data_sync.sync_table("x", dry_run=False)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-posts", type=int, default=100)
    parser.add_argument("--media-quality-backfill", action="store_true", help="Re-fetch referenced X images at original quality, then sync.")
    parser.add_argument("--backfill-limit", type=int, default=0, help="Cap images scanned by --media-quality-backfill (0 = all).")
    parser.add_argument("--import-archive", metavar="PATH", help="One-time import of an official X data-export archive (zip or extracted dir), then sync.")
    args = parser.parse_args(argv)
    if args.import_archive:
        result = import_archive(args.import_archive)
    elif args.media_quality_backfill:
        result = media_quality_backfill(limit=args.backfill_limit)
    else:
        result = collect_and_sync(args.max_posts)
    print(json.dumps(result, indent=2, sort_keys=True))
    if args.media_quality_backfill or args.import_archive:
        return 0 if result.get("status") == "ok" else 1
    return 0 if result.get("status") == "ok" and result.get("sync", {}).get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
