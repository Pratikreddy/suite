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
        notes="Pull: browser discovery of NEW posts (one dedicated CDP page, auto-open/close), fx enrichment + media download over HTTP, then sync into Suite.",
    ),
]


def _json_or_tail(text: str) -> dict[str, Any]:
    try:
        payload = json.loads(text or "{}")
    except json.JSONDecodeError:
        return {"stdout_tail": (text or "")[-2000:]}
    return payload if isinstance(payload, dict) else {"payload": payload}


def _tail(text: str, limit: int = 2000) -> str:
    return (text or "")[-limit:]


def _parse_kv_summary(line: str, prefix: str) -> dict[str, Any]:
    if line.startswith(prefix):
        line = line[len(prefix):].strip()
    summary: dict[str, Any] = {"line": line}
    for part in line.split():
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        value = value.rstrip(",")
        try:
            summary[key] = int(value)
            continue
        except ValueError:
            pass
        try:
            summary[key] = float(value.rstrip("s"))
            continue
        except ValueError:
            summary[key] = value
    return summary


def _summarize_recapture(stdout: str) -> dict[str, Any]:
    lines = [line.strip() for line in (stdout or "").splitlines() if line.strip()]
    for line in reversed(lines):
        if line.startswith("[lite] done="):
            return _parse_kv_summary(line, "[lite]")
        if line.startswith("[lite] ABORT:"):
            return {"abort": line.removeprefix("[lite] ABORT:").strip(), "line": line}
    return {"stdout_tail": _tail(stdout)}


def _summarize_media(stdout: str) -> dict[str, Any]:
    lines = [line.strip() for line in (stdout or "").splitlines() if line.strip()]
    for line in reversed(lines):
        if line.startswith("[media] posts="):
            return _parse_kv_summary(line, "[media]")
    return {"stdout_tail": _tail(stdout)}


def _run_command(cmd: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True)


def collect_and_sync(max_posts: int = 100, *, discover_browser: bool = True) -> dict[str, Any]:
    """Pull = discover NEW posts, then enrich them, then sync.

    Discovery MUST use the browser path: HTTP mirrors (fxtwitter) can only
    fetch posts by id, they cannot browse a timeline. `twit collect fresh`
    self-manages ONE dedicated CDP Chrome (opens if needed, single profile
    page, closes after) — this is not the tab-explosion path; that was the
    parallel recapture, which is retired (see documentation/
    2026-07-04-x-recapture-migration.md).
    """
    from backend.sync import manager as suite_data_sync
    from backend.api import read_api as R

    result: dict[str, Any] = {
        "status": "ok",
        "mode": "browser_discovery_then_no_browser_enrichment" if discover_browser else "no_browser_enrichment_only",
        "browser_discovery": bool(discover_browser),
    }
    if discover_browser:
        env = os.environ.copy()
        env.update(R._twit_env())
        cmd = [str(R.TWIT_PYTHON), "-m", "twit", "collect", "fresh", "--max-posts", str(max_posts)]
        proc = _run_command(cmd, cwd=R.TWIT_ROOT, env=env)
        collect = _json_or_tail(proc.stdout)
        result["collect"] = {
            "returncode": proc.returncode,
            "command": cmd,
            "summary": collect,
            "stderr_tail": _tail(proc.stderr),
        }
        # surface the run counts where _parse_x_pull_output expects them
        if isinstance(collect.get("run"), dict) or "posts_saved" in collect:
            result["collect"].update({k: collect.get(k) for k in ("posts_saved", "duplicates", "failures", "replies_saved", "run", "stats") if k in collect})
        if proc.returncode != 0:
            result["status"] = "collect_failed"
            return result
    else:
        result["collect"] = {
            "returncode": 0,
            "skipped": True,
            "reason": "browser discovery explicitly disabled (--no-discover)",
        }

    recapture_path = ROOT / "agent-ops" / "onetime" / "x_recapture_lite.py"
    recapture_cmd = [sys.executable, str(recapture_path), "--limit", str(max_posts)]
    recapture_proc = _run_command(recapture_cmd, cwd=ROOT)
    result["recapture"] = {
        "returncode": recapture_proc.returncode,
        "command": recapture_cmd,
        "summary": _summarize_recapture(recapture_proc.stdout),
        "stdout_tail": _tail(recapture_proc.stdout),
        "stderr_tail": _tail(recapture_proc.stderr),
        "warning": recapture_proc.returncode == 1,
    }
    if recapture_proc.returncode not in {0, 1}:
        result["status"] = "recapture_aborted"
        return result

    media_path = ROOT / "agent-ops" / "onetime" / "x_media_download.py"
    media_cmd = [sys.executable, str(media_path), "--limit", str(max_posts)]
    media_proc = _run_command(media_cmd, cwd=ROOT)
    result["media"] = {
        "returncode": media_proc.returncode,
        "command": media_cmd,
        "summary": _summarize_media(media_proc.stdout),
        "stdout_tail": _tail(media_proc.stdout),
        "stderr_tail": _tail(media_proc.stderr),
        "warning": media_proc.returncode != 0,
    }

    result["sync"] = suite_data_sync.sync_table("x", dry_run=False)
    if result["sync"].get("status") != "ok":
        result["status"] = "sync_failed"
    elif recapture_proc.returncode == 1 or media_proc.returncode != 0:
        result["status"] = "ok_with_warnings"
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
    parser.add_argument("--no-discover", action="store_true", help="Skip browser discovery (enrichment+sync only; no new posts will be found).")
    parser.add_argument("--media-quality-backfill", action="store_true", help="Re-fetch referenced X images at original quality, then sync.")
    parser.add_argument("--backfill-limit", type=int, default=0, help="Cap images scanned by --media-quality-backfill (0 = all).")
    parser.add_argument("--import-archive", metavar="PATH", help="One-time import of an official X data-export archive (zip or extracted dir), then sync.")
    args = parser.parse_args(argv)
    if args.import_archive:
        result = import_archive(args.import_archive)
    elif args.media_quality_backfill:
        result = media_quality_backfill(limit=args.backfill_limit)
    else:
        result = collect_and_sync(args.max_posts, discover_browser=not args.no_discover)
    print(json.dumps(result, indent=2, sort_keys=True))
    if args.media_quality_backfill or args.import_archive:
        return 0 if result.get("status") == "ok" else 1
    return 0 if result.get("status") in {"ok", "ok_with_warnings"} and result.get("sync", {}).get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
