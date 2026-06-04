from __future__ import annotations

import json
from contextlib import closing
from pathlib import Path
import sqlite3
import unittest

from suite.walls.timeline_import_x import DEFAULT_MANIFEST_PATH, build_x_timeline_backfill, load_x_timeline_backfill


GENERATED_AT = "2026-06-01T14:05:00+05:30"


def manifest(posts: int = 2, comments: int = 3) -> dict[str, object]:
    return {"generated_at": GENERATED_AT, "stats": {"posts": posts, "comments": comments, "db_path": ":memory:"}}


def fixture_db() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.executescript(
        """
        CREATE TABLE posts (
          id INTEGER PRIMARY KEY, post_url TEXT, status_id TEXT, author_handle TEXT,
          author_name TEXT, first_seen_at TEXT, latest_post_timestamp TEXT, latest_version_hash TEXT
        );
        CREATE TABLE comments (
          id INTEGER PRIMARY KEY, parent_post_id INTEGER, comment_url TEXT, reply_hash TEXT,
          author_handle TEXT, author_name TEXT, first_seen_at TEXT, latest_timestamp TEXT,
          latest_version_hash TEXT
        );
        CREATE TABLE comment_versions (
          id INTEGER PRIMARY KEY, comment_id INTEGER, version_hash TEXT, observed_at TEXT,
          comment_timestamp TEXT, text TEXT, raw_json TEXT, source TEXT
        );
        """
    )
    db.executemany(
        "INSERT INTO posts VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (1, "https://x.example/raw-post-1", "1001", "handle", "name", "2026-05-31T01:00:00Z", "2026-05-31T01:10:00Z", "pv1"),
            (2, "https://x.example/raw-post-2", "1002", "handle", "name", "2026-05-31T02:00:00Z", "2026-05-31T02:10:00Z", "pv2"),
        ],
    )
    db.executemany(
        "INSERT INTO comments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (10, 1, "https://x.example/raw-comment-1", "rh-1", "handle", "name", "2026-05-31T01:11:00Z", "2026-05-31T01:12:00Z", "cv1"),
            (11, 1, "https://x.example/raw-comment-2", "rh-2", "handle", "name", "2026-05-31T01:13:00Z", "", "cv2"),
            (12, 2, "https://x.example/raw-comment-3", "rh-3", "handle", "name", "2026-05-31T02:11:00Z", "2026-05-31T02:12:00Z", "cv3"),
        ],
    )
    db.executemany(
        "INSERT INTO comment_versions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (100, 10, "vv1", "2026-05-31T01:15:00Z", "2026-05-31T01:12:30Z", "raw text", '{"raw": true}', "x"),
            (101, 11, "vv2", "2026-05-31T01:16:00Z", "", "raw text", '{"raw": true}', "x"),
            (102, 12, "vv3", "2026-05-31T02:15:00Z", "2026-05-31T02:12:30Z", "raw text", '{"raw": true}', "x"),
        ],
    )
    return db


class XTimelineImportTests(unittest.TestCase):
    def test_in_memory_sqlite_converts_posts_and_comments(self) -> None:
        with closing(fixture_db()) as db:
            result = build_x_timeline_backfill(db, manifest=manifest())
        self.assertEqual(result.gate_status, "GO")
        self.assertEqual(len(result.tweet_rows), 2)
        self.assertEqual(len(result.comment_rows), 3)
        self.assertEqual(result.evidence["tweet_rows_converted"], 2)
        self.assertEqual(result.evidence["comment_rows_converted"], 3)
        self.assertEqual(result.evidence["missing_comment_event_timestamps"], 1)
        self.assertEqual(sum(row["data_health"] == "partial" for row in result.comment_rows), 1)

    def test_rows_preserve_safe_ids_lineage_privacy_and_health(self) -> None:
        with closing(fixture_db()) as db:
            result = build_x_timeline_backfill(db, manifest=manifest())
        tweet = result.tweet_rows[0]
        comment = result.comment_rows[1]
        self.assertEqual(tweet["privacy"], "private_default")
        self.assertEqual(tweet["data_health"], "metadata_only")
        self.assertIn("table:posts", tweet["lineage_refs"])
        self.assertEqual(tweet["metadata"]["post_db_id"], 1)
        self.assertEqual(tweet["metadata"]["status_id"], "1001")
        self.assertEqual(comment["metadata"]["reply_hash"], "rh-2")
        self.assertEqual(comment["metadata"]["parent_post_id"], 1)
        self.assertEqual(comment["metadata"]["event_at_source"], "first_seen_at")
        self.assertEqual(comment["data_health"], "partial")

    def test_raw_fields_are_excluded_from_emitted_rows(self) -> None:
        with closing(fixture_db()) as db:
            result = build_x_timeline_backfill(db, manifest=manifest())
        dumped = json.dumps(result.tweet_rows + result.comment_rows).lower()
        forbidden = (
            "post_url",
            "comment_url",
            "author_handle",
            "author_name",
            "raw_json",
            "raw text",
            "text",
            "https://",
            "x.example",
        )
        for token in forbidden:
            self.assertNotIn(token, dumped)
        self.assertIn("x-db-post:1001", dumped)
        self.assertIn("x-comment:rh-1", dumped)

    def test_count_mismatch_blocks_gate(self) -> None:
        with closing(fixture_db()) as db:
            result = build_x_timeline_backfill(db, manifest=manifest(posts=2, comments=4))
        self.assertEqual(result.gate_status, "BLOCKED")
        self.assertEqual(result.blocked_comment_count, 1)
        self.assertIn("manifest comments=4", result.comment_blocker or "")

    @unittest.skipUnless(DEFAULT_MANIFEST_PATH.exists(), "local X manifest is not present")
    def test_current_local_db_counts_raw_exclusion_and_go_gate(self) -> None:
        manifest_payload = json.loads(DEFAULT_MANIFEST_PATH.read_text())
        db_path = Path(manifest_payload["stats"]["db_path"])
        if not db_path.exists():
            self.skipTest("local X SQLite DB is not present")
        result = load_x_timeline_backfill()
        self.assertEqual(result.gate_status, "GO")
        self.assertEqual(len(result.tweet_rows), result.evidence["expected_tweet_rows"])
        self.assertEqual(len(result.comment_rows), result.evidence["expected_comment_rows"])
        self.assertEqual(
            result.evidence["missing_comment_event_timestamps"],
            result.evidence["partial_comment_rows"],
        )
        self.assertEqual(
            sum(row["data_health"] == "partial" for row in result.comment_rows),
            result.evidence["partial_comment_rows"],
        )
        dumped = json.dumps(result.tweet_rows + result.comment_rows).lower()
        for token in ("post_url", "comment_url", "author_handle", "author_name", "raw_json", "chunk_text", "search_text", "https://", "x.com"):
            self.assertNotIn(token, dumped)


if __name__ == "__main__":
    unittest.main()
