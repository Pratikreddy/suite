from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .db import TwitDB
from .utils import utc_now


def write_run_report(
    db: TwitDB,
    run_id: str,
    runs_dir: Path,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    run = db.get_run(run_id)
    if run is None:
        raise ValueError(f"run not found: {run_id}")
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "generated_at": utc_now(),
        "run": run,
        "stats": db.stats(),
        "extra": extra or {},
    }
    (run_dir / "report.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (run_dir / "report.md").write_text(format_report(payload), encoding="utf-8")
    return {
        "run_id": run_id,
        "run_dir": str(run_dir),
        "report_json": str(run_dir / "report.json"),
        "report_md": str(run_dir / "report.md"),
    }


def latest_report(runs_dir: Path) -> dict[str, Any] | None:
    reports = sorted(runs_dir.glob("*/report.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    if not reports:
        return None
    payload = json.loads(reports[0].read_text(encoding="utf-8"))
    payload["report_json"] = str(reports[0])
    payload["report_md"] = str(reports[0].with_name("report.md"))
    return payload


def format_report(payload: dict[str, Any]) -> str:
    run = payload["run"]
    stats = payload["stats"]
    extra = payload.get("extra") or {}
    events = run.get("events") or []
    new_posts = _new_post_rows(events)
    lines = [
        f"# Twit Run {run['id']}",
        "",
        "## Summary",
        "",
        f"- Status: `{run.get('status')}`",
        f"- Stage: `{run.get('stage')}`",
        f"- Percent: `{run.get('percent')}`",
        f"- Started: `{run.get('started_at')}`",
        f"- Finished: `{run.get('finished_at')}`",
        f"- Elapsed seconds: `{run.get('elapsed_seconds')}`",
        f"- Completed items: `{run.get('completed_items')}` / `{run.get('total_items')}`",
        f"- Duplicates: `{run.get('duplicate_items')}`",
        f"- Failures: `{run.get('failed_items')}`",
        f"- Comments saved: `{run.get('comments_saved')}`",
        "",
        "## Database",
        "",
        f"- Posts: `{stats.get('posts')}`",
        f"- Comments: `{stats.get('comments')}`",
        f"- Thread chunks: `{stats.get('thread_chunks')}`",
        f"- Latest post timestamp: `{stats.get('latest_post_timestamp')}`",
    ]
    if new_posts:
        lines.extend(["", "## New Posts", ""])
        for row in new_posts:
            lines.append(
                f"- `{row['timestamp']}` comments=`{row['comments_saved']}` {row['url']}"
            )
    if extra:
        lines.extend(["", "## Extra", ""])
        for key, value in extra.items():
            if key == "export" and isinstance(value, dict):
                lines.append(f"- export threads: `{value.get('threads_path')}`")
                lines.append(f"- export rows: `{value.get('threads_written')}`")
            else:
                lines.append(f"- {key}: `{value}`")
    if events:
        lines.extend(["", "## Events", ""])
        for event in events[-20:]:
            lines.append(
                f"- `{event.get('created_at')}` `{event.get('level')}` `{event.get('event')}` {event.get('message') or ''}"
            )
    return "\n".join(lines) + "\n"


def _new_post_rows(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    by_url: dict[str, dict[str, Any]] = {}
    for event in events:
        url = event.get("message") or ""
        if event.get("event") == "post_saved":
            try:
                metadata = json.loads(event.get("metadata_json") or "{}")
            except json.JSONDecodeError:
                metadata = {}
            row = {
                "url": url,
                "timestamp": metadata.get("post_timestamp"),
                "comments_saved": 0,
            }
            rows.append(row)
            by_url[url] = row
        elif event.get("event") == "comments_saved" and url in by_url:
            try:
                metadata = json.loads(event.get("metadata_json") or "{}")
            except json.JSONDecodeError:
                metadata = {}
            by_url[url]["comments_saved"] = metadata.get("comments_saved", 0)
    return rows
