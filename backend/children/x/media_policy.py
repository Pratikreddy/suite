"""X media retention policy.

Policy:
- keep/download media on the main post;
- keep/download media on the quoted post attached to the main post;
- keep/download media on same-author thread/reply continuations;
- do not keep/download other-author reply media by default.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sqlite3
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[3]
DB_PATH = ROOT / "data" / "children" / "x" / "runtime" / "db" / "twit.db"
MEDIA_DIR = ROOT / "data" / "children" / "x" / "runtime" / "media"
INDEX_PATH = MEDIA_DIR / "media-files-index.jsonl"
DELETE_MANIFEST = ROOT / "proof" / "final" / "x-media-policy-cleanup" / "deleted-media.jsonl"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
NON_MEDIA_FILENAMES = {"media-files-index.jsonl"}

STATUS_RE = re.compile(r"(?:x|twitter)\.com/[^/]+/status/(\d+)")
CANONICAL_RE = re.compile(r"^(?P<status>\d+)\.(?P<prefix>q?(?:image|video))(?P<index>\d+)\.(?P<ext>[^.]+)$")
THREAD_RE = re.compile(r"^thread_(?P<parent>\d+)_(?P<status>\d+)\.(?P<prefix>image|video)(?P<index>\d+)\.(?P<ext>[^.]+)$")
LEGACY_RE = re.compile(r"^(?P<status>\d+)-.+\.(?P<ext>[^.]+)$")
VIDEO_EXTS = {"mp4", "mov", "webm", "m4v"}
IMAGE_EXTS = {"jpg", "jpeg", "png", "webp", "gif"}


@dataclass(frozen=True)
class MediaTarget:
    scope: str
    parent_status_id: str
    owner_status_id: str
    filename: str
    url: str
    media_type: str


@dataclass(frozen=True)
class MediaFile:
    path: Path
    filename: str
    status_id: str
    media_type: str
    shape: str
    bytes: int


def status_id_from_url(url: str) -> str:
    match = STATUS_RE.search(url or "")
    return match.group(1) if match else ""


def image_ext(url: str) -> str:
    base = url.split("?", 1)[0].rsplit(".", 1)
    return base[1].lower() if len(base) == 2 and len(base[1]) <= 4 else "jpg"


def media_type_from_ext(ext: str) -> str:
    ext = ext.lower().lstrip(".")
    if ext in VIDEO_EXTS:
        return "video"
    if ext in IMAGE_EXTS:
        return "image"
    return "other"


def _target_ext(url: str, media_type: str) -> str:
    return "mp4" if media_type == "video" else image_ext(url)


def _media_url(item: Any) -> str:
    if not isinstance(item, dict):
        return ""
    return str(item.get("src") or item.get("url") or "").strip()


def _add_media(
    targets: list[MediaTarget],
    *,
    scope: str,
    parent_status_id: str,
    owner_status_id: str,
    items: Iterable[Any],
    media_type: str,
    prefix: str,
) -> None:
    seen = {target.url for target in targets}
    for index, item in enumerate(items or [], start=1):
        url = _media_url(item)
        if not url.startswith("http") or url in seen:
            continue
        seen.add(url)
        ext = _target_ext(url, media_type)
        if scope == "self_thread":
            filename = f"thread_{parent_status_id}_{owner_status_id}.{prefix}{index}.{ext}"
        else:
            filename = f"{parent_status_id}.{prefix}{index}.{ext}"
        targets.append(
            MediaTarget(
                scope=scope,
                parent_status_id=parent_status_id,
                owner_status_id=owner_status_id,
                filename=filename,
                url=url,
                media_type=media_type,
            )
        )


def targets_for_main_record(status_id: str, raw: dict[str, Any]) -> list[MediaTarget]:
    targets: list[MediaTarget] = []
    _add_media(
        targets,
        scope="main",
        parent_status_id=status_id,
        owner_status_id=status_id,
        items=raw.get("videos") or [],
        media_type="video",
        prefix="video",
    )
    _add_media(
        targets,
        scope="main",
        parent_status_id=status_id,
        owner_status_id=status_id,
        items=raw.get("images") or [],
        media_type="image",
        prefix="image",
    )
    quoted = raw.get("quoted_post") or {}
    if isinstance(quoted, dict):
        quoted_status = status_id_from_url(str(quoted.get("post_url") or "")) or status_id
        _add_media(
            targets,
            scope="quoted",
            parent_status_id=status_id,
            owner_status_id=quoted_status,
            items=quoted.get("videos") or [],
            media_type="video",
            prefix="qvideo",
        )
        _add_media(
            targets,
            scope="quoted",
            parent_status_id=status_id,
            owner_status_id=quoted_status,
            items=quoted.get("images") or [],
            media_type="image",
            prefix="qimage",
        )
    return targets


def targets_for_self_thread_record(parent_status_id: str, comment_status_id: str, raw: dict[str, Any]) -> list[MediaTarget]:
    targets: list[MediaTarget] = []
    _add_media(
        targets,
        scope="self_thread",
        parent_status_id=parent_status_id,
        owner_status_id=comment_status_id,
        items=raw.get("videos") or [],
        media_type="video",
        prefix="video",
    )
    _add_media(
        targets,
        scope="self_thread",
        parent_status_id=parent_status_id,
        owner_status_id=comment_status_id,
        items=raw.get("images") or [],
        media_type="image",
        prefix="image",
    )
    return targets


def iter_latest_main_rows(conn: sqlite3.Connection, status_ids: list[str] | None = None) -> Iterable[sqlite3.Row]:
    params: list[str] = []
    where_status = ""
    if status_ids:
        where_status = f"AND p.status_id IN ({','.join('?' for _ in status_ids)})"
        params.extend(status_ids)
    return conn.execute(
        f"""
        SELECT p.id, p.status_id, p.author_handle, pv.raw_json
        FROM posts p
        JOIN post_versions pv ON pv.post_id = p.id
        WHERE p.status_id IS NOT NULL
          AND p.status_id <> ''
          {where_status}
          AND pv.id = (
            SELECT MAX(id)
            FROM post_versions
            WHERE post_id = p.id
              AND COALESCE(source, '') IN ('fx_recapture', 'vxtwitter_media_backfill', 'archive', 'twit')
          )
        ORDER BY COALESCE(p.latest_post_timestamp, p.first_seen_at) DESC
        """,
        params,
    )


def iter_latest_self_thread_rows(conn: sqlite3.Connection, status_ids: list[str] | None = None) -> Iterable[sqlite3.Row]:
    params: list[str] = []
    where_status = ""
    if status_ids:
        where_status = f"AND p.status_id IN ({','.join('?' for _ in status_ids)})"
        params.extend(status_ids)
    return conn.execute(
        f"""
        SELECT p.status_id AS parent_status_id, c.comment_url, cv.raw_json
        FROM comments c
        JOIN posts p ON p.id = c.parent_post_id
        JOIN comment_versions cv ON cv.comment_id = c.id
        WHERE c.author_handle = p.author_handle
          AND c.author_handle IS NOT NULL
          AND c.author_handle <> ''
          AND p.status_id IS NOT NULL
          AND p.status_id <> ''
          {where_status}
          AND cv.id = (
            SELECT MAX(id)
            FROM comment_versions
            WHERE comment_id = c.id
          )
        """,
        params,
    )


def collect_policy_targets(db_path: Path = DB_PATH, status_ids: list[str] | None = None) -> list[MediaTarget]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    targets: list[MediaTarget] = []
    try:
        for row in iter_latest_main_rows(conn, status_ids=status_ids):
            try:
                raw = json.loads(row["raw_json"] or "{}")
            except json.JSONDecodeError:
                continue
            targets.extend(targets_for_main_record(str(row["status_id"]), raw))
        for row in iter_latest_self_thread_rows(conn, status_ids=status_ids):
            try:
                raw = json.loads(row["raw_json"] or "{}")
            except json.JSONDecodeError:
                continue
            comment_status = status_id_from_url(str(row["comment_url"] or ""))
            if not comment_status:
                continue
            targets.extend(targets_for_self_thread_record(str(row["parent_status_id"]), comment_status, raw))
    finally:
        conn.close()
    # Stable de-dupe by filename/url so reruns cannot inflate counts.
    out: list[MediaTarget] = []
    seen: set[tuple[str, str]] = set()
    for target in targets:
        key = (target.filename, target.url)
        if key in seen:
            continue
        seen.add(key)
        out.append(target)
    return out


def classify_media_file(path: Path) -> MediaFile:
    name = path.name
    status_id = ""
    shape = "other"
    media_type = media_type_from_ext(path.suffix)
    if match := CANONICAL_RE.match(name):
        status_id = match.group("status")
        shape = "canonical"
        prefix = match.group("prefix")
        media_type = "video" if "video" in prefix else "image"
    elif match := THREAD_RE.match(name):
        status_id = match.group("status")
        shape = "thread"
        prefix = match.group("prefix")
        media_type = "video" if "video" in prefix else "image"
    elif match := LEGACY_RE.match(name):
        status_id = match.group("status")
        shape = "legacy"
    return MediaFile(path=path, filename=name, status_id=status_id, media_type=media_type, shape=shape, bytes=path.stat().st_size)


def scan_media_files(media_dir: Path = MEDIA_DIR) -> list[MediaFile]:
    if not media_dir.exists():
        return []
    return [classify_media_file(path) for path in sorted(media_dir.iterdir()) if path.is_file()]


def cleanup_candidates(media_files: list[MediaFile], targets: list[MediaTarget]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    allowed_statuses = {target.parent_status_id for target in targets} | {target.owner_status_id for target in targets}
    target_filenames = {target.filename for target in targets}
    target_count_by_status_type: dict[tuple[str, str], int] = {}
    canonical_count_by_status_type: dict[tuple[str, str], int] = {}
    for target in targets:
        target_count_by_status_type[(target.parent_status_id, target.media_type)] = target_count_by_status_type.get((target.parent_status_id, target.media_type), 0) + 1
    for media_file in media_files:
        if media_file.shape in {"canonical", "thread"}:
            canonical_count_by_status_type[(media_file.status_id, media_file.media_type)] = canonical_count_by_status_type.get((media_file.status_id, media_file.media_type), 0) + 1

    candidates: list[dict[str, Any]] = []
    for media_file in media_files:
        if media_file.filename in NON_MEDIA_FILENAMES:
            continue
        reason = ""
        if media_file.shape == "other":
            reason = "unmanaged_non_media_index_or_unknown_shape"
        elif media_file.status_id and media_file.status_id not in allowed_statuses:
            reason = "outside_main_quote_self_thread_policy"
        elif media_file.shape == "legacy":
            target_count = target_count_by_status_type.get((media_file.status_id, media_file.media_type), 0)
            canonical_count = canonical_count_by_status_type.get((media_file.status_id, media_file.media_type), 0)
            if target_count and canonical_count >= target_count:
                reason = "legacy_duplicate_covered_by_canonical_files"
        elif media_file.shape in {"canonical", "thread"} and media_file.filename not in target_filenames:
            reason = "canonical_file_not_in_current_policy_targets"
        if reason:
            candidates.append(
                {
                    "path": str(media_file.path),
                    "filename": media_file.filename,
                    "status_id": media_file.status_id,
                    "media_type": media_file.media_type,
                    "shape": media_file.shape,
                    "bytes": media_file.bytes,
                    "reason": reason,
                }
            )

    summary = {
        "media_files": len(media_files),
        "policy_targets": len(targets),
        "candidate_files": len(candidates),
        "candidate_bytes": sum(int(c["bytes"]) for c in candidates),
        "candidate_gb": round(sum(int(c["bytes"]) for c in candidates) / 1_000_000_000, 6),
    }
    return candidates, summary


def download(url: str, dest: Path) -> tuple[int, str]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    hasher = hashlib.sha256()
    size = 0
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(request, timeout=120) as response, tmp.open("wb") as handle:
        while True:
            block = response.read(1 << 16)
            if not block:
                break
            handle.write(block)
            hasher.update(block)
            size += len(block)
    tmp.rename(dest)
    return size, hasher.hexdigest()


def write_index_row(target: MediaTarget, size: int, digest: str) -> None:
    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    with INDEX_PATH.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "file": target.filename,
                    "url": target.url,
                    "bytes": size,
                    "sha256": digest,
                    "scope": target.scope,
                    "parent_status_id": target.parent_status_id,
                    "owner_status_id": target.owner_status_id,
                    "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "policy": "main_quote_self_thread_only",
                },
                sort_keys=True,
            )
            + "\n"
        )


def run_download(*, limit: int, max_gb: float, status_ids: list[str], videos_only: bool = False) -> dict[str, Any]:
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    targets = collect_policy_targets(status_ids=status_ids or None)
    if videos_only:
        targets = [target for target in targets if target.media_type == "video"]
    budget = int(max_gb * (1 << 30))
    spent = saved = skipped = failed = 0
    touched = 0
    for target in targets:
        if limit and touched >= limit:
            break
        dest = MEDIA_DIR / target.filename
        if dest.exists():
            skipped += 1
            continue
        touched += 1
        if spent >= budget:
            break
        try:
            size, digest = download(target.url, dest)
        except Exception as error:  # noqa: BLE001 - CDN 404s are expected
            failed += 1
            print(f"[media] fail {target.filename}: {str(error)[:120]}", flush=True)
            continue
        spent += size
        saved += 1
        write_index_row(target, size, digest)
        print(f"[media] ok {target.scope} {target.filename} {size/1e6:.1f}MB", flush=True)
        time.sleep(0.15)
    result = {
        "policy": "main_quote_self_thread_only",
        "targets": len(targets),
        "saved": saved,
        "skipped": skipped,
        "failed": failed,
        "downloaded_gb": round(spent / 1_000_000_000, 6),
    }
    print(
        f"[media] policy={result['policy']} targets={result['targets']} saved={saved} "
        f"skipped={skipped} failed={failed} downloaded={result['downloaded_gb']:.6f}GB",
        flush=True,
    )
    return result


def run_cleanup(*, apply: bool, manifest_path: Path = DELETE_MANIFEST) -> dict[str, Any]:
    targets = collect_policy_targets()
    media_files = scan_media_files()
    candidates, summary = cleanup_candidates(media_files, targets)
    if apply:
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        with manifest_path.open("a", encoding="utf-8") as manifest:
            for candidate in candidates:
                path = Path(candidate["path"])
                if not path.exists():
                    continue
                record = dict(candidate)
                record["deleted_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                manifest.write(json.dumps(record, sort_keys=True) + "\n")
                path.unlink()
    return {
        "applied": apply,
        "manifest_path": str(manifest_path) if apply else "",
        **summary,
        "reasons": {
            reason: sum(1 for c in candidates if c["reason"] == reason)
            for reason in sorted({str(c["reason"]) for c in candidates})
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply/report X media main+quote+self-thread policy")
    sub = parser.add_subparsers(dest="command", required=True)
    report = sub.add_parser("report")
    report.add_argument("--json", action="store_true")
    cleanup = sub.add_parser("cleanup")
    cleanup.add_argument("--apply", action="store_true")
    cleanup.add_argument("--manifest", default=str(DELETE_MANIFEST))
    download_cmd = sub.add_parser("download")
    download_cmd.add_argument("--limit", type=int, default=0)
    download_cmd.add_argument("--max-gb", type=float, default=12.0)
    download_cmd.add_argument("--status-ids", default="")
    download_cmd.add_argument("--videos-only", action="store_true")
    args = parser.parse_args(argv)

    if args.command == "report":
        targets = collect_policy_targets()
        candidates, summary = cleanup_candidates(scan_media_files(), targets)
        payload = {**summary, "reasons": dict(sorted((reason, sum(1 for c in candidates if c["reason"] == reason)) for reason in {str(c["reason"]) for c in candidates}))}
        if args.json:
            print(json.dumps(payload, indent=2, sort_keys=True))
        else:
            print(payload)
        return 0
    if args.command == "cleanup":
        payload = run_cleanup(apply=bool(args.apply), manifest_path=Path(args.manifest))
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 0
    if args.command == "download":
        status_ids = [part.strip() for part in args.status_ids.split(",") if part.strip()]
        run_download(limit=args.limit, max_gb=args.max_gb, status_ids=status_ids, videos_only=args.videos_only)
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
