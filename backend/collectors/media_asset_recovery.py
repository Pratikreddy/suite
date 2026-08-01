"""Build internal ID-to-file receipts without exposing local paths over HTTP."""

from __future__ import annotations

import hashlib
import json
import mimetypes
import shutil
import re
import subprocess
from pathlib import Path
from typing import Any

from backend.db.ids import stable_uuid


def _digest(path: Path) -> str:
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def _managed(path: Path, root: Path, digest: str) -> Path:
    resolved = path.resolve()
    try:
        relative = resolved.relative_to(root).as_posix()
        if re.fullmatch(r"[a-zA-Z0-9._/-]+", relative) and not any(
            part in {"", ".", ".."} for part in Path(relative).parts
        ):
            return resolved
    except ValueError:
        pass
    suffix = resolved.suffix.lower() if resolved.suffix else ".bin"
    target = root / "data" / "children" / "media" / "runtime" / "recovered" / f"{digest}{suffix}"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        shutil.copy2(resolved, target)
    return target.resolve()


def _usable_asset(path: Path) -> bool:
    """Reject bookkeeping/index files that can never be Media content."""

    if not path.is_file() or path.suffix.lower() in {".json", ".jsonl", ".csv", ".tsv"}:
        return False
    content_type = mimetypes.guess_type(path.name)[0] or ""
    return content_type.startswith(("image/", "audio/", "video/"))


def _insert(target: Any, root: Path, media_id: Any, path: Path, provenance: dict[str, Any]) -> bool:
    digest = _digest(path)
    managed = _managed(path, root, digest)
    relative = managed.relative_to(root).as_posix()
    content_type = mimetypes.guess_type(managed.name)[0] or "application/octet-stream"
    with target.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO suite_media_assets(
                media_asset_id, media_id, storage_ref, content_type,
                byte_size, content_hash, provenance
            ) VALUES (%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (media_id,receipt_version) DO NOTHING
            """,
            (
                stable_uuid("media.asset", media_id, 1), media_id, relative, content_type,
                managed.stat().st_size, digest, json.dumps(provenance, sort_keys=True),
            ),
        )
        return cursor.rowcount == 1


def record_media_asset(target: Any, root: Path, media_id: Any, path: Path, provenance: dict[str, Any]) -> bool:
    """Create one managed, ID-only receipt for an already-materialized media Child."""

    return _insert(target, root, media_id, path, provenance)


def recover_media_assets(source: Any, target: Any, root: Path) -> dict[str, int]:
    inserted = unchanged = missing = 0
    with source.cursor() as cursor:
        cursor.execute(
            """
            SELECT source_record_id, source_lane_id, stored_path, original_path, source_path
            FROM media ORDER BY source_lane_id, source_record_id
            """
        )
        rows = cursor.fetchall()
    for source_record_id, source_lane_id, *paths in rows:
        path = next((Path(value) for value in paths if value and _usable_asset(Path(value))), None)
        if path is None:
            missing += 1
            continue
        with target.cursor() as cursor:
            cursor.execute(
                "SELECT media_id FROM media WHERE source_lane_id=%s AND source_record_id=%s",
                (source_lane_id, source_record_id),
            )
            row = cursor.fetchone()
        if row is None:
            missing += 1
            continue
        created = _insert(target, root, row[0], path, {
            "source": "suite_old_backend_20260710",
            "source_lane_id": source_lane_id,
            "source_record_id": source_record_id,
            "path_exposed_over_http": False,
        })
        inserted += int(created)
        unchanged += int(not created)

    index = root / "data" / "children" / "media" / "runtime" / "media-index.jsonl"
    if index.is_file():
        for line in index.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            digest = str(item.get("image_sha256") or "")
            if len(digest) != 64:
                continue
            path = next((Path(str(item.get(key))) for key in ("stored_path", "archived_original_path", "original_path") if item.get(key) and Path(str(item.get(key))).is_file()), None)
            if path is None:
                continue
            with target.cursor() as cursor:
                cursor.execute("SELECT media_id FROM media WHERE original_sha256=%s", (digest,))
                matches = cursor.fetchall()
            for (media_id,) in matches:
                created = _insert(target, root, media_id, path, {
                    "source": "media-index.jsonl",
                    "image_sha256": digest,
                    "path_exposed_over_http": False,
                })
                inserted += int(created)
                unchanged += int(not created)
    target.commit()
    source.rollback()
    return {"inserted": inserted, "unchanged": unchanged, "missing": missing}


def recover_local_media_assets(target: Any, root: Path) -> dict[str, int]:
    """Add ID-only receipts for current local_media rows with a real storage_ref."""

    inserted = unchanged = missing = 0
    with target.cursor() as cursor:
        cursor.execute(
            """
            SELECT child.media_id, child.original_payload ->> 'storage_ref'
            FROM media child
            LEFT JOIN suite_media_assets_current asset USING(media_id)
            WHERE child.source_lane_id='local_media' AND asset.media_id IS NULL
            ORDER BY child.media_id
            """
        )
        rows = cursor.fetchall()
    for media_id, storage_ref in rows:
        path = (root / str(storage_ref or "")).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            missing += 1
            continue
        if not storage_ref or not path.is_file():
            missing += 1
            continue
        created = _insert(target, root, media_id, path, {
            "source": "local_media.original_payload.storage_ref",
            "path_exposed_over_http": False,
        })
        inserted += int(created)
        unchanged += int(not created)
    target.commit()
    return {"inserted": inserted, "unchanged": unchanged, "missing": missing}


def repair_consolidated_media_assets(target: Any, root: Path) -> dict[str, int]:
    """Append corrected receipts for consolidated rows mapped to index files."""

    runtime = root / "data" / "children" / "media" / "runtime"
    candidates: dict[str, Path] = {}
    candidate_roots = (
        runtime,
        root / "data" / "children" / "communications" / "runtime" / "media",
    )
    for candidate_root in candidate_roots:
        for path in candidate_root.glob("*"):
            if _usable_asset(path):
                candidates[path.stem] = path
    index_path = runtime / "media-index.jsonl"
    index: dict[str, dict[str, Any]] = {}
    if index_path.is_file():
        for line in index_path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if item.get("id"):
                index[str(item["id"])] = item

    with target.cursor() as cursor:
        cursor.execute(
            """
            SELECT child.media_id, child.source_record_id,
                   current.media_asset_id, current.storage_ref,
                   current.receipt_version
            FROM media child
            JOIN suite_media_assets_current current USING(media_id)
            WHERE child.source_lane_id='local_media'
              AND current.storage_ref ~ '[.]jsonl?$'
            ORDER BY child.media_id
            """
        )
        rows = cursor.fetchall()

    repaired = missing = 0
    for media_id, source_record_id, old_asset_id, old_storage_ref, old_version in rows:
        original_id = str(source_record_id).split(":", 1)[-1]
        path = candidates.get(original_id) or candidates.get(original_id[:16])
        item = index.get(original_id)
        if path is None and item:
            path = next((
                Path(str(item.get(key)))
                for key in ("stored_path", "archived_original_path", "original_path")
                if item.get(key) and _usable_asset(Path(str(item.get(key))))
            ), None)
        if path is None and item:
            # Old Agent Ops screenshots are deliberately leaving the live tree,
            # but their approved Media copies can still be recovered from the
            # checked-in evidence without restoring the old folder structure.
            old_path = Path(str(item.get("stored_path") or item.get("original_path") or ""))
            try:
                relative = old_path.relative_to(root).as_posix()
            except ValueError:
                relative = ""
            expected = str(item.get("image_sha256") or "")
            if relative and len(expected) == 64:
                result = subprocess.run(
                    ["git", "show", f"HEAD:{relative}"], cwd=root,
                    check=False, capture_output=True,
                )
                if result.returncode == 0 and hashlib.sha256(result.stdout).hexdigest() == expected:
                    suffix = old_path.suffix.lower() or ".bin"
                    restored = runtime / "recovered" / f"{expected}{suffix}"
                    restored.parent.mkdir(parents=True, exist_ok=True)
                    if not restored.exists():
                        restored.write_bytes(result.stdout)
                    path = restored
        if path is None:
            missing += 1
            continue
        digest = _digest(path)
        managed = _managed(path, root, digest)
        relative = managed.relative_to(root).as_posix()
        content_type = mimetypes.guess_type(managed.name)[0] or "application/octet-stream"
        version = int(old_version) + 1
        with target.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO suite_media_assets(
                    media_asset_id,media_id,storage_ref,content_type,byte_size,
                    content_hash,provenance,receipt_version,supersedes_media_asset_id
                ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (media_id,receipt_version) DO NOTHING
                """,
                (
                    str(stable_uuid("media.asset", media_id, version)), str(media_id), relative,
                    content_type, managed.stat().st_size, digest,
                    json.dumps({
                        "source": "approved-local-media-repair",
                        "replaced_storage_ref": old_storage_ref,
                        "path_exposed_over_http": False,
                    }, sort_keys=True),
                    version, str(old_asset_id),
                ),
            )
            repaired += int(cursor.rowcount == 1)
    target.commit()
    return {"repaired": repaired, "missing": missing}
