#!/usr/bin/env python3
"""One-time X recapture over plain HTTP (fxtwitter/vxtwitter). No browser.

Re-visits stored posts and writes a new, richer post_version per post:
orig-quality image URLs, direct video mp4 URLs, full quoted-post structure,
stats incl. views/bookmarks/quotes, resolved t.co links, community notes,
repost attribution. Replies are NOT fetched on this path; existing reply
rows in the DB are untouched.

Standalone: lives in agent-ops/onetime, imports the twit package read-only.

Usage:
  python3 x_recapture_lite.py --limit 5            # smoke batch
  python3 x_recapture_lite.py                      # full pending run
  python3 x_recapture_lite.py --status-ids 123,456 # specific posts
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TWIT_SRC = Path("/Users/p/Desktop/main/twit/backend/src")  # real project; was a deleted vendored copy
sys.path.insert(0, str(TWIT_SRC))

from twit.db import TwitDB  # noqa: E402
from twit.utils import canonical_status_url, utc_now  # noqa: E402

DB_PATH = Path("/Users/p/Desktop/suite/data/children/x/runtime/db/twit.db")
STATE_DIR = Path(__file__).resolve().parent / "state"
SOURCE = "fx_recapture"
CAMPAIGN = "2026-07-04-lite"
CAMPAIGN_START = "2026-07-04"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"
MAX_CONSECUTIVE_FAILURES = 8  # kill switch: service/network trouble, not post trouble


class ServiceDown(RuntimeError):
    """Raised when the kill switch trips."""


def http_get_json(url: str, timeout: int = 20) -> tuple[int, Any]:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", errors="replace")
            status = response.status
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors="replace") if error.fp else ""
        status = error.code
    try:
        return status, json.loads(body)
    except json.JSONDecodeError:
        return status, None


def fetch_tweet(handle: str, status: str) -> tuple[str, Any]:
    """Returns (state, payload). state: ok | unavailable | error."""
    fx_url = f"https://api.fxtwitter.com/{handle}/status/{status}"
    for attempt, delay in enumerate((0, 5, 15, 45)):
        if delay:
            time.sleep(delay)
        try:
            code, payload = http_get_json(fx_url)
        except Exception as error:  # noqa: BLE001 - network layer, retried
            if attempt == 3:
                return "error", f"fxtwitter network: {error}"
            continue
        if code == 200 and isinstance(payload, dict) and payload.get("tweet"):
            return "ok", payload["tweet"]
        if code == 404:
            break  # confirm with vxtwitter before declaring unavailable
        if code in (401, 403):
            return "error", f"fxtwitter {code} (protected/NSFW-gated?)"
        if attempt == 3:
            return "error", f"fxtwitter HTTP {code}"
    # fxtwitter said 404 -> second opinion from vxtwitter
    vx_url = f"https://api.vxtwitter.com/{handle}/status/{status}"
    try:
        code, payload = http_get_json(vx_url)
    except Exception as error:  # noqa: BLE001
        return "error", f"vxtwitter network: {error}"
    if code == 200 and isinstance(payload, dict) and payload.get("tweetID"):
        return "ok", vx_to_fx_shape(payload)
    return "unavailable", "404 from both fxtwitter and vxtwitter"


def vx_to_fx_shape(vx: dict[str, Any]) -> dict[str, Any]:
    """Minimal adapter so the record builder only has to know one shape."""
    media_all = []
    for item in vx.get("media_extended") or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "").lower()
        entry = {
            "type": "photo" if kind in {"image", "photo"} else ("gif" if "gif" in kind else "video"),
            "url": item.get("url") or "",
            "thumbnail_url": item.get("thumbnail_url") or "",
            "width": (item.get("size") or {}).get("width"),
            "height": (item.get("size") or {}).get("height"),
            "altText": item.get("altText") or "",
            "duration": (item.get("duration_millis") or 0) / 1000.0,
        }
        media_all.append(entry)
    return {
        "id": str(vx.get("tweetID") or ""),
        "url": vx.get("tweetURL") or "",
        "text": vx.get("text") or "",
        "author": {"screen_name": vx.get("user_screen_name") or "", "name": vx.get("user_name") or ""},
        "replies": vx.get("replies"),
        "retweets": vx.get("retweets"),
        "likes": vx.get("likes"),
        "created_timestamp": vx.get("date_epoch"),
        "lang": vx.get("lang"),
        "media": {"all": media_all},
        "_vx_fallback": True,
    }


def orig_image_url(url: str) -> str:
    if "pbs.twimg.com/media/" in url and "name=" not in url:
        return url + ("&name=orig" if "?" in url else "?name=orig")
    return url


def media_lists(tweet: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    images: list[dict[str, Any]] = []
    videos: list[dict[str, Any]] = []
    media = tweet.get("media") or {}
    for item in media.get("all") or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("type") or "")
        if kind == "photo":
            images.append({
                "src": orig_image_url(str(item.get("url") or "")),
                "alt": str(item.get("altText") or ""),
                "width": item.get("width"),
                "height": item.get("height"),
                "source": "fxtwitter",
            })
        elif kind in {"video", "gif"}:
            videos.append({
                "src": str(item.get("url") or ""),
                "poster": str(item.get("thumbnail_url") or ""),
                "aria_label": kind,
                "width": item.get("width"),
                "height": item.get("height"),
                "duration_seconds": item.get("duration"),
                "source": "fxtwitter",
            })
    return images, videos


def facet_links(tweet: dict[str, Any]) -> list[dict[str, Any]]:
    links: list[dict[str, Any]] = []
    raw = tweet.get("raw_text") or {}
    for facet in raw.get("facets") or []:
        if not isinstance(facet, dict) or facet.get("type") != "url":
            continue
        url = str(facet.get("replacement") or "").strip()
        if url:
            links.append({"url": url, "text": str(facet.get("display") or url), "source": "fxtwitter_facet"})
    return links


def build_record(tweet: dict[str, Any], stored_post_url: str) -> dict[str, Any]:
    created = tweet.get("created_timestamp")
    timestamp = (
        datetime.fromtimestamp(int(created), tz=timezone.utc).isoformat()
        if isinstance(created, (int, float)) and created
        else None
    )
    stats: dict[str, Any] = {}
    for key in ("replies", "retweets", "likes", "bookmarks", "quotes", "views"):
        value = tweet.get(key)
        if isinstance(value, (int, float)):
            stats[key] = int(value)
    if tweet.get("lang"):
        stats["lang"] = tweet["lang"]

    images, videos = media_lists(tweet)
    links = facet_links(tweet)

    quoted = None
    quote = tweet.get("quote")
    if isinstance(quote, dict):
        q_images, q_videos = media_lists(quote)
        q_author = quote.get("author") or {}
        q_handle = str(q_author.get("screen_name") or "").strip()
        quoted = {
            "post_url": canonical_status_url(str(quote.get("url") or "")) or None,
            "author_handle": f"@{q_handle}" if q_handle else None,
            "author_name": q_author.get("name"),
            "text": str(quote.get("text") or ""),
            "images": q_images,
            "videos": q_videos,
            "stats": {k: quote.get(k) for k in ("replies", "retweets", "likes", "views") if isinstance(quote.get(k), (int, float))},
        }
        if quoted["post_url"]:
            links.append({"url": quoted["post_url"], "text": "quoted post", "source": "fxtwitter_quote"})

    author = tweet.get("author") or {}
    handle = str(author.get("screen_name") or "").strip()
    reposted_by = tweet.get("reposted_by")
    social_context = ""
    if isinstance(reposted_by, dict) and reposted_by.get("screen_name"):
        social_context = f"{reposted_by.get('name') or reposted_by['screen_name']} reposted"

    note = tweet.get("community_note")
    record = {
        "source": SOURCE,
        "campaign": CAMPAIGN,
        "post_url": stored_post_url,
        "text": str(tweet.get("text") or ""),
        "author_handle": f"@{handle}" if handle else None,
        "author_name": author.get("name"),
        "timestamp": timestamp,
        "stats": stats,
        "social_context": social_context,
        "quoted_post": quoted,
        "links": links,
        "images": images,
        "videos": videos,
        "captured_at": utc_now(),
        "fxtwitter": tweet,
    }
    if isinstance(note, dict) and note.get("text"):
        record["community_note"] = note["text"]
    if tweet.get("replying_to"):
        record["replying_to"] = tweet.get("replying_to")
        record["replying_to_status"] = tweet.get("replying_to_status")
    return record


def load_state(path: Path) -> dict[str, Any]:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"done": {}, "unavailable": {}, "failed": {}}


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8")


def pending_posts(db: TwitDB, state: dict[str, Any]) -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT p.id, p.post_url, p.status_id
            FROM posts p
            WHERE p.id NOT IN (
              SELECT DISTINCT post_id FROM post_versions
              WHERE source = ? AND observed_at >= ?
            )
            ORDER BY COALESCE(p.latest_post_timestamp, p.first_seen_at) DESC, p.id DESC
            """,
            (SOURCE, CAMPAIGN_START),
        ).fetchall()
    skip = set(state["unavailable"]) | set(state["done"])
    return [dict(row) for row in rows if str(row["status_id"]) not in skip]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=0, help="max posts this invocation (0 = all pending)")
    parser.add_argument("--sleep", type=float, default=1.2, help="base seconds between requests")
    parser.add_argument("--status-ids", default="", help="comma-separated status ids to force")
    parser.add_argument("--dry-run", action="store_true", help="fetch + build records, no DB writes")
    args = parser.parse_args()

    db = TwitDB(DB_PATH)
    db.init()
    state_path = STATE_DIR / f"{CAMPAIGN}.json"
    state = load_state(state_path)

    if args.status_ids:
        wanted = {s.strip() for s in args.status_ids.split(",") if s.strip()}
        with db.connect() as conn:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, post_url, status_id FROM posts WHERE status_id IN (%s)"
                % ",".join("?" * len(wanted)), sorted(wanted)).fetchall()]
    else:
        rows = pending_posts(db, state)
    if args.limit:
        rows = rows[: args.limit]
    total = len(rows)
    print(f"[lite] campaign={CAMPAIGN} pending_this_run={total} dry_run={args.dry_run}", flush=True)
    if not total:
        return 0

    run_id = None
    if not args.dry_run:
        run_id = db.create_run("twit-recapture-lite", total_items=total,
                               metadata={"campaign": CAMPAIGN, "transport": "http", "browser": "none"})

    done = unavailable = failed = new_versions = quotes = 0
    consecutive_failures = 0
    started = time.perf_counter()
    try:
        for index, row in enumerate(rows, start=1):
            status = str(row["status_id"] or "")
            stored_url = canonical_status_url(str(row["post_url"]))
            handle = stored_url.split("/")[3] if "/status/" in stored_url else "i"
            if not status:
                failed += 1
                continue
            outcome, payload = fetch_tweet(handle, status)
            if outcome == "ok":
                consecutive_failures = 0
                record = build_record(payload, stored_url)
                if args.dry_run:
                    print(f"[{index}/{total}] DRY ok {status} imgs={len(record['images'])} "
                          f"vids={len(record['videos'])} quote={bool(record['quoted_post'])}", flush=True)
                else:
                    before = (db.get_post_by_url(stored_url) or {}).get("latest_version_hash")
                    post_id, _ = db.upsert_post(record)
                    db.rebuild_thread_chunk(post_id)
                    after = (db.get_post_by_url(stored_url) or {}).get("latest_version_hash")
                    if after != before:
                        new_versions += 1
                    state["done"][status] = utc_now()
                    done += 1
                    if record["quoted_post"]:
                        quotes += 1
                    print(f"[{index}/{total}] ok {status} imgs={len(record['images'])} "
                          f"vids={len(record['videos'])} quote={bool(record['quoted_post'])} "
                          f"new_version={after != before}", flush=True)
            elif outcome == "unavailable":
                consecutive_failures = 0
                unavailable += 1
                state["unavailable"][status] = utc_now()
                if run_id:
                    db.add_event(run_id, "post_unavailable", str(payload), metadata={"status_id": status})
                print(f"[{index}/{total}] unavailable {status}", flush=True)
            else:
                failed += 1
                consecutive_failures += 1
                state["failed"][status] = str(payload)[:200]
                if run_id:
                    db.add_event(run_id, "post_failed", str(payload)[:300], level="error",
                                 metadata={"status_id": status})
                print(f"[{index}/{total}] FAIL {status} {payload}", flush=True)
                if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                    raise ServiceDown(f"{consecutive_failures} consecutive failures - aborting run, not the corpus")
            if run_id and (index % 20 == 0 or index == total):
                db.update_run(run_id, stage="recapture-lite", completed_items=done,
                              failed_items=failed, current_item=stored_url)
            if not args.dry_run and index % 20 == 0:
                save_state(state_path, state)
            time.sleep(args.sleep + random.uniform(0, 0.4))
    except ServiceDown as error:
        if run_id:
            db.update_run(run_id, status="stopped", stage="aborted", completed_items=done,
                          failed_items=failed, message=str(error))
        save_state(state_path, state)
        print(f"[lite] ABORT: {error}", flush=True)
        return 2
    except KeyboardInterrupt:
        if run_id:
            db.update_run(run_id, status="stopped", stage="interrupted", completed_items=done,
                          failed_items=failed, message="keyboard interrupt")
        save_state(state_path, state)
        return 130

    elapsed = time.perf_counter() - started
    if not args.dry_run:
        save_state(state_path, state)
        if run_id:
            db.update_run(run_id, status="completed", stage="done", completed_items=done,
                          failed_items=failed,
                          message=f"lite recapture: {done} ok, {unavailable} unavailable, {failed} failed")
    print(f"[lite] done={done} new_versions={new_versions} quotes={quotes} "
          f"unavailable={unavailable} failed={failed} "
          f"elapsed={elapsed:.1f}s avg={elapsed / max(1, done + unavailable + failed):.2f}s/post", flush=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
