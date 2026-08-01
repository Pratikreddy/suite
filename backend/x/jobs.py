"""Kafka-run X collection followed by typed Child/Father synchronization."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
from pathlib import Path
from typing import Any, Mapping

from backend.collectors.contracts import CollectorBatch, bounded_limit
from backend.collectors.service import run_collector
from backend.projection.contracts import sha256_json


class TwitExportProvider:
    provider_name = "twit"
    configuration_key = "twit:local-private-x"
    configured = True

    def __init__(self, rows: list[dict[str, Any]], digest: str) -> None:
        self.rows = rows
        self.digest = digest
        self.configuration_fingerprint = sha256_json({
            "provider": self.provider_name,
            "configuration_key": self.configuration_key,
            "contract_version": 1,
        })

    def collect(self, cursor: Mapping[str, Any], limit: int) -> CollectorBatch:
        bounded_limit(limit)
        offset = int(cursor.get("offset") or 0) if cursor.get("digest") == self.digest else 0
        selected = tuple(self.rows[offset:offset + limit])
        return CollectorBatch(
            records=selected,
            next_cursor={"digest": self.digest, "offset": offset + len(selected)},
            provider_metadata={"bounded": True, "available": len(self.rows)},
        )


def _export_rows(path: Path) -> tuple[list[dict[str, Any]], str]:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    rows_by_source: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            raw = json.loads(line)
            event_at = raw.get("post_timestamp") or raw.get("post_scraped_at")
            status_match = re.search(r"/(?:status|statuses)/(\d+)(?:[/?#]|$)", str(raw.get("post_url") or ""))
            source_id = status_match.group(1) if status_match else ""
            if not source_id or not event_at:
                continue
            rows_by_source[source_id] = {
                # The export's post_id is Twit's private SQLite row number.  It is
                # not stable across databases and must never become a Suite ID.
                "source_record_id": source_id,
                "event_at": str(event_at),
                "privacy_level": "internal",
                "title": f"{raw.get('author_handle') or 'X'} post",
                "post_text": str(raw.get("chunk_text") or raw.get("search_text") or ""),
                "author_handle": str(raw.get("author_handle") or ""),
                "conversation_id": source_id,
                "metrics": {
                    "comment_count": int(raw.get("comment_count") or 0),
                    "tags": list(raw.get("tags") or []),
                    "post_url": str(raw.get("post_url") or ""),
                },
            }
    return list(rows_by_source.values()), digest


def _run_exact_script(root: Path, name: str, *args: str, timeout: int = 1800) -> subprocess.CompletedProcess[str]:
    command = [str(root / "runtime/venv/bin/python"), str(root / "backend/children/x" / name), *args]
    return subprocess.run(command, cwd=str(root), capture_output=True, text=True, timeout=timeout)


def _export_twit(root: Path, twit_root: Path, db_path: Path, export_dir: Path) -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(twit_root / "backend/src")
    process = subprocess.run(
        [str(root / "runtime/venv/bin/python"), "-m", "twit", "--db-path", str(db_path),
         "export", "palimpsest", "--export-dir", str(export_dir)],
        cwd=str(twit_root), env=env, capture_output=True, text=True, timeout=300,
    )
    if process.returncode != 0:
        raise RuntimeError("X export failed after the proven scraper completed")


def _sync_export(connection: Any, provider: TwitExportProvider, context: Any, label: str) -> tuple[dict[str, int], list[str]]:
    totals = {"seen": 0, "inserted": 0, "unchanged": 0, "tombstoned": 0}
    father_ids: list[str] = []
    batch = 0
    while True:
        result = run_collector(connection, "x", provider,
            idempotency_key=f"x:{context.job_id}:{label}:{batch:04d}", limit=1000)
        totals["seen"] += result.records_seen
        totals["inserted"] += result.records_inserted
        totals["unchanged"] += result.records_unchanged
        totals["tombstoned"] += result.records_tombstoned
        father_ids.extend(result.father_ids)
        batch += 1
        context.raise_if_cancelled()
        if result.records_seen < 1000:
            break
    return totals, list(dict.fromkeys(father_ids))


def collect_fresh(connection: Any, payload: Mapping[str, Any], context: Any) -> dict[str, Any]:
    root = Path(os.environ.get("SUITE_ROOT") or Path.cwd()).resolve()
    twit_root = Path(os.environ.get("SUITE_TWIT_ROOT") or (Path.home() / "Desktop/main/twit")).resolve()
    source_root = (root / "data/children/x/runtime").resolve()
    db_path = source_root / "db/twit.db"
    export_path = source_root / "exports/palimpsest/threads.jsonl"
    backend_src = twit_root / "backend/src"
    if not backend_src.is_dir() or not db_path.is_file():
        raise RuntimeError("X collector is not configured")
    with sqlite3.connect(db_path) as source_db:
        before_status_ids = {str(row[0]) for row in source_db.execute("SELECT status_id FROM posts WHERE status_id IS NOT NULL AND status_id <> ''")}
    context.raise_if_cancelled()
    process = _run_exact_script(root, "x_discover_http.py", "--limit", str(int(payload.get("max_posts") or 100)))
    if process.returncode != 0:
        raise RuntimeError("Proven X HTTP discovery failed; confirm the saved X profile is logged in")
    context.raise_if_cancelled()
    with sqlite3.connect(db_path) as source_db:
        after_status_ids = {str(row[0]) for row in source_db.execute("SELECT status_id FROM posts WHERE status_id IS NOT NULL AND status_id <> ''")}
    new_status_ids = sorted(after_status_ids - before_status_ids)
    media_process = None
    if new_status_ids:
        media_process = _run_exact_script(root, "x_media_download.py", "--status-ids", ",".join(new_status_ids), "--max-gb", "12")
        if media_process.returncode != 0:
            raise RuntimeError("Proven X media download failed")
    _export_twit(root, twit_root, db_path, export_path.parent)
    rows, digest = _export_rows(export_path)
    provider = TwitExportProvider(rows, digest)
    totals, father_ids = _sync_export(connection, provider, context, "pull")
    return {
        "ok": True, "counts": totals, "father_ids": list(dict.fromkeys(father_ids)),
        "cache_namespace": "x", "source": "twit", "raw_paths_exposed": False,
        "new_fathers": len(new_status_ids), "new_father_ids": new_status_ids,
        "proven_pipeline": {"commit": "e5426ae", "discovery": "x_discover_http.py",
            "recapture": "x_recapture_lite.py", "media": "x_media_download.py"},
        "discovery_summary": process.stdout.strip().splitlines()[-1] if process.stdout.strip() else "",
        "media_summary": media_process.stdout.strip().splitlines()[-1] if media_process and media_process.stdout.strip() else "",
    }


def backfill_latest_media(connection: Any, payload: Mapping[str, Any], context: Any) -> dict[str, Any]:
    """Download retained media only for genuinely new posts from the latest X pull."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT created_at, completed_at FROM suite_jobs
            WHERE lane='x_scraper' AND job_type='x.collect_fresh' AND status='succeeded'
            ORDER BY created_at DESC, job_id DESC LIMIT 1
            """
        )
        pull = cursor.fetchone()
        if pull is None:
            return {"ok": True, "counts": {"targets": 0, "saved": 0}, "cache_namespace": "x"}
        cursor.execute(
            """
            SELECT DISTINCT source_record_id FROM x
            WHERE source_version=1 AND created_at >= %s AND created_at <= %s
            ORDER BY source_record_id
            """,
            pull,
        )
        status_ids = [str(row[0]) for row in cursor.fetchall()]
    connection.rollback()
    context.raise_if_cancelled()
    root = Path(os.environ.get("SUITE_ROOT") or Path.cwd()).resolve()
    twit_root = Path(os.environ.get("SUITE_TWIT_ROOT") or (Path.home() / "Desktop/main/twit")).resolve()
    recapture = _run_exact_script(root, "x_recapture_lite.py", "--status-ids", ",".join(status_ids), "--limit", str(len(status_ids)))
    if recapture.returncode != 0:
        raise RuntimeError("Proven X recapture failed")
    media = _run_exact_script(root, "x_media_download.py", "--status-ids", ",".join(status_ids), "--max-gb", str(float(payload.get("max_gb") or 12.0)))
    if media.returncode != 0:
        raise RuntimeError("Proven X media download failed")
    db_path = root / "data/children/x/runtime/db/twit.db"
    export_path = root / "data/children/x/runtime/exports/palimpsest/threads.jsonl"
    _export_twit(root, twit_root, db_path, export_path.parent)
    rows, digest = _export_rows(export_path)
    provider = TwitExportProvider(rows, digest)
    totals, father_ids = _sync_export(connection, provider, context, "backfill")
    return {"ok": True, "recapture_summary": recapture.stdout.strip().splitlines()[-1] if recapture.stdout.strip() else "",
            "media_summary": media.stdout.strip().splitlines()[-1] if media.stdout.strip() else "",
            "sync": totals, "cache_namespace": "x", "father_ids": father_ids}


def recapture_recent(connection: Any, payload: Mapping[str, Any], context: Any) -> dict[str, Any]:
    """Run the exact committed recapture/download stages for recent stored posts."""
    root = Path(os.environ.get("SUITE_ROOT") or Path.cwd()).resolve()
    twit_root = Path(os.environ.get("SUITE_TWIT_ROOT") or (Path.home() / "Desktop/main/twit")).resolve()
    db_path = root / "data/children/x/runtime/db/twit.db"
    export_path = root / "data/children/x/runtime/exports/palimpsest/threads.jsonl"
    limit = max(1, min(int(payload.get("limit") or 100), 500))
    with sqlite3.connect(db_path) as source_db:
        status_ids = [str(row[0]) for row in source_db.execute(
            """SELECT status_id FROM posts WHERE status_id IS NOT NULL AND status_id <> ''
               ORDER BY COALESCE(latest_post_timestamp, first_seen_at) DESC, id DESC LIMIT ?""",
            (limit,),
        )]
    context.raise_if_cancelled()
    recapture = _run_exact_script(root, "x_recapture_lite.py", "--status-ids", ",".join(status_ids), "--limit", str(len(status_ids)))
    if recapture.returncode != 0:
        raise RuntimeError("Proven X recent-post recapture failed")
    media = _run_exact_script(root, "x_media_download.py", "--status-ids", ",".join(status_ids), "--max-gb", str(float(payload.get("max_gb") or 12.0)))
    if media.returncode != 0:
        raise RuntimeError("Proven X recent-post media download failed")
    _export_twit(root, twit_root, db_path, export_path.parent)
    rows, digest = _export_rows(export_path)
    totals, father_ids = _sync_export(connection, TwitExportProvider(rows, digest), context, "recent")
    return {"ok": True, "requested": len(status_ids), "status_ids": status_ids,
            "recapture_summary": recapture.stdout.strip().splitlines()[-1] if recapture.stdout.strip() else "",
            "media_summary": media.stdout.strip().splitlines()[-1] if media.stdout.strip() else "",
            "sync": totals, "cache_namespace": "x", "father_ids": father_ids,
            "proven_pipeline_commit": "e5426ae"}


def _comment_media_scope_ids(rows: list[tuple[Any, ...]]) -> tuple[set[str], set[str]]:
    """Return positively-proven unrelated IDs and IDs that must be preserved."""

    main_author_by_father = {
        str(row[2]): str(row[3] or "")
        for row in rows if str(row[0]) == "post" and str(row[3] or "")
    }
    preserve_ids = {str(row[1]) for row in rows if str(row[0]) == "post"}
    unrelated_ids: set[str] = set()
    for row in rows:
        source_kind, entity_id, father_id, author_handle = row[:4]
        if str(source_kind) != "comment":
            continue
        main_author = main_author_by_father.get(str(father_id), "")
        comment_author = str(author_handle or "")
        if not main_author or not comment_author or comment_author == main_author:
            preserve_ids.add(str(entity_id))
        else:
            unrelated_ids.add(str(entity_id))
    unrelated_ids.difference_update(preserve_ids)
    return unrelated_ids, preserve_ids


def _urls_in_payload(value: object) -> set[str]:
    urls: set[str] = set()
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, Mapping):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, str) and item.startswith(("http://", "https://")):
            urls.add(item)
    return urls


def _comment_media_url_hashes(
    rows: list[tuple[Any, ...]], preserve_ids: set[str]
) -> tuple[set[str], set[str]]:
    """Classify legacy filename URL hashes without re-downloading any media."""

    allowed: set[str] = set()
    unrelated: set[str] = set()
    for row in rows:
        try:
            raw = json.loads(str(row[4] or "{}"))
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        hashes = {
            hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
            for url in _urls_in_payload(raw)
        }
        if str(row[0]) == "post" or str(row[1]) in preserve_ids:
            allowed.update(hashes)
        elif str(row[0]) == "comment":
            unrelated.update(hashes)
    unrelated.difference_update(allowed)
    return unrelated, allowed


def cleanup_unrelated_comment_media(
    connection: Any, payload: Mapping[str, Any], context: Any
) -> dict[str, Any]:
    """Delete only downloaded media owned by unrelated X comments/replies.

    PostgreSQL source JSON, URLs, hashes, text and timestamps remain untouched.
    Main-post and same-author thread media are always preserved.  The durable
    ``suite_jobs.result`` object is the tombstone receipt for every removed file.
    """

    if str(payload.get("policy") or "") != "delete_unrelated_comment_media_only":
        raise RuntimeError("The X comment-media cleanup policy was not explicitly selected")
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT source_kind,source_entity_stable_id,palimpsest_id,
                   lower(coalesce(author_handle,'')) AS author_handle,
                   raw_payload_text
            FROM x_source_versions
            ORDER BY source_version_rowid
            """
        )
        rows = cursor.fetchall()
    connection.rollback()
    unrelated_ids, preserve_ids = _comment_media_scope_ids(rows)
    unrelated_url_hashes, allowed_url_hashes = _comment_media_url_hashes(rows, preserve_ids)

    root = Path(os.environ.get("SUITE_ROOT") or Path.cwd()).resolve()
    directories = (
        root / "data/children/x/runtime/media",
        root / "data/children/x/runtime/screenshots",
    )
    candidates: list[tuple[Path, str, str, int]] = []
    for directory in directories:
        if not directory.is_dir():
            continue
        for path in directory.iterdir():
            if not path.is_file() or path.is_symlink():
                continue
            match = re.match(r"^(?:thread_)?(\d+)[._-]", path.name)
            url_hash_match = re.search(r"-([0-9a-f]{24})\.[^.]+$", path.name, re.I)
            url_hash = url_hash_match.group(1).lower() if url_hash_match else ""
            if not match:
                continue
            proven_unrelated = match.group(1) in unrelated_ids
            if url_hash:
                if url_hash in allowed_url_hashes:
                    proven_unrelated = False
                elif url_hash in unrelated_url_hashes:
                    proven_unrelated = True
            if not proven_unrelated:
                continue
            resolved = path.resolve()
            try:
                relative = resolved.relative_to(root).as_posix()
            except ValueError:
                continue
            candidates.append((resolved, match.group(1), relative, resolved.stat().st_size))
    candidates.sort(key=lambda item: item[2])
    planned = [
        {
            "source_entity_stable_id": entity_id,
            "storage_ref": relative,
            "content_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "byte_size": byte_size,
        }
        for path, entity_id, relative, byte_size in candidates
    ]
    context.raise_if_cancelled()
    deleted: list[dict[str, object]] = []
    failures: list[dict[str, str]] = []
    for item, candidate in zip(planned, candidates, strict=True):
        path = candidate[0]
        try:
            path.unlink()
            deleted.append(item)
        except OSError as exc:
            failures.append({"storage_ref": str(item["storage_ref"]), "error": type(exc).__name__})
    return {
        "ok": not failures,
        "policy": "delete_unrelated_comment_media_only",
        "unrelated_comment_id_count": len(unrelated_ids),
        "unrelated_comment_media_url_hash_count": len(unrelated_url_hashes),
        "preserved_policy_media_url_hash_count": len(allowed_url_hashes),
        "preserved_main_or_same_author_id_count": len(preserve_ids),
        "planned_files": len(planned),
        "deleted_files": len(deleted),
        "deleted_bytes": sum(int(item["byte_size"]) for item in deleted),
        "deleted_items": deleted,
        "failures": failures,
        "source_metadata_preserved_in_postgresql": True,
        "main_and_same_author_thread_media_preserved": True,
        "cache_namespace": "x",
    }
