"""X/Twit SQLite-backed timeline backfill with metadata-only rows."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
from typing import Any, Mapping

from suite.walls.timeline_records import build_x_comment_timeline_row, build_x_tweet_timeline_row
from backend.path_policy import TWIT_PROJECT_ROOT


DEFAULT_MANIFEST_PATH = TWIT_PROJECT_ROOT / "runtime" / "exports" / "palimpsest" / "manifest.json"


@dataclass(frozen=True)
class XTimelineBackfillResult:
    tweet_rows: list[dict[str, Any]]
    comment_rows: list[dict[str, Any]]
    blocked_comment_count: int
    comment_blocker: str | None
    evidence: dict[str, Any]

    @property
    def gate_status(self) -> str:
        return "GO" if self.comment_blocker is None and self.blocked_comment_count == 0 else "BLOCKED"


def load_x_timeline_backfill(
    *, manifest_path: Path | str = DEFAULT_MANIFEST_PATH, db_path: Path | str | None = None
) -> XTimelineBackfillResult:
    """Load the fresh Twit SQLite DB named by the Palimpsest manifest."""
    manifest = json.loads(Path(manifest_path).read_text())
    stats = _stats(manifest)
    resolved_db = Path(db_path or _required_text(stats.get("db_path"), "stats.db_path"))
    if not resolved_db.exists():
        return _blocked(f"Local X SQLite DB path missing: {resolved_db}", manifest)
    with sqlite3.connect(resolved_db) as db:
        db.row_factory = sqlite3.Row
        return build_x_timeline_backfill(db, manifest=manifest, db_ref=f"x-sqlite-db:{resolved_db.name}")


def build_x_timeline_backfill(
    db: sqlite3.Connection, *, manifest: Mapping[str, Any], db_ref: str = "x-sqlite-db:twit.db"
) -> XTimelineBackfillResult:
    """Convert DB posts/comments into safe timeline rows and reconcile manifest counts."""
    db.row_factory = sqlite3.Row
    stats = _stats(manifest)
    ingested_at = _required_text(manifest.get("generated_at"), "generated_at")
    expected_posts = _int_or_none(stats.get("posts"))
    expected_comments = _int_or_none(stats.get("comments"))
    tweet_rows = [_tweet_row(row, ingested_at, db_ref) for row in _post_rows(db)]
    comment_rows: list[dict[str, Any]] = []
    missing_comment_times = 0
    for row in _comment_rows(db):
        comment, missing = _comment_row(row, ingested_at, db_ref)
        comment_rows.append(comment)
        missing_comment_times += missing
    blocker = _count_blocker(expected_posts, len(tweet_rows), expected_comments, len(comment_rows))
    evidence = {
        "expected_tweet_rows": expected_posts,
        "tweet_rows_converted": len(tweet_rows),
        "expected_comment_rows": expected_comments,
        "comment_rows_converted": len(comment_rows),
        "blocked_comment_rows": max((expected_comments or 0) - len(comment_rows), 0),
        "missing_comment_event_timestamps": missing_comment_times,
        "partial_comment_rows": sum(row["data_health"] == "partial" for row in comment_rows),
        "source_tables": ["posts", "comments", "comment_versions"],
        "reconcile_summary": {
            "manifest_posts": expected_posts,
            "manifest_comments": expected_comments,
            "converted_tweets": len(tweet_rows),
            "converted_comments": len(comment_rows),
            "gate_status": "GO" if blocker is None else "BLOCKED",
        },
    }
    return XTimelineBackfillResult(tweet_rows, comment_rows, evidence["blocked_comment_rows"], blocker, evidence)


def _post_rows(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        db.execute(
            """
            SELECT p.id, p.status_id, p.first_seen_at, p.latest_post_timestamp,
                   p.latest_version_hash, COUNT(c.id) AS comment_count
            FROM posts p LEFT JOIN comments c ON c.parent_post_id = p.id
            GROUP BY p.id
            ORDER BY p.id
            """
        )
    )


def _comment_rows(db: sqlite3.Connection) -> list[sqlite3.Row]:
    return list(
        db.execute(
            """
            SELECT c.id, c.parent_post_id, c.reply_hash, c.first_seen_at, c.latest_timestamp,
                   c.latest_version_hash, cv.version_hash, cv.observed_at, cv.comment_timestamp,
                   p.status_id AS parent_status_id, p.latest_post_timestamp, p.first_seen_at AS parent_first_seen_at
            FROM comments c
            LEFT JOIN comment_versions cv ON cv.id = (
                SELECT MAX(id) FROM comment_versions WHERE comment_id = c.id
            )
            LEFT JOIN posts p ON p.id = c.parent_post_id
            ORDER BY c.id
            """
        )
    )


def _tweet_row(row: sqlite3.Row, ingested_at: str, db_ref: str) -> dict[str, Any]:
    event_at, event_source = _event(row["latest_post_timestamp"], row["first_seen_at"], ingested_at)
    tweet_id = _required_text(row["status_id"] or row["id"], "tweet_id")
    return build_x_tweet_timeline_row(
        tweet_id=tweet_id,
        tweet_url=f"x-db-post:{tweet_id}",
        event_at=event_at,
        captured_at=_text(row["first_seen_at"]) or ingested_at,
        ingested_at=ingested_at,
        comment_count=int(row["comment_count"] or 0),
        lineage_refs=(db_ref, "table:posts", "table:comments"),
        privacy="private_default",
        data_health="metadata_only" if event_source == "latest_post_timestamp" else "partial",
        metadata={
            "prompt_use_policy": "metadata_only",
            "source_payload_embedded": False,
            "post_db_id": row["id"],
            "status_id": _text(row["status_id"]),
            "latest_version_hash": _text(row["latest_version_hash"]),
            "first_seen_at": _text(row["first_seen_at"]),
            "event_at_source": event_source,
            "source_tables": ["posts", "comments"],
        },
    )


def _comment_row(row: sqlite3.Row, ingested_at: str, db_ref: str) -> tuple[dict[str, Any], int]:
    direct_event = _text(row["latest_timestamp"]) or _text(row["comment_timestamp"])
    event_at = direct_event or _text(row["first_seen_at"]) or _text(row["latest_post_timestamp"]) or _text(row["parent_first_seen_at"]) or ingested_at
    event_source = (
        "latest_timestamp" if _text(row["latest_timestamp"]) else
        "comment_timestamp" if _text(row["comment_timestamp"]) else
        "first_seen_at" if _text(row["first_seen_at"]) else
        "parent_post_timestamp" if _text(row["latest_post_timestamp"]) else
        "parent_first_seen_at" if _text(row["parent_first_seen_at"]) else
        "manifest_generated_at"
    )
    comment_id = _required_text(row["reply_hash"] or row["id"], "comment_id")
    tweet_id = _required_text(row["parent_status_id"] or row["parent_post_id"], "tweet_id")
    row_out = build_x_comment_timeline_row(
        comment_id=comment_id,
        tweet_id=tweet_id,
        tweet_event_at=event_at,
        comment_event_at=direct_event or None,
        captured_at=_text(row["first_seen_at"]) or _text(row["observed_at"]) or ingested_at,
        ingested_at=ingested_at,
        lineage_refs=(db_ref, "table:comments", "table:comment_versions", "table:posts"),
        privacy="private_default",
        data_health="metadata_only" if direct_event else "partial",
        metadata={
            "prompt_use_policy": "metadata_only",
            "source_payload_embedded": False,
            "comment_db_id": row["id"],
            "parent_post_id": row["parent_post_id"],
            "reply_hash": _text(row["reply_hash"]),
            "latest_version_hash": _text(row["latest_version_hash"]),
            "version_hash": _text(row["version_hash"]),
            "first_seen_at": _text(row["first_seen_at"]),
            "latest_timestamp": _text(row["latest_timestamp"]),
            "event_at_source": event_source,
            "source_tables": ["comments", "comment_versions", "posts"],
        },
    )
    return row_out, 0 if direct_event else 1


def _blocked(reason: str, manifest: Mapping[str, Any]) -> XTimelineBackfillResult:
    stats = _stats(manifest)
    expected = _int_or_none(stats.get("comments")) or 0
    return XTimelineBackfillResult([], [], expected, reason, {"blocked_comment_rows": expected, "blocker": reason})


def _count_blocker(posts: int | None, got_posts: int, comments: int | None, got_comments: int) -> str | None:
    problems = []
    if posts is not None and posts != got_posts:
        problems.append(f"manifest posts={posts}, converted tweets={got_posts}")
    if comments is not None and comments != got_comments:
        problems.append(f"manifest comments={comments}, converted comments={got_comments}")
    return "; ".join(problems) or None


def _stats(manifest: Mapping[str, Any]) -> Mapping[str, Any]:
    stats = manifest.get("stats", manifest)
    return stats if isinstance(stats, Mapping) else {}


def _event(primary: Any, fallback: Any, ingested_at: str) -> tuple[str, str]:
    if _text(primary):
        return _text(primary), "latest_post_timestamp"
    if _text(fallback):
        return _text(fallback), "first_seen_at"
    return ingested_at, "manifest_generated_at"


def _required_text(value: Any, name: str) -> str:
    text = _text(value)
    if not text:
        raise ValueError(f"{name} is required")
    return text


def _text(value: Any) -> str:
    return "" if value is None or isinstance(value, bool) else str(value).strip()


def _int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    return int(value)
