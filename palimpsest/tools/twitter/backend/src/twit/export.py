from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .db import TwitDB
from .utils import utc_now


def export_palimpsest(db: TwitDB, export_dir: Path, latest_limit: int = 50) -> dict[str, Any]:
    db.init()
    export_dir.mkdir(parents=True, exist_ok=True)
    threads_path = export_dir / "threads.jsonl"
    manifest_path = export_dir / "manifest.json"
    latest_path = export_dir / "latest_new_posts.md"
    quality_path = export_dir / "quality_report.md"
    status_path = export_dir / "source_status.json"

    rows = _thread_rows(db)
    with threads_path.open("w", encoding="utf-8") as file:
        for row in rows:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")

    stats = db.stats()
    latest_rows = sorted(
        rows,
        key=lambda row: str(row.get("post_timestamp") or ""),
        reverse=True,
    )[:latest_limit]
    latest_path.write_text(_latest_markdown(latest_rows, db.path), encoding="utf-8")

    manifest = {
        "generated_at": utc_now(),
        "source": "twit",
        "db_path": str(db.path),
        "threads_path": str(threads_path),
        "threads_written": len(rows),
        "stats": stats,
        "raw_text_allowed": True,
        "visibility": "local_private",
    }
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    status = {
        "status": "ok",
        "generated_at": manifest["generated_at"],
        "files": {
            "threads": str(threads_path),
            "manifest": str(manifest_path),
            "latest_new_posts": str(latest_path),
            "quality_report": str(quality_path),
        },
        "stats": stats,
    }
    status_path.write_text(json.dumps(status, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    quality_path.write_text(_quality_report(manifest), encoding="utf-8")
    return manifest


def _thread_rows(db: TwitDB) -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT tc.id AS chunk_id, tc.post_id, p.post_url, p.author_handle, p.author_name,
                   p.tags_json, p.nsfw_candidate, p.nsfw_reasons_json,
                   COALESCE(comment_flags.nsfw_count, 0) AS comment_nsfw_count,
                   p.latest_post_timestamp AS post_timestamp, tc.comment_count, tc.chunk_hash,
                   tc.chunk_text, tc.search_text, tc.generated_at
            FROM thread_chunks tc
            JOIN posts p ON p.id = tc.post_id
            LEFT JOIN (
              SELECT parent_post_id, SUM(nsfw_candidate) AS nsfw_count
              FROM comments
              GROUP BY parent_post_id
            ) comment_flags ON comment_flags.parent_post_id = p.id
            WHERE tc.id IN (
              SELECT MAX(id) FROM thread_chunks GROUP BY post_id
            )
            ORDER BY COALESCE(p.latest_post_timestamp, p.first_seen_at) DESC, p.id DESC
            """
        ).fetchall()
    return [
        {
            "schema_version": "twit-thread-v1",
            "chunk_id": f"twit-thread-{row['chunk_id']}",
            "post_id": row["post_id"],
            "post_url": row["post_url"],
            "author_handle": row["author_handle"],
            "author_name": row["author_name"],
            "tags": sorted(set(json.loads(row["tags_json"] or "[]") + (["nsfw"] if row["comment_nsfw_count"] else []))),
            "post_nsfw_candidate": bool(row["nsfw_candidate"]),
            "comment_nsfw_count": int(row["comment_nsfw_count"] or 0),
            "nsfw_candidate": bool(row["nsfw_candidate"] or row["comment_nsfw_count"]),
            "nsfw_reasons": json.loads(row["nsfw_reasons_json"] or "[]"),
            "post_timestamp": row["post_timestamp"],
            "comment_count": row["comment_count"],
            "chunk_hash": row["chunk_hash"],
            "chunk_text": row["chunk_text"],
            "search_text": row["search_text"],
            "generated_at": row["generated_at"],
            "source_system": "twit",
            "visibility": "local_private",
        }
        for row in rows
    ]


def _latest_markdown(rows: list[dict[str, Any]], db_path: Path) -> str:
    lines = [
        "# Twit Latest Posts",
        "",
        f"- DB: `{db_path}`",
        f"- Rows shown: `{len(rows)}`",
        "",
    ]
    for index, row in enumerate(rows, start=1):
        preview = " ".join(str(row["chunk_text"]).split())[:220]
        lines.extend(
            [
                f"{index}. `{row.get('post_timestamp')}` — {row.get('post_url')}",
                f"   - Comments: `{row.get('comment_count')}`",
                f"   - Preview: {preview}",
            ]
        )
    return "\n".join(lines) + "\n"


def _quality_report(manifest: dict[str, Any]) -> str:
    stats = manifest["stats"]
    lines = [
        "# Twit Quality Report",
        "",
        f"- Generated: `{manifest['generated_at']}`",
        f"- Posts: `{stats['posts']}`",
        f"- Post versions: `{stats['post_versions']}`",
        f"- Comments: `{stats['comments']}`",
        f"- Comment versions: `{stats['comment_versions']}`",
        f"- Thread chunks: `{stats['thread_chunks']}`",
        f"- Latest post timestamp: `{stats.get('latest_post_timestamp')}`",
        "",
        "Raw text is local-private and excluded from Git by default.",
    ]
    return "\n".join(lines) + "\n"
