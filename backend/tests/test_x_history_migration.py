from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.x.history_migration import iter_source_versions, open_source


SCHEMA = """
CREATE TABLE posts (
  id INTEGER PRIMARY KEY,
  post_url TEXT NOT NULL UNIQUE,
  status_id TEXT,
  author_handle TEXT,
  author_name TEXT,
  first_seen_at TEXT NOT NULL,
  latest_post_timestamp TEXT,
  latest_version_hash TEXT
);
CREATE TABLE post_versions (
  id INTEGER PRIMARY KEY,
  post_id INTEGER NOT NULL REFERENCES posts(id),
  version_hash TEXT NOT NULL,
  observed_at TEXT NOT NULL,
  post_timestamp TEXT,
  text TEXT,
  stats_json TEXT,
  raw_json TEXT NOT NULL,
  source TEXT,
  UNIQUE(post_id, version_hash)
);
CREATE TABLE comments (
  id INTEGER PRIMARY KEY,
  parent_post_id INTEGER NOT NULL REFERENCES posts(id),
  comment_url TEXT,
  reply_hash TEXT NOT NULL UNIQUE,
  author_handle TEXT,
  author_name TEXT,
  first_seen_at TEXT NOT NULL,
  latest_timestamp TEXT,
  latest_version_hash TEXT
);
CREATE TABLE comment_versions (
  id INTEGER PRIMARY KEY,
  comment_id INTEGER NOT NULL REFERENCES comments(id),
  version_hash TEXT NOT NULL,
  observed_at TEXT NOT NULL,
  comment_timestamp TEXT,
  text TEXT,
  raw_json TEXT NOT NULL,
  source TEXT,
  UNIQUE(comment_id, version_hash)
);
"""


class XHistorySourceTests(unittest.TestCase):
    def test_source_versions_are_stable_and_keep_unknown_event_time(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "twit.db"
            source = sqlite3.connect(path)
            source.executescript(SCHEMA)
            post_hash = "a" * 64
            comment_hash = "b" * 64
            source.execute(
                "INSERT INTO posts VALUES (1, ?, ?, ?, ?, ?, ?, ?)",
                (
                    "https://x.com/pratik/status/123",
                    "123",
                    "pratik",
                    "Pratik",
                    "2026-07-01T00:00:00+00:00",
                    "2026-07-01T01:00:00+00:00",
                    post_hash,
                ),
            )
            source.execute(
                "INSERT INTO post_versions VALUES (1, 1, ?, ?, NULL, ?, ?, ?, ?)",
                (
                    post_hash,
                    "2026-07-01T02:00:00+00:00",
                    "post body",
                    "{}",
                    '{"text":"post body"}',
                    "test",
                ),
            )
            source.execute(
                "INSERT INTO comments VALUES (1, 1, ?, ?, ?, ?, ?, NULL, ?)",
                (
                    "https://x.com/person/status/456",
                    "reply-stable",
                    "person",
                    "Person",
                    "2026-07-01T02:00:00+00:00",
                    comment_hash,
                ),
            )
            source.execute(
                "INSERT INTO comment_versions VALUES (1, 1, ?, ?, ?, ?, ?, ?)",
                (
                    comment_hash,
                    "2026-07-01T03:00:00+00:00",
                    "2026-07-01T02:30:00+00:00",
                    "comment body",
                    '{"text":"comment body"}',
                    "test",
                ),
            )
            source.commit()
            source.close()

            first = list(iter_source_versions(open_source(path)))
            second = list(iter_source_versions(open_source(path)))

            self.assertEqual(len(first), 2)
            self.assertEqual(
                [row.x_source_version_id for row in first],
                [row.x_source_version_id for row in second],
            )
            self.assertEqual(first[0].parent_source_record_id, "123")
            self.assertEqual(first[0].source_kind, "post")
            self.assertIsNone(first[0].source_event_at)
            self.assertEqual(first[0].source_event_at_text, "")
            self.assertEqual(first[1].source_kind, "comment")
            self.assertEqual(first[1].source_entity_stable_id, "reply-stable")
            self.assertEqual(len(first[0].source_row_sha256), 64)
            self.assertEqual(len(first[1].raw_payload_sha256), 64)


if __name__ == "__main__":
    unittest.main()
