from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .utils import canonical_status_url, classify_content_tags, clean_text, content_hash, json_dumps, parse_iso, progress_percent, sha256_text, status_id, utc_now


SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY,
  post_url TEXT NOT NULL UNIQUE,
  status_id TEXT,
  author_handle TEXT,
  author_name TEXT,
  first_seen_at TEXT NOT NULL,
  latest_post_timestamp TEXT,
  latest_version_hash TEXT,
  tags_json TEXT NOT NULL DEFAULT '[]',
  nsfw_candidate INTEGER NOT NULL DEFAULT 0,
  nsfw_reasons_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS post_versions (
  id INTEGER PRIMARY KEY,
  post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  version_hash TEXT NOT NULL,
  observed_at TEXT NOT NULL,
  post_timestamp TEXT,
  text TEXT,
  stats_json TEXT,
  raw_json TEXT NOT NULL,
  source TEXT,
  UNIQUE(post_id, version_hash)
);

CREATE TABLE IF NOT EXISTS comments (
  id INTEGER PRIMARY KEY,
  parent_post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  comment_url TEXT,
  reply_hash TEXT NOT NULL UNIQUE,
  author_handle TEXT,
  author_name TEXT,
  first_seen_at TEXT NOT NULL,
  latest_timestamp TEXT,
  latest_version_hash TEXT,
  tags_json TEXT NOT NULL DEFAULT '[]',
  nsfw_candidate INTEGER NOT NULL DEFAULT 0,
  nsfw_reasons_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS comment_versions (
  id INTEGER PRIMARY KEY,
  comment_id INTEGER NOT NULL REFERENCES comments(id) ON DELETE CASCADE,
  version_hash TEXT NOT NULL,
  observed_at TEXT NOT NULL,
  comment_timestamp TEXT,
  text TEXT,
  raw_json TEXT NOT NULL,
  source TEXT,
  UNIQUE(comment_id, version_hash)
);

CREATE TABLE IF NOT EXISTS thread_chunks (
  id INTEGER PRIMARY KEY,
  post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  chunk_hash TEXT NOT NULL,
  chunk_text TEXT NOT NULL,
  search_text TEXT NOT NULL,
  comment_count INTEGER NOT NULL DEFAULT 0,
  generated_at TEXT NOT NULL,
  UNIQUE(post_id, chunk_hash)
);

CREATE TABLE IF NOT EXISTS post_screenshots (
  id INTEGER PRIMARY KEY,
  post_id INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
  post_url TEXT NOT NULL,
  image_path TEXT NOT NULL,
  image_width INTEGER NOT NULL DEFAULT 0,
  image_height INTEGER NOT NULL DEFAULT 0,
  image_bytes INTEGER NOT NULL DEFAULT 0,
  image_sha256 TEXT NOT NULL,
  captured_at TEXT NOT NULL,
  UNIQUE(post_id)
);

CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  status TEXT NOT NULL,
  stage TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  total_items INTEGER,
  completed_items INTEGER NOT NULL DEFAULT 0,
  duplicate_items INTEGER NOT NULL DEFAULT 0,
  failed_items INTEGER NOT NULL DEFAULT 0,
  comments_saved INTEGER NOT NULL DEFAULT 0,
  current_item TEXT,
  message TEXT,
  metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS run_events (
  id INTEGER PRIMARY KEY,
  run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL,
  level TEXT NOT NULL,
  event TEXT NOT NULL,
  message TEXT,
  metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_posts_timestamp ON posts(latest_post_timestamp);
CREATE INDEX IF NOT EXISTS idx_posts_status_id ON posts(status_id);
CREATE INDEX IF NOT EXISTS idx_post_versions_post ON post_versions(post_id);
CREATE INDEX IF NOT EXISTS idx_comments_parent ON comments(parent_post_id);
CREATE INDEX IF NOT EXISTS idx_comment_versions_comment ON comment_versions(comment_id);
CREATE INDEX IF NOT EXISTS idx_thread_chunks_post ON thread_chunks(post_id);
CREATE INDEX IF NOT EXISTS idx_post_screenshots_post ON post_screenshots(post_id);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status, started_at);
CREATE INDEX IF NOT EXISTS idx_run_events_run ON run_events(run_id, created_at);
"""


class TwitDB:
    def __init__(self, path: Path) -> None:
        self.path = path

    def connect(self) -> sqlite3.Connection:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        # WAL + busy_timeout so parallel recapture workers can interleave writes
        # instead of failing fast with 'database is locked'.
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA busy_timeout = 15000")
        return conn

    def init(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            self._migrate(conn)

    def _migrate(self, conn: sqlite3.Connection) -> None:
        run_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(runs)").fetchall()
        }
        if "comments_saved" not in run_columns:
            conn.execute(
                "ALTER TABLE runs ADD COLUMN comments_saved INTEGER NOT NULL DEFAULT 0"
            )
        for table in ("posts", "comments"):
            columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if "tags_json" not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN tags_json TEXT NOT NULL DEFAULT '[]'")
            if "nsfw_candidate" not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN nsfw_candidate INTEGER NOT NULL DEFAULT 0")
            if "nsfw_reasons_json" not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN nsfw_reasons_json TEXT NOT NULL DEFAULT '[]'")
        post_columns = {row["name"] for row in conn.execute("PRAGMA table_info(posts)").fetchall()}
        if "last_recaptured_at" not in post_columns:
            conn.execute("ALTER TABLE posts ADD COLUMN last_recaptured_at TEXT")

    def upsert_post(self, record: dict[str, Any]) -> tuple[int, bool]:
        post_url = canonical_status_url(str(record["post_url"]))
        observed_at = record.get("captured_at") or record.get("scraped_at") or utc_now()
        post_timestamp = record.get("timestamp")
        version_payload = {
            "post_url": post_url,
            "text": clean_text(record.get("text")),
            "author_handle": record.get("author_handle"),
            "author_name": record.get("author_name"),
            "timestamp": post_timestamp,
            "stats": record.get("stats") or {},
            "links": record.get("links") or [],
            "images": record.get("images") or [],
            "videos": record.get("videos") or [],
        }
        # richer capture (quote/repost structure) must produce a NEW version, not be
        # swallowed as "same text"; only hash these when present so old records'
        # hashes stay identical and re-runs stay idempotent.
        if record.get("quoted_post"):
            version_payload["quoted_post"] = record["quoted_post"]
        if record.get("social_context"):
            version_payload["social_context"] = record["social_context"]
        tags = classify_content_tags(record.get("text"))
        version_hash = content_hash(version_payload)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO posts (post_url, status_id, author_handle, author_name, first_seen_at, latest_post_timestamp, latest_version_hash, tags_json, nsfw_candidate, nsfw_reasons_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(post_url) DO UPDATE SET
                  author_handle=COALESCE(excluded.author_handle, posts.author_handle),
                  author_name=COALESCE(excluded.author_name, posts.author_name),
                  latest_post_timestamp=COALESCE(excluded.latest_post_timestamp, posts.latest_post_timestamp),
                  latest_version_hash=excluded.latest_version_hash,
                  tags_json=excluded.tags_json,
                  nsfw_candidate=excluded.nsfw_candidate,
                  nsfw_reasons_json=excluded.nsfw_reasons_json
                """,
                (
                    post_url,
                    status_id(post_url),
                    record.get("author_handle"),
                    record.get("author_name"),
                    observed_at,
                    post_timestamp,
                    version_hash,
                    json_dumps(tags["tags"]),
                    1 if tags["nsfw_candidate"] else 0,
                    json_dumps(tags["nsfw_reasons"]),
                ),
            )
            post_id = int(conn.execute("SELECT id FROM posts WHERE post_url = ?", (post_url,)).fetchone()["id"])
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO post_versions (post_id, version_hash, observed_at, post_timestamp, text, stats_json, raw_json, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    post_id,
                    version_hash,
                    observed_at,
                    post_timestamp,
                    clean_text(record.get("text")),
                    json_dumps(record.get("stats") or {}),
                    json_dumps(record),
                    record.get("source"),
                ),
            )
            inserted = cur.rowcount > 0
        return post_id, inserted

    def increment_run_counters(self, run_id: str, completed: int = 0, failed: int = 0, comments: int = 0) -> None:
        """Atomic additive update so parallel recapture workers never clobber each other."""
        with self.connect() as conn:
            conn.execute(
                "UPDATE runs SET completed_items = COALESCE(completed_items,0) + ?, "
                "failed_items = COALESCE(failed_items,0) + ?, "
                "comments_saved = COALESCE(comments_saved,0) + ? "
                "WHERE id = ?",
                (int(completed), int(failed), int(comments), run_id),
            )

    def all_posts(self, newest_first: bool = True, *, recaptured_before: str | None = None) -> list[dict[str, Any]]:
        """recaptured_before: only rows never recaptured, or last recaptured
        before this ISO cutoff -- this is the resume filter. Without it, a
        stopped-and-restarted recapture run re-queues the full corpus every
        time (found live 2026-07-04: two consecutive runs covered only 31.7%
        combined distinct posts because 86% of the second run's work was redo
        of the first run's already-done posts)."""
        order = "DESC" if newest_first else "ASC"
        query = f"""
            SELECT id, post_url, status_id, latest_version_hash, last_recaptured_at
            FROM posts
            WHERE 1=1
        """
        params: list[Any] = []
        if recaptured_before:
            query += " AND (last_recaptured_at IS NULL OR last_recaptured_at < ?)"
            params.append(recaptured_before)
        query += f" ORDER BY COALESCE(latest_post_timestamp, first_seen_at) {order}, id {order}"
        with self.connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]

    def mark_recaptured(self, post_url: str, *, at: str | None = None) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE posts SET last_recaptured_at = ? WHERE post_url = ?",
                (at or utc_now(), canonical_status_url(post_url)),
            )

    def get_post_by_url(self, post_url: str) -> dict[str, Any] | None:
        canonical_url = canonical_status_url(post_url)
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM posts WHERE post_url = ?",
                (canonical_url,),
            ).fetchone()
        return dict(row) if row else None

    def upsert_comment(self, record: dict[str, Any], rebuild_chunk: bool = True) -> tuple[int, bool]:
        parent_url = canonical_status_url(str(record["parent_post_url"]))
        parent_id = self._get_or_create_post_placeholder(parent_url)
        reply_hash = str(record.get("reply_hash") or self._reply_hash(parent_url, record))
        comment_url = canonical_status_url(str(record.get("post_url") or record.get("reply_url") or ""))
        observed_at = record.get("captured_at") or record.get("scraped_at") or utc_now()
        comment_timestamp = record.get("timestamp")
        version_payload = {
            "parent_post_url": parent_url,
            "comment_url": comment_url,
            "text": clean_text(record.get("text")),
            "author_handle": record.get("author_handle"),
            "timestamp": comment_timestamp,
            "images": record.get("images") or [],
            "videos": record.get("videos") or [],
            "links": record.get("links") or [],
        }
        tags = classify_content_tags(record.get("text"))
        version_hash = content_hash(version_payload)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO comments (parent_post_id, comment_url, reply_hash, author_handle, author_name, first_seen_at, latest_timestamp, latest_version_hash, tags_json, nsfw_candidate, nsfw_reasons_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(reply_hash) DO UPDATE SET
                  author_handle=COALESCE(excluded.author_handle, comments.author_handle),
                  author_name=COALESCE(excluded.author_name, comments.author_name),
                  latest_timestamp=COALESCE(excluded.latest_timestamp, comments.latest_timestamp),
                  latest_version_hash=excluded.latest_version_hash,
                  tags_json=excluded.tags_json,
                  nsfw_candidate=excluded.nsfw_candidate,
                  nsfw_reasons_json=excluded.nsfw_reasons_json
                """,
                (
                    parent_id,
                    comment_url,
                    reply_hash,
                    record.get("author_handle"),
                    record.get("author_name"),
                    observed_at,
                    comment_timestamp,
                    version_hash,
                    json_dumps(tags["tags"]),
                    1 if tags["nsfw_candidate"] else 0,
                    json_dumps(tags["nsfw_reasons"]),
                ),
            )
            comment_id = int(conn.execute("SELECT id FROM comments WHERE reply_hash = ?", (reply_hash,)).fetchone()["id"])
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO comment_versions (comment_id, version_hash, observed_at, comment_timestamp, text, raw_json, source)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    comment_id,
                    version_hash,
                    observed_at,
                    comment_timestamp,
                    clean_text(record.get("text")),
                    json_dumps(record),
                    record.get("source"),
                ),
            )
            inserted = cur.rowcount > 0
        if rebuild_chunk:
            self.rebuild_thread_chunk(parent_id)
        return comment_id, inserted

    def _get_or_create_post_placeholder(self, post_url: str) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT id FROM posts WHERE post_url = ?", (post_url,)).fetchone()
            if row is not None:
                return int(row["id"])
            conn.execute(
                """
                INSERT INTO posts (post_url, status_id, first_seen_at)
                VALUES (?, ?, ?)
                """,
                (post_url, status_id(post_url), utc_now()),
            )
            return int(conn.execute("SELECT id FROM posts WHERE post_url = ?", (post_url,)).fetchone()["id"])

    def rebuild_thread_chunk(self, post_id: int) -> int | None:
        thread = self.get_thread(post_id)
        if not thread:
            return None
        chunk_text = format_thread_chunk(thread)
        chunk_hash = sha256_text(chunk_text)
        generated_at = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO thread_chunks (post_id, chunk_hash, chunk_text, search_text, comment_count, generated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    post_id,
                    chunk_hash,
                    chunk_text,
                    chunk_text.lower(),
                    len(thread["comments"]),
                    generated_at,
                ),
            )
            row = conn.execute(
                "SELECT id FROM thread_chunks WHERE post_id = ? AND chunk_hash = ?",
                (post_id, chunk_hash),
            ).fetchone()
            if row is None:
                return None
            chunk_id = int(row["id"])
        return chunk_id

    def rebuild_all_thread_chunks(self) -> int:
        count = 0
        with self.connect() as conn:
            ids = [int(row["id"]) for row in conn.execute("SELECT id FROM posts")]
        for post_id in ids:
            if self.rebuild_thread_chunk(post_id) is not None:
                count += 1
        return count

    def create_run(self, kind: str, total_items: int | None = None, metadata: dict[str, Any] | None = None) -> str:
        run_id = f"{kind}-{utc_now().replace(':', '').replace('+', 'Z')}"
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (id, kind, status, stage, started_at, total_items, metadata_json)
                VALUES (?, ?, 'running', 'starting', ?, ?, ?)
                """,
                (run_id, kind, utc_now(), total_items, json_dumps(metadata or {})),
            )
        return run_id

    def update_run(
        self,
        run_id: str,
        *,
        status: str | None = None,
        stage: str | None = None,
        completed_items: int | None = None,
        duplicate_items: int | None = None,
        failed_items: int | None = None,
        comments_saved: int | None = None,
        current_item: str | None = None,
        message: str | None = None,
        total_items: int | None = None,
    ) -> None:
        fields: list[str] = []
        values: list[Any] = []
        for key, value in (
            ("status", status),
            ("stage", stage),
            ("completed_items", completed_items),
            ("duplicate_items", duplicate_items),
            ("failed_items", failed_items),
            ("comments_saved", comments_saved),
            ("current_item", current_item),
            ("message", message),
            ("total_items", total_items),
        ):
            if value is not None:
                fields.append(f"{key} = ?")
                values.append(value)
        if status in {"completed", "failed", "stopped"}:
            fields.append("finished_at = ?")
            values.append(utc_now())
        if not fields:
            return
        values.append(run_id)
        with self.connect() as conn:
            conn.execute(f"UPDATE runs SET {', '.join(fields)} WHERE id = ?", values)

    def add_event(self, run_id: str, event: str, message: str = "", level: str = "info", metadata: dict[str, Any] | None = None) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO run_events (run_id, created_at, level, event, message, metadata_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (run_id, utc_now(), level, event, message, json_dumps(metadata or {})),
            )

    def current_run(self) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            return self._enrich_run(conn, row) if row else None

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM runs ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._enrich_run(conn, row) for row in rows]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            events = conn.execute(
                "SELECT * FROM run_events WHERE run_id = ? ORDER BY created_at, id",
                (run_id,),
            ).fetchall()
            if row is None:
                return None
            run = self._enrich_run(conn, row)
            run["events"] = [dict(event) for event in events]
            return run

    def _enrich_run(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        run = row_to_run(row)
        last_event = conn.execute(
            "SELECT * FROM run_events WHERE run_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
            (run["id"],),
        ).fetchone()
        run["last_event"] = dict(last_event) if last_event else None
        return run

    def stats(self) -> dict[str, Any]:
        with self.connect() as conn:
            counts = {
                "posts": conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0],
                "post_versions": conn.execute("SELECT COUNT(*) FROM post_versions").fetchone()[0],
                "comments": conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0],
                "comment_versions": conn.execute("SELECT COUNT(*) FROM comment_versions").fetchone()[0],
                "thread_chunks": conn.execute("SELECT COUNT(*) FROM thread_chunks").fetchone()[0],
                "post_screenshots": conn.execute("SELECT COUNT(*) FROM post_screenshots").fetchone()[0],
            }
            latest = conn.execute(
                "SELECT latest_post_timestamp FROM posts WHERE latest_post_timestamp IS NOT NULL ORDER BY latest_post_timestamp DESC LIMIT 1"
            ).fetchone()
        counts["latest_post_timestamp"] = latest[0] if latest else None
        counts["db_path"] = str(self.path)
        return counts

    def get_thread(self, post_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            post = conn.execute(
                """
                SELECT p.*, pv.text, pv.raw_json
                FROM posts p
                LEFT JOIN post_versions pv ON pv.post_id = p.id AND pv.version_hash = p.latest_version_hash
                WHERE p.id = ?
                """,
                (post_id,),
            ).fetchone()
            if post is None:
                return None
            comments = conn.execute(
                """
                SELECT c.*, cv.text, cv.raw_json
                FROM comments c
                LEFT JOIN comment_versions cv ON cv.comment_id = c.id AND cv.version_hash = c.latest_version_hash
                WHERE c.parent_post_id = ?
                ORDER BY COALESCE(c.latest_timestamp, c.first_seen_at), c.id
                """,
                (post_id,),
            ).fetchall()
        return {
            "post": dict(post),
            "comments": [dict(comment) for comment in comments],
        }

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT tc.id, tc.post_id, p.post_url, substr(tc.chunk_text, 1, 240) AS snippet
                FROM thread_chunks tc
                JOIN posts p ON p.id = tc.post_id
                WHERE tc.search_text LIKE ?
                ORDER BY COALESCE(p.latest_post_timestamp, p.first_seen_at) DESC
                LIMIT ?
                """,
                (f"%{query.lower()}%", limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def posts_missing_screenshots(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT p.id, p.post_url, p.status_id
                FROM posts p
                LEFT JOIN post_screenshots s ON s.post_id = p.id
                WHERE s.id IS NULL
                ORDER BY COALESCE(p.latest_post_timestamp, p.first_seen_at) DESC, p.id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def posts_missing_media_metadata(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT p.id, p.post_url, p.status_id, pv.raw_json
                FROM posts p
                LEFT JOIN post_versions pv ON pv.post_id = p.id AND pv.version_hash = p.latest_version_hash
                ORDER BY COALESCE(p.latest_post_timestamp, p.first_seen_at) DESC, p.id DESC
                """
            ).fetchall()
        out = []
        for row in rows:
            try:
                raw = json.loads(row["raw_json"] or "{}")
            except Exception:
                raw = {}
            videos = raw.get("videos")
            incomplete_video = False
            if isinstance(videos, list):
                incomplete_video = any(
                    isinstance(video, dict)
                    and (video.get("poster") or video.get("thumbnail_url"))
                    and not (video.get("src") or video.get("url"))
                    and video.get("video_source_status") != "poster_only_unavailable"
                    for video in videos
                )
            if not isinstance(raw.get("links"), list) or not isinstance(raw.get("images"), list) or not isinstance(videos, list) or incomplete_video:
                out.append(dict(row))
            if len(out) >= limit:
                break
        return out

    def add_post_screenshot(self, post_id: int, post_url: str, image: dict[str, Any]) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO post_screenshots (post_id, post_url, image_path, image_width, image_height, image_bytes, image_sha256, captured_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(post_id) DO UPDATE SET
                  image_path=excluded.image_path,
                  image_width=excluded.image_width,
                  image_height=excluded.image_height,
                  image_bytes=excluded.image_bytes,
                  image_sha256=excluded.image_sha256,
                  captured_at=excluded.captured_at
                """,
                (
                    post_id,
                    post_url,
                    image["image_path"],
                    int(image.get("image_width") or 0),
                    int(image.get("image_height") or 0),
                    int(image.get("image_bytes") or 0),
                    image["image_sha256"],
                    image["captured_at"],
                ),
            )

    def _reply_hash(self, parent_url: str, record: dict[str, Any]) -> str:
        return sha256_text("|".join(str(record.get(key, "")) for key in ("post_url", "author_handle", "timestamp", "text")) + "|" + parent_url)


def row_to_run(row: sqlite3.Row) -> dict[str, Any]:
    run = dict(row)
    run["percent"] = progress_percent(
        int(run.get("completed_items") or 0),
        run.get("total_items"),
        str(run.get("status") or "running"),
    )
    started = parse_iso(run.get("started_at"))
    finished = parse_iso(run.get("finished_at")) or parse_iso(utc_now())
    run["elapsed_seconds"] = (
        round((finished - started).total_seconds(), 3) if started and finished else None
    )
    return run


def format_thread_chunk(thread: dict[str, Any]) -> str:
    post = thread["post"]
    comments = thread["comments"]
    lines = [
        "X THREAD ARCHIVE",
        f"Post ID: {post['id']}",
        f"Post URL: {post['post_url']}",
        f"Author: {post.get('author_name') or 'unknown'} {post.get('author_handle') or ''}".strip(),
        f"Timestamp: {post.get('latest_post_timestamp') or 'unknown'}",
        "",
        "POST TEXT:",
        clean_text(post.get("text")) or "[no visible post text captured]",
        "",
        f"VISIBLE COMMENTS / REPLIES ({len(comments)}):",
    ]
    if not comments:
        lines.append("[no visible comments captured]")
    for index, comment in enumerate(comments, start=1):
        lines.extend(
            [
                "",
                f"[{index}] {comment.get('author_name') or 'unknown'} {comment.get('author_handle') or ''} | {comment.get('latest_timestamp') or 'unknown'} | {comment.get('comment_url') or ''}".strip(),
                clean_text(comment.get("text")),
            ]
        )
    return "\n".join(lines).strip() + "\n"
