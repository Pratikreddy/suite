"""One-time import of the official X data-export archive.

The archive ("Download an archive of your data" on X) contains what the
scraper can never recover for old posts: `data/tweets*.js` with full text,
exact timestamps, stats and media entities, and `data/tweets_media/` with the
ORIGINAL-quality image/video files keyed by tweet id.

This importer:
  1. parses every tweets*.js part into normal twit post records
     (`source="archive_import"`) and upserts them — the same path scraped
     posts take, so the suite x sync and palimpsest spine pick them up with
     zero special-casing;
  2. copies the archive's local media files into the suite X media root using
     the exact `{status_id}-{sha256(src_url)[:24]}{suffix}` naming the sync
     layer expects, so every image/video ref resolves to an original-quality
     local file without a single network fetch.

Idempotent: re-running upserts the same version hashes and skips existing
media files.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .db import TwitDB
from .utils import status_id as status_id_of, utc_now

# Must stay byte-identical to backend/sync/manager.py short_hash()
def _suite_short_hash(value: Any) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()[:24]


DEFAULT_MEDIA_ROOT = Path(__file__).resolve().parents[7] / "data" / "children" / "x" / "runtime" / "media"
TWEETS_JS_RE = re.compile(r"^tweets?(-part\d+)?\.js$")
JS_PREFIX_RE = re.compile(r"^window\.YTD\.[A-Za-z0-9_]+\.part\d+\s*=\s*")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm"}


def _twitter_date_to_iso(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.strptime(value.strip(), "%a %b %d %H:%M:%S %z %Y")
        return parsed.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


class _ArchiveReader:
    """Uniform file access over a zip or an extracted archive directory."""

    def __init__(self, archive_path: Path) -> None:
        self.path = archive_path
        self.zip = zipfile.ZipFile(archive_path) if archive_path.is_file() else None
        if self.zip:
            self._names = self.zip.namelist()
        else:
            self._names = [str(p.relative_to(archive_path)) for p in archive_path.rglob("*") if p.is_file()]
        # archives sometimes nest everything under a single top folder
        self._prefix = ""
        if not any(n.startswith("data/") for n in self._names):
            for name in self._names:
                if "/data/tweets" in name or name.endswith("/data/account.js"):
                    self._prefix = name.split("data/")[0]
                    break

    def names(self) -> list[str]:
        return self._names

    def read_bytes(self, rel: str) -> bytes:
        rel = self._prefix + rel
        if self.zip:
            return self.zip.read(rel)
        return (self.path / rel).read_bytes()

    def exists(self, rel: str) -> bool:
        rel = self._prefix + rel
        return rel in {n for n in self._names} if self.zip else (self.path / rel).exists()

    def copy_to(self, rel: str, target: Path) -> int:
        rel_full = self._prefix + rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if self.zip:
            with self.zip.open(rel_full) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
        else:
            shutil.copyfile(self.path / rel_full, target)
        return target.stat().st_size

    def media_files_for(self, tweet_id: str) -> list[str]:
        prefix = f"data/tweets_media/{tweet_id}-"
        full_prefix = self._prefix + prefix
        return [n[len(self._prefix):] for n in self._names if n.startswith(full_prefix)]


def _parse_js_payload(raw: bytes) -> list[dict[str, Any]]:
    text = raw.decode("utf-8", errors="replace").strip()
    text = JS_PREFIX_RE.sub("", text).rstrip(";").strip()
    payload = json.loads(text)
    return payload if isinstance(payload, list) else []


def _account_handle(reader: _ArchiveReader) -> str:
    try:
        payload = _parse_js_payload(reader.read_bytes("data/account.js"))
        account = payload[0].get("account", {}) if payload else {}
        username = str(account.get("username") or "").strip()
        return username
    except Exception:
        return ""


def _best_video_variant(video_info: dict[str, Any]) -> dict[str, Any] | None:
    variants = [v for v in (video_info.get("variants") or []) if isinstance(v, dict) and str(v.get("content_type")) == "video/mp4"]
    if not variants:
        return None
    return max(variants, key=lambda v: int(v.get("bitrate") or 0))


def _record_from_archive_tweet(tweet: dict[str, Any], handle: str) -> dict[str, Any] | None:
    tweet_id = str(tweet.get("id_str") or tweet.get("id") or "").strip()
    if not tweet_id:
        return None
    post_url = f"https://x.com/{handle or 'i'}/status/{tweet_id}"
    text = str(tweet.get("full_text") or tweet.get("text") or "")
    entities = tweet.get("entities") or {}
    extended = tweet.get("extended_entities") or {}
    media_items = extended.get("media") or entities.get("media") or []

    links = []
    for url in entities.get("urls") or []:
        if isinstance(url, dict) and url.get("expanded_url"):
            links.append({"url": str(url["expanded_url"]), "text": str(url.get("display_url") or url["expanded_url"]), "source": "archive_entities"})

    images: list[dict[str, str]] = []
    videos: list[dict[str, str]] = []
    for media in media_items:
        if not isinstance(media, dict):
            continue
        media_url = str(media.get("media_url_https") or media.get("media_url") or "").strip()
        media_type = str(media.get("type") or "photo")
        if media_type == "photo" and media_url:
            images.append({"src": media_url, "alt": str(media.get("ext_alt_text") or ""), "source": "archive"})
        elif media_type in {"video", "animated_gif"}:
            variant = _best_video_variant(media.get("video_info") or {})
            videos.append({
                "src": str((variant or {}).get("url") or ""),
                "poster": media_url,
                "aria_label": media_type,
                "duration_millis": str((media.get("video_info") or {}).get("duration_millis") or ""),
                "source": "archive",
            })

    return {
        "source": "archive_import",
        "post_url": post_url,
        "text": text,
        "author_handle": f"@{handle}" if handle else None,
        "author_name": None,
        "timestamp": _twitter_date_to_iso(tweet.get("created_at")),
        "stats": {
            "likes": tweet.get("favorite_count"),
            "retweets": tweet.get("retweet_count"),
            "lang": tweet.get("lang"),
            "in_reply_to_status_id": tweet.get("in_reply_to_status_id_str"),
            "in_reply_to_handle": tweet.get("in_reply_to_screen_name"),
        },
        "links": links,
        "images": images,
        "videos": videos,
        "archive": {"tweet_id": tweet_id},
        "captured_at": utc_now(),
    }


def _copy_archive_media(reader: _ArchiveReader, record: dict[str, Any], media_root: Path) -> dict[str, int]:
    """Place archive media files exactly where the suite sync expects downloads."""
    counts = {"images_copied": 0, "videos_copied": 0, "media_skipped_existing": 0, "media_unmatched": 0}
    tweet_id = record["archive"]["tweet_id"]
    sid = status_id_of(record["post_url"]) or tweet_id
    archive_files = reader.media_files_for(tweet_id)
    archive_images = [f for f in archive_files if Path(f).suffix.lower() in IMAGE_SUFFIXES]
    archive_videos = [f for f in archive_files if Path(f).suffix.lower() in VIDEO_SUFFIXES]

    def place(src_url: str, candidates: list[str], kind: str) -> None:
        if not src_url or not candidates:
            if src_url and not candidates:
                counts["media_unmatched"] += 1
            return
        # match archive file by the media filename embedded in the URL when possible
        url_name = Path(src_url.split("?")[0]).name
        chosen = next((c for c in candidates if url_name and url_name.split(".")[0] in c), candidates[0])
        suffix = Path(chosen).suffix.lower()
        if kind == "image" and suffix not in IMAGE_SUFFIXES:
            suffix = ".jpg"
        if kind == "video" and suffix not in VIDEO_SUFFIXES:
            suffix = ".mp4"
        target = media_root / f"{sid}-{_suite_short_hash(src_url)}{suffix}"
        if target.exists():
            counts["media_skipped_existing"] += 1
            return
        reader.copy_to(chosen, target)
        counts["images_copied" if kind == "image" else "videos_copied"] += 1
        candidates.remove(chosen)

    for image in record.get("images") or []:
        place(str(image.get("src") or ""), archive_images, "image")
    for video in record.get("videos") or []:
        place(str(video.get("src") or ""), archive_videos, "video")
        # poster images also get downloaded by the sync; pre-place if archived
        place(str(video.get("poster") or ""), archive_images, "image")
    return counts


def import_archive(db: TwitDB, archive_path: Path, media_root: Path | None = None, copy_media: bool = True) -> dict[str, Any]:
    if not archive_path.exists():
        raise FileNotFoundError(f"archive not found: {archive_path}")
    media_root = media_root or DEFAULT_MEDIA_ROOT
    reader = _ArchiveReader(archive_path)
    handle = _account_handle(reader)

    tweet_parts = sorted(
        n for n in reader.names()
        if n.startswith(reader._prefix + "data/") and TWEETS_JS_RE.match(Path(n).name or "")
    )
    tweet_parts = [n[len(reader._prefix):] for n in tweet_parts]
    if not tweet_parts:
        raise RuntimeError("no data/tweets*.js found in archive — is this an official X data export?")

    db.init()
    run_id = db.create_run("twit-archive-import", metadata={"archive": str(archive_path), "handle": handle, "parts": tweet_parts})
    totals: dict[str, Any] = {
        "tweets_seen": 0, "posts_inserted": 0, "posts_updated": 0,
        "images_copied": 0, "videos_copied": 0, "media_skipped_existing": 0, "media_unmatched": 0,
        "failed": 0,
    }
    try:
        for part in tweet_parts:
            for wrapper in _parse_js_payload(reader.read_bytes(part)):
                tweet = wrapper.get("tweet") if isinstance(wrapper, dict) else None
                if not isinstance(tweet, dict):
                    continue
                totals["tweets_seen"] += 1
                try:
                    record = _record_from_archive_tweet(tweet, handle)
                    if not record:
                        continue
                    post_id, inserted = db.upsert_post(record)
                    totals["posts_inserted" if inserted else "posts_updated"] += 1
                    db.rebuild_thread_chunk(post_id)
                    if copy_media:
                        for key, value in _copy_archive_media(reader, record, media_root).items():
                            totals[key] += value
                except Exception as error:
                    totals["failed"] += 1
                    db.add_event(run_id, "archive_tweet_failed", str(error), level="error", metadata={"tweet_id": tweet.get("id_str")})
                if totals["tweets_seen"] % 500 == 0:
                    db.update_run(run_id, stage="importing", completed_items=totals["tweets_seen"])
        status = "completed" if totals["failed"] == 0 else "completed_with_errors"
    except Exception as error:
        status = "failed"
        totals["error"] = str(error)
    db.update_run(run_id, status=status, stage="done", completed_items=totals["tweets_seen"], failed_items=totals["failed"], message="archive import complete")
    return {"run_id": run_id, "status": status, "handle": handle, "parts": tweet_parts, "media_root": str(media_root), **totals}
