#!/usr/bin/env python3
"""Download the physical media files (mp4 videos, orig-quality images) referenced
by fx_recapture post versions in twit.db. URLs die when tweets get deleted;
local files don't.

Files land in /Users/p/Desktop/suite/data/children/x/runtime/media/ as
  <status_id>.video<n>.mp4     <status_id>.image<n>.<ext>
plus quoted-post media as <status_id>.qvideo<n>/.qimage<n>.
Index (sha256, bytes, source url) appended to media-files-index.jsonl.
Idempotent: skips files already on disk. Disk-capped via --max-gb.

  python3 x_media_download.py --limit 5        # smoke batch
  python3 x_media_download.py                  # everything pending
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import time
import urllib.request
from pathlib import Path

DB_PATH = Path("/Users/p/Desktop/suite/data/children/x/runtime/db/twit.db")
MEDIA_DIR = Path("/Users/p/Desktop/suite/data/children/x/runtime/media")
INDEX_PATH = MEDIA_DIR / "media-files-index.jsonl"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"


def image_ext(url: str) -> str:
    base = url.split("?", 1)[0].rsplit(".", 1)
    return base[1].lower() if len(base) == 2 and len(base[1]) <= 4 else "jpg"


def targets_for_post(status: str, raw: dict) -> list[tuple[str, str]]:
    """[(filename, url)] for one post's fx_recapture record."""
    out: list[tuple[str, str]] = []
    def add(items: list, kind: str) -> None:
        for n, item in enumerate((items or []), start=1):
            url = str((item or {}).get("src") or "")
            if not url.startswith("http"):
                continue
            ext = "mp4" if "video" in kind else image_ext(url)
            out.append((f"{status}.{kind}{n}.{ext}", url))
    add(raw.get("videos"), "video")
    add(raw.get("images"), "image")
    quoted = raw.get("quoted_post") or {}
    if isinstance(quoted, dict):
        add(quoted.get("videos"), "qvideo")
        add(quoted.get("images"), "qimage")
    return out


def download(url: str, dest: Path) -> tuple[int, str]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    hasher = hashlib.sha256()
    size = 0
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(request, timeout=120) as response, tmp.open("wb") as fh:
        while True:
            block = response.read(1 << 16)
            if not block:
                break
            fh.write(block)
            hasher.update(block)
            size += len(block)
    tmp.rename(dest)
    return size, hasher.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="max posts this run (0 = all)")
    parser.add_argument("--max-gb", type=float, default=12.0, help="stop after this many GB downloaded")
    parser.add_argument("--videos-only", action="store_true")
    args = parser.parse_args()

    MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT p.status_id, pv.raw_json
        FROM posts p
        JOIN post_versions pv ON pv.post_id = p.id
        WHERE pv.source = 'fx_recapture'
          AND pv.id = (SELECT MAX(id) FROM post_versions
                       WHERE post_id = p.id AND source = 'fx_recapture')
        ORDER BY COALESCE(p.latest_post_timestamp, p.first_seen_at) DESC
        """
    ).fetchall()
    conn.close()

    budget = int(args.max_gb * (1 << 30))
    spent = saved = skipped = failed = posts_touched = 0
    for row in rows:
        try:
            raw = json.loads(row["raw_json"] or "{}")
        except json.JSONDecodeError:
            continue
        targets = targets_for_post(str(row["status_id"]), raw)
        if args.videos_only:
            targets = [t for t in targets if "video" in t[0]]
        if not targets:
            continue
        posts_touched += 1
        if args.limit and posts_touched > args.limit:
            posts_touched -= 1
            break
        for filename, url in targets:
            dest = MEDIA_DIR / filename
            if dest.exists():
                skipped += 1
                continue
            if spent >= budget:
                print(f"[media] BUDGET reached ({args.max_gb} GB) - stopping cleanly", flush=True)
                break
            try:
                size, digest = download(url, dest)
            except Exception as error:  # noqa: BLE001 - CDN 404s expected for dead media
                failed += 1
                print(f"[media] fail {filename}: {str(error)[:120]}", flush=True)
                continue
            spent += size
            saved += 1
            with INDEX_PATH.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"file": filename, "url": url, "bytes": size,
                                     "sha256": digest, "saved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}) + "\n")
            print(f"[media] ok {filename} {size/1e6:.1f}MB", flush=True)
            time.sleep(0.15)
        else:
            continue
        break  # budget break propagates out of post loop
    print(f"[media] posts={posts_touched} saved={saved} skipped={skipped} failed={failed} "
          f"downloaded={spent/1e9:.2f}GB", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
