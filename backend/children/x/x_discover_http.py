#!/usr/bin/env python3
"""Discover fresh X timeline posts over HTTP, then materialize them in twit.db.

Uses the saved logged-in Chrome profile only as a cookie source. It does not
open Chrome or use CDP. The default target is the local profile timeline, where
reposts are represented as the original tweet plus the repost timeline id.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TWIT_SRC = Path("/Users/p/Desktop/main/twit/backend/src")  # real project; was a deleted vendored copy
sys.path.insert(0, str(TWIT_SRC))

from twit.db import TwitDB  # noqa: E402
from twit.utils import canonical_status_url, utc_now  # noqa: E402

import x_recapture_lite as lite  # noqa: E402

DB_PATH = Path("/Users/p/Desktop/suite/data/children/x/runtime/db/twit.db")
CHROME_PROFILE = Path.home() / "x_logged_browser_profile"
PROFILE_URL = "https://x.com/pratikredy"
PROFILE_USER_ID = "1388928395371712512"
SOURCE = "x_http_discovery"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/126 Safari/537.36"
USER_TWEETS_QID = "hr4gzZONlq23okjU8fIe_A"


def _http_text(url: str, headers: dict[str, str] | None = None, data: bytes | None = None, timeout: int = 20) -> str:
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read().decode("utf-8", errors="replace")


def _chrome_safe_storage_key() -> bytes:
    secret = subprocess.check_output(
        ["security", "find-generic-password", "-w", "-s", "Chrome Safe Storage"],
        text=True,
        stderr=subprocess.DEVNULL,
    ).strip()
    return hashlib.pbkdf2_hmac("sha1", secret.encode(), b"saltysalt", 1003, 16)


def _decrypt_chrome_cookie(host_key: str, encrypted_value: bytes, key: bytes) -> str:
    if not encrypted_value.startswith(b"v10"):
        return encrypted_value.decode("utf-8", errors="replace")
    proc = subprocess.run(
        ["openssl", "enc", "-aes-128-cbc", "-d", "-K", key.hex(), "-iv", (b" " * 16).hex()],
        input=encrypted_value[3:],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError("Chrome cookie decrypt failed")
    value = proc.stdout
    host_hash = hashlib.sha256(host_key.encode()).digest()
    if value.startswith(host_hash):
        value = value[len(host_hash):]
    return value.decode("utf-8", errors="replace")


def chrome_x_cookies(profile: Path) -> dict[str, str]:
    cookie_db = profile / "Default" / "Cookies"
    if not cookie_db.exists():
        raise FileNotFoundError(f"Chrome cookie DB not found: {cookie_db}")
    wanted = ("auth_token", "ct0", "twid", "guest_id", "personalization_id", "kdt")
    key = _chrome_safe_storage_key()
    cookies: dict[str, str] = {}
    with sqlite3.connect(f"file:{cookie_db}?mode=ro", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        for name in wanted:
            row = conn.execute(
                """
                SELECT host_key, value, encrypted_value
                FROM cookies
                WHERE host_key IN ('.x.com', 'x.com') AND name = ?
                ORDER BY CASE host_key WHEN '.x.com' THEN 0 ELSE 1 END
                LIMIT 1
                """,
                (name,),
            ).fetchone()
            if row is None:
                continue
            value = str(row["value"] or "")
            if not value:
                value = _decrypt_chrome_cookie(str(row["host_key"]), bytes(row["encrypted_value"]), key)
            if value:
                cookies[name] = value
    if not cookies.get("auth_token") or not cookies.get("ct0"):
        raise RuntimeError("X auth cookies missing from saved Chrome profile")
    return cookies


def current_bearer_and_metadata() -> tuple[str, dict[str, bool], dict[str, bool]]:
    html = _http_text("https://x.com/")
    match = re.search(r"https://abs\.twimg\.com/responsive-web/client-web/main\.[^\"\\]+\.js", html)
    if not match:
        raise RuntimeError("Could not find X main bundle")
    js = _http_text(match.group(0))
    bearer_match = re.search(r"Bearer ([A-Za-z0-9%_-]+)", js)
    if not bearer_match:
        raise RuntimeError("Could not find X bearer token")
    op_match = re.search(r'operationName:"UserTweets".*?featureSwitches:\[(.*?)\].*?fieldToggles:\[(.*?)\]', js)
    if not op_match:
        raise RuntimeError("Could not find UserTweets metadata")
    features = {item: True for item in op_match.group(1).replace('"', "").split(",") if item}
    field_toggles = {item: False for item in op_match.group(2).replace('"', "").split(",") if item}
    features.update({
        "verified_phone_label_enabled": False,
        "responsive_web_graphql_skip_user_profile_image_extensions_enabled": False,
        "responsive_web_grok_analyze_button_fetch_trends_enabled": False,
        "responsive_web_jetfuel_frame": False,
        "responsive_web_grok_show_grok_translated_post": False,
    })
    return bearer_match.group(1), features, field_toggles


def _unwrap_tweet(result: Any) -> dict[str, Any] | None:
    if not isinstance(result, dict):
        return None
    if result.get("__typename") == "TweetWithVisibilityResults":
        result = result.get("tweet") or {}
    if result.get("__typename") != "Tweet":
        return None
    return result


def _user_core(tweet: dict[str, Any]) -> dict[str, Any]:
    return (((tweet.get("core") or {}).get("user_results") or {}).get("result") or {}).get("core") or {}


def _tweet_to_record(tweet: dict[str, Any], *, repost_timeline_id: str | None = None) -> dict[str, Any]:
    legacy = tweet.get("legacy") or {}
    user_core = _user_core(tweet)
    handle = str(user_core.get("screen_name") or "").strip()
    status_id = str(tweet.get("rest_id") or legacy.get("id_str") or "")
    created = legacy.get("created_at")
    timestamp = None
    if created:
        try:
            timestamp = datetime.strptime(str(created), "%a %b %d %H:%M:%S %z %Y").astimezone(timezone.utc).isoformat()
        except ValueError:
            timestamp = None
    stats = {
        "replies": legacy.get("reply_count"),
        "retweets": legacy.get("retweet_count"),
        "likes": legacy.get("favorite_count"),
        "quotes": legacy.get("quote_count"),
        "bookmarks": legacy.get("bookmark_count"),
        "views": int((tweet.get("views") or {}).get("count")) if str((tweet.get("views") or {}).get("count") or "").isdigit() else None,
    }
    stats = {key: int(value) for key, value in stats.items() if isinstance(value, int)}
    links = []
    for url in ((legacy.get("entities") or {}).get("urls") or []):
        expanded = str(url.get("expanded_url") or url.get("url") or "").strip()
        if expanded:
            links.append({"url": expanded, "text": str(url.get("display_url") or expanded), "source": "x_http_entity"})
    record = {
        "source": SOURCE,
        "campaign": "2026-07-05-http-discovery",
        "post_url": f"https://x.com/{handle}/status/{status_id}" if handle and status_id else "",
        "text": str(legacy.get("full_text") or ""),
        "author_handle": f"@{handle}" if handle else None,
        "author_name": user_core.get("name"),
        "timestamp": timestamp,
        "stats": stats,
        "links": links,
        "images": [],
        "videos": [],
        "social_context": "You reposted" if repost_timeline_id else "",
        "captured_at": utc_now(),
        "x_http": {
            "tweet": tweet,
            "repost_timeline_id": repost_timeline_id,
        },
    }
    return record


def discover_timeline(count: int, *, profile: Path) -> list[dict[str, Any]]:
    cookies = chrome_x_cookies(profile)
    bearer, features, field_toggles = current_bearer_and_metadata()
    variables = {
        "userId": PROFILE_USER_ID,
        "count": int(count),
        "includePromotedContent": False,
        "withQuickPromoteEligibilityTweetFields": True,
        "withVoice": True,
        "withV2Timeline": True,
    }
    url = (
        f"https://x.com/i/api/graphql/{USER_TWEETS_QID}/UserTweets"
        f"?variables={urllib.parse.quote(json.dumps(variables, separators=(',', ':')))}"
        f"&features={urllib.parse.quote(json.dumps(features, separators=(',', ':')))}"
        f"&fieldToggles={urllib.parse.quote(json.dumps(field_toggles, separators=(',', ':')))}"
    )
    headers = {
        "Authorization": f"Bearer {bearer}",
        "Cookie": "; ".join(f"{key}={value}" for key, value in cookies.items()),
        "Referer": PROFILE_URL,
        "x-csrf-token": cookies["ct0"],
        "x-twitter-active-user": "yes",
        "x-twitter-auth-type": "OAuth2Session",
        "x-twitter-client-language": "en",
    }
    payload = json.loads(_http_text(url, headers=headers))
    timeline = (((payload.get("data") or {}).get("user") or {}).get("result") or {}).get("timeline") or {}
    instructions = (timeline.get("timeline") or {}).get("instructions") or []
    entries: list[dict[str, Any]] = []
    for instruction in instructions:
        entries.extend(instruction.get("entries") or [])
        if instruction.get("entry"):
            entries.append(instruction["entry"])

    records: list[dict[str, Any]] = []
    for entry in entries:
        entry_id = str(entry.get("entryId") or "")
        if not entry_id.startswith("tweet-"):
            continue
        content = entry.get("content") or {}
        result = _unwrap_tweet(((content.get("itemContent") or {}).get("tweet_results") or {}).get("result"))
        if not result:
            continue
        legacy = result.get("legacy") or {}
        repost = _unwrap_tweet((legacy.get("retweeted_status_result") or {}).get("result"))
        target = repost or result
        record = _tweet_to_record(target, repost_timeline_id=str(result.get("rest_id") or "") if repost else None)
        if record.get("post_url") and record.get("text"):
            records.append(record)
    return records


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    parser.add_argument("--profile", type=Path, default=CHROME_PROFILE)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    db = TwitDB(DB_PATH)
    db.init()
    records = discover_timeline(args.limit, profile=args.profile)
    seen: set[str] = set()
    ordered = []
    for record in records:
        sid = canonical_status_url(str(record["post_url"])).rstrip("/").rsplit("/", 1)[-1]
        if sid in seen:
            continue
        seen.add(sid)
        ordered.append(record)

    new = duplicates = failed = enriched = 0
    new_ids: list[str] = []
    started = time.perf_counter()
    run_id = None
    if not args.dry_run:
        run_id = db.create_run("twit-http-discovery", total_items=len(ordered), metadata={"browser": "none", "source": SOURCE})
    for index, record in enumerate(ordered, start=1):
        try:
            before = db.get_post_by_url(str(record["post_url"]))
            if before:
                duplicates += 1
                continue
            if args.dry_run:
                new += 1
                sid = canonical_status_url(str(record["post_url"])).rstrip("/").rsplit("/", 1)[-1]
                new_ids.append(sid)
                continue
            post_id, inserted = db.upsert_post(record)
            db.rebuild_thread_chunk(post_id)
            if inserted:
                new += 1
                sid = canonical_status_url(str(record["post_url"])).rstrip("/").rsplit("/", 1)[-1]
                new_ids.append(sid)
                outcome, payload = lite.fetch_tweet(str(record.get("author_handle") or "").lstrip("@"), sid)
                if outcome == "ok":
                    enriched_record = lite.build_record(payload, str(record["post_url"]))
                    enriched_record["captured_at"] = record["captured_at"]
                    enriched_record["source"] = "fx_recapture"
                    enriched_id, _ = db.upsert_post(enriched_record)
                    db.rebuild_thread_chunk(enriched_id)
                    enriched += 1
            if run_id:
                db.update_run(run_id, stage="http-discovery", completed_items=new, duplicate_items=duplicates, failed_items=failed, current_item=str(record["post_url"]))
        except Exception as error:  # noqa: BLE001
            failed += 1
            if run_id:
                db.add_event(run_id, "post_failed", str(error)[:300], level="error", metadata={"post_url": record.get("post_url")})
        if index < len(ordered):
            time.sleep(0.4)
    if run_id:
        db.update_run(run_id, status="completed" if failed == 0 else "failed", stage="done", completed_items=new, duplicate_items=duplicates, failed_items=failed, message=f"http discovery: {new} new, {duplicates} duplicate, {failed} failed")
    elapsed = time.perf_counter() - started
    print(
        f"[discover] seen={len(ordered)} new={new} duplicates={duplicates} enriched={enriched} failed={failed} "
        f"elapsed={elapsed:.1f}s ids={','.join(new_ids[:20])}",
        flush=True,
    )
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
