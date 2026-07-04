from pathlib import Path

from twit.db import TwitDB
from twit.export import export_palimpsest
from twit.legacy import import_legacy


FIXTURE = Path(__file__).parent / "fixtures" / "legacy"


def test_legacy_import_dedupes_posts_and_versions(tmp_path):
    db = TwitDB(tmp_path / "twit.db")
    result = import_legacy(db, FIXTURE)
    stats = db.stats()

    assert result["posts_loaded"] == 3
    assert stats["posts"] == 2
    assert stats["post_versions"] == 3
    assert stats["comments"] == 1
    assert stats["thread_chunks"] == 2
    assert db.get_post_by_url("https://x.com/example/status/100?foo=bar") is not None


def test_export_palimpsest_writes_threads_and_manifest(tmp_path):
    db = TwitDB(tmp_path / "twit.db")
    import_legacy(db, FIXTURE)
    result = export_palimpsest(db, tmp_path / "exports")

    assert result["threads_written"] == 2
    assert (tmp_path / "exports" / "threads.jsonl").exists()
    assert (tmp_path / "exports" / "manifest.json").exists()
    assert (tmp_path / "exports" / "source_status.json").exists()


def test_search_finds_thread_text(tmp_path):
    db = TwitDB(tmp_path / "twit.db")
    import_legacy(db, FIXTURE)

    rows = db.search("drones")
    assert rows
    assert rows[0]["post_url"].endswith("/status/100")


def test_comment_media_changes_create_new_version(tmp_path):
    db = TwitDB(tmp_path / "twit.db")
    db.init()
    parent = "https://x.com/example/status/100"
    base = {
        "parent_post_url": parent,
        "post_url": "https://x.com/replier/status/200",
        "text": "same words",
        "author_handle": "@replier",
        "timestamp": "2026-07-03T00:00:00+00:00",
        "captured_at": "2026-07-03T00:00:01+00:00",
    }

    db.upsert_comment(base)
    db.upsert_comment({**base, "images": [{"src": "https://pbs.twimg.com/media/img1.jpg", "alt": "diagram"}]})

    with db.connect() as conn:
        versions = conn.execute("SELECT raw_json FROM comment_versions").fetchall()

    assert len(versions) == 2
    assert "img1.jpg" in versions[-1]["raw_json"]


def test_post_tags_and_nsfw_flag_export_to_palimpsest(tmp_path):
    db = TwitDB(tmp_path / "twit.db")
    db.init()
    post_id, _inserted = db.upsert_post({
        "post_url": "https://x.com/example/status/999",
        "text": "NSFW map archive note",
        "captured_at": "2026-06-04T00:00:00+00:00",
    })
    db.rebuild_thread_chunk(post_id)

    result = export_palimpsest(db, tmp_path / "exports")
    rows = (tmp_path / "exports" / "threads.jsonl").read_text(encoding="utf-8").splitlines()

    assert result["threads_written"] == 1
    assert '"tags": ["nsfw"]' in rows[0]
    assert '"nsfw_candidate": true' in rows[0]
