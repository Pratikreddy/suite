#!/usr/bin/env python3
"""Tests for X media main/quote/self-thread retention policy.

Run: runtime/venv/bin/python backend/tests/test_x_media_policy.py
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.children.x.media_policy import (  # noqa: E402
    MediaTarget,
    cleanup_candidates,
    collect_policy_targets,
    scan_media_files,
    targets_for_main_record,
)


def _create_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE posts (
          id INTEGER PRIMARY KEY,
          post_url TEXT,
          status_id TEXT,
          author_handle TEXT,
          first_seen_at TEXT,
          latest_post_timestamp TEXT
        );
        CREATE TABLE post_versions (
          id INTEGER PRIMARY KEY,
          post_id INTEGER,
          raw_json TEXT,
          source TEXT
        );
        CREATE TABLE comments (
          id INTEGER PRIMARY KEY,
          parent_post_id INTEGER,
          comment_url TEXT,
          author_handle TEXT
        );
        CREATE TABLE comment_versions (
          id INTEGER PRIMARY KEY,
          comment_id INTEGER,
          raw_json TEXT
        );
        """
    )
    conn.execute(
        "INSERT INTO posts VALUES (1, 'https://x.com/a/status/100', '100', '@a', '2026-01-01', '2026-01-01')"
    )
    conn.execute(
        "INSERT INTO post_versions VALUES (1, 1, ?, 'fx_recapture')",
        (
            json.dumps(
                {
                    "images": [{"src": "https://pbs.twimg.com/media/main.jpg"}],
                    "videos": [{"src": "https://video.twimg.com/main.mp4"}],
                    "quoted_post": {
                        "post_url": "https://x.com/b/status/200",
                        "images": [{"src": "https://pbs.twimg.com/media/quote.png"}],
                        "videos": [],
                    },
                }
            ),
        ),
    )
    conn.execute(
        "INSERT INTO comments VALUES (1, 1, 'https://x.com/a/status/101', '@a')"
    )
    conn.execute(
        "INSERT INTO comment_versions VALUES (1, 1, ?)",
        (json.dumps({"images": [{"src": "https://pbs.twimg.com/media/thread.jpg"}], "videos": []}),),
    )
    conn.execute(
        "INSERT INTO comments VALUES (2, 1, 'https://x.com/other/status/300', '@other')"
    )
    conn.execute(
        "INSERT INTO comment_versions VALUES (2, 2, ?)",
        (json.dumps({"images": [{"src": "https://pbs.twimg.com/media/reply.jpg"}], "videos": []}),),
    )
    conn.commit()
    conn.close()


class XMediaPolicyTests(unittest.TestCase):
    def test_main_record_targets_main_and_quote_only(self) -> None:
        targets = targets_for_main_record(
            "100",
            {
                "images": [{"src": "https://pbs.twimg.com/media/main.jpg"}],
                "videos": [{"src": "https://video.twimg.com/main.mp4"}],
                "quoted_post": {
                    "post_url": "https://x.com/b/status/200",
                    "images": [{"src": "https://pbs.twimg.com/media/quote.jpg"}],
                    "videos": [{"src": "https://video.twimg.com/quote.mp4"}],
                },
            },
        )
        self.assertEqual(
            sorted((target.scope, target.filename) for target in targets),
            [
                ("main", "100.image1.jpg"),
                ("main", "100.video1.mp4"),
                ("quoted", "100.qimage1.jpg"),
                ("quoted", "100.qvideo1.mp4"),
            ],
        )

    def test_collect_policy_targets_keeps_same_author_thread_not_other_reply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "twit.db"
            _create_db(db_path)
            targets = collect_policy_targets(db_path=db_path)
        filenames = sorted(target.filename for target in targets)
        self.assertIn("100.image1.jpg", filenames)
        self.assertIn("100.video1.mp4", filenames)
        self.assertIn("100.qimage1.png", filenames)
        self.assertIn("thread_100_101.image1.jpg", filenames)
        self.assertNotIn("thread_100_300.image1.jpg", filenames)

    def test_cleanup_candidates_remove_legacy_duplicates_and_outside_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            media_dir = Path(tmp)
            for name in (
                "100.image1.jpg",
                "100.video1.mp4",
                "100-legacy.jpg",
                "300-outside.jpg",
                "media-files-index.jsonl",
            ):
                (media_dir / name).write_bytes(b"x")
            files = scan_media_files(media_dir)
        targets = [
            MediaTarget("main", "100", "100", "100.image1.jpg", "https://pbs.twimg.com/media/main.jpg", "image"),
            MediaTarget("main", "100", "100", "100.video1.mp4", "https://video.twimg.com/main.mp4", "video"),
        ]
        candidates, summary = cleanup_candidates(files, targets)
        by_name = {candidate["filename"]: candidate["reason"] for candidate in candidates}
        self.assertEqual(by_name["100-legacy.jpg"], "legacy_duplicate_covered_by_canonical_files")
        self.assertEqual(by_name["300-outside.jpg"], "outside_main_quote_self_thread_policy")
        self.assertNotIn("media-files-index.jsonl", by_name)
        self.assertEqual(summary["candidate_files"], 2)


if __name__ == "__main__":
    unittest.main()
