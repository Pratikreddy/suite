from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from .db import TwitDB


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if not path.exists():
        return records
    with path.open("r", encoding="utf-8") as file:
        for line in file:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict):
                records.append(payload)
    return records


def import_legacy(db: TwitDB, source_dir: Path, archive_dir: Path | None = None) -> dict[str, Any]:
    db.init()
    posts = read_jsonl(source_dir / "posts.jsonl")
    replies = read_jsonl(source_dir / "replies.jsonl")
    post_versions_inserted = 0
    comment_versions_inserted = 0

    run_id = db.create_run("legacy-import", total_items=len(posts) + len(replies), metadata={"source_dir": str(source_dir)})
    try:
        for index, post in enumerate(posts, start=1):
            _post_id, inserted = db.upsert_post(post)
            post_versions_inserted += int(inserted)
            if index % 100 == 0:
                db.update_run(run_id, stage="posts", completed_items=index, current_item=post.get("post_url"))
        completed = len(posts)
        for offset, reply in enumerate(replies, start=1):
            if reply.get("parent_post_url"):
                _comment_id, inserted = db.upsert_comment(reply, rebuild_chunk=False)
                comment_versions_inserted += int(inserted)
            completed = len(posts) + offset
            if offset % 100 == 0:
                db.update_run(run_id, stage="comments", completed_items=completed, current_item=reply.get("post_url"))
        chunks = db.rebuild_all_thread_chunks()
        db.update_run(run_id, status="completed", stage="done", completed_items=len(posts) + len(replies), message="legacy import complete")
        db.add_event(run_id, "legacy_import_complete", "legacy import complete", metadata={"chunks": chunks})
    except Exception as error:
        db.update_run(run_id, status="failed", stage="failed", message=str(error))
        db.add_event(run_id, "legacy_import_failed", str(error), level="error")
        raise

    archived_files = 0
    if archive_dir is not None:
        archived_files = archive_legacy_files(source_dir, archive_dir)

    return {
        "run_id": run_id,
        "source_dir": str(source_dir),
        "posts_loaded": len(posts),
        "replies_loaded": len(replies),
        "post_versions_inserted": post_versions_inserted,
        "comment_versions_inserted": comment_versions_inserted,
        "thread_chunks": db.stats()["thread_chunks"],
        "archived_files": archived_files,
        "db_path": str(db.path),
    }


def archive_legacy_files(source_dir: Path, archive_dir: Path) -> int:
    archive_dir.mkdir(parents=True, exist_ok=True)
    copied = 0
    for pattern in ("*.jsonl", "*.json", "*.txt", "*.md"):
        for source_file in source_dir.glob(pattern):
            if source_file.is_file():
                shutil.copy2(source_file, archive_dir / source_file.name)
                copied += 1
    sibling_twit = source_dir.parent / "twit"
    if sibling_twit.exists():
        target = archive_dir / "twit-export"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(sibling_twit, target)
        copied += sum(1 for item in target.rglob("*") if item.is_file())
    return copied
