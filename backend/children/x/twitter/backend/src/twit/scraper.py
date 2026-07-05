from __future__ import annotations

import json
import re
import time
import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

from .db import TwitDB
from .utils import canonical_status_url, parse_iso, status_id, utc_now


def _leading_count(label: str) -> int | None:
    """'1,089 Likes. Like' -> 1089; '12.5K views' -> 12500; '' -> None."""
    match = re.match(r"\s*([\d,.]+)\s*([KkMm]?)", label or "")
    if not match or not match.group(1).strip(",."):
        return None
    number_text = match.group(1).replace(",", "")
    try:
        value = float(number_text)
    except ValueError:
        return None
    suffix = match.group(2).lower()
    if suffix == "k":
        value *= 1_000
    elif suffix == "m":
        value *= 1_000_000
    return int(value)


HANDLE_PATTERN = re.compile(r"@[A-Za-z0-9_]{1,15}")

# One JS pass extracts EVERYTHING from an article node. This replaces ~130
# per-node CDP round-trips (links/images/videos/stats each cost a network hop)
# with a single evaluate call — the dominant latency in scraping was here.
_ARTICLE_JS_BODY = """
(article) => {
  const links = [];
  for (const a of article.querySelectorAll('a[href]')) {
    const href = a.getAttribute('href') || '';
    if (!href || href.startsWith('#') || href.startsWith('javascript:')) continue;
    links.push({url: href.startsWith('/') ? 'https://x.com' + href : href,
                text: (a.innerText || '').trim(),
                aria_label: a.getAttribute('aria-label') || ''});
    if (links.length >= 80) break;
  }
  const imagesOf = (root) => {
    const out = [];
    for (const img of root.querySelectorAll('img[src]')) {
      const src = img.getAttribute('src') || '';
      if (!src || src.includes('profile_images') || src.includes('emoji')) continue;
      out.push({src, alt: img.getAttribute('alt') || ''});
      if (out.length >= 40) break;
    }
    return out;
  };
  const videosOf = (root) => {
    const out = [];
    for (const v of root.querySelectorAll('video')) {
      out.push({src: v.getAttribute('src') || '', poster: v.getAttribute('poster') || '',
                aria_label: v.getAttribute('aria-label') || ''});
      if (out.length >= 12) break;
    }
    return out;
  };
  const stats = {};
  const statMap = {replies: ['reply'], retweets: ['retweet', 'unretweet'],
                   likes: ['like', 'unlike'], bookmarks: ['bookmark', 'removeBookmark']};
  for (const [key, ids] of Object.entries(statMap)) {
    for (const id of ids) {
      const el = article.querySelector('[data-testid="' + id + '"]');
      if (el) { stats[key] = el.getAttribute('aria-label') || ''; break; }
    }
  }
  const analytics = article.querySelector('a[href*="/analytics"]');
  if (analytics) stats.views = analytics.getAttribute('aria-label') || '';
  const sc = article.querySelector('[data-testid="socialContext"]');
  const t = article.querySelector('time');
  let quoted = null;
  for (const q of article.querySelectorAll('div[role="link"]')) {
    const qhrefs = [];
    for (const a of q.querySelectorAll('a[href*="/status/"]')) qhrefs.push(a.getAttribute('href') || '');
    const qtext = (q.innerText || '').trim();
    // real quoted posts carry a status link or a time element;
    // external link-preview cards (also div[role=link]) carry neither.
    if (!qhrefs.length && !q.querySelector('time')) continue;
    quoted = {status_hrefs: qhrefs, text: qtext, images: imagesOf(q), videos: videosOf(q)};
    break;
  }
  const statusHrefs = [];
  for (const a of article.querySelectorAll('a[href*="/status/"]')) statusHrefs.push(a.getAttribute('href') || '');
  return {text: article.innerText || '', links, images: imagesOf(article), videos: videosOf(article),
          stats, social_context: sc ? (sc.innerText || '').trim() : '',
          timestamp: t ? t.getAttribute('datetime') : null, quoted, status_hrefs: statusHrefs};
}
"""
_ARTICLE_JS_ONE = _ARTICLE_JS_BODY
_ARTICLE_JS_ALL = "(articles) => articles.map(" + _ARTICLE_JS_BODY.strip() + ")"
STOP_TEXT_PATTERNS = (
    "log in to x",
    "sign in to x",
    "new to x?",
    "captcha",
    "these posts are protected",
)
REFRESH_PATTERNS = ("something went wrong", "try reloading", "retry")


class StopStateError(RuntimeError):
    pass


class BrowserDiedError(RuntimeError):
    """The Chrome browser/context died mid-run. This is a run-level failure,
    not a per-post failure: found live 2026-07-04, a browser/context death
    produced 1,136 'failed' posts that were actually one systemic event."""


# Substrings Playwright raises when the underlying browser/context/page is
# gone -- these must never be counted as an individual post's fault.
BROWSER_DEATH_MARKERS = (
    "target page, context or browser has been closed",
    "target closed",
    "browser has been closed",
    "connection closed",
    "websocket connection closed",
)


def _is_browser_death(error: BaseException) -> bool:
    text = str(error).lower()
    return any(marker in text for marker in BROWSER_DEATH_MARKERS)


def cdp_reachable(cdp_url: str) -> bool:
    try:
        with urlopen(cdp_url.rstrip("/") + "/json/version", timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


class TwitCollector:
    def __init__(self, db: TwitDB, cdp_url: str, profile_url: str) -> None:
        self.db = db
        self.cdp_url = cdp_url
        self.profile_url = profile_url

    def collect_incremental(
        self,
        max_posts: int = 100,
        cutoff_hits_to_stop: int = 5,
        overlap_scrolls_to_stop: int = 3,
        max_reply_scrolls: int = 8,
        max_replies_per_post: int = 50,
        cutoff_timestamp: str | None = None,
    ) -> dict[str, Any]:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as error:
            raise RuntimeError("Playwright is not installed. Run: pip install -e . && playwright install chromium") from error

        self.db.init()
        cutoff = self._resolve_cutoff(cutoff_timestamp)
        run_id = self.db.create_run("twit-incremental", total_items=max_posts, metadata={"cutoff": cutoff.isoformat() if cutoff else None})
        saved_posts = 0
        duplicates = 0
        failures = 0
        cutoff_hits = 0
        replies_saved = 0
        overlap_scrolls = 0
        status = "completed"
        error_message = None

        try:
            with sync_playwright() as pw:
                browser = pw.chromium.connect_over_cdp(self.cdp_url)
                context = browser.contexts[0]
                page = self._find_or_open_profile(context)
                page.wait_for_load_state("domcontentloaded", timeout=60_000)
                self._soft_wait_for_articles(page)
                for scroll_index in range(200):
                    self._recover_refresh(page)
                    self._raise_on_stop(page)
                    visible_posts = self._extract_articles(page, source="twit")
                    new_this_scroll = 0
                    cutoff_this_scroll = 0
                    duplicate_this_scroll = 0
                    seen_this_scroll: set[str] = set()
                    for post in visible_posts:
                        post_url = post.get("post_url")
                        if not post_url or post_url in seen_this_scroll:
                            continue
                        seen_this_scroll.add(str(post_url))
                        post_timestamp = parse_iso(post.get("timestamp"))
                        if cutoff and post_timestamp and post_timestamp <= cutoff:
                            cutoff_hits += 1
                            cutoff_this_scroll += 1
                            continue
                        known_post = self.db.get_post_by_url(str(post_url))
                        if known_post is not None:
                            duplicates += 1
                            duplicate_this_scroll += 1
                            known_timestamp = parse_iso(known_post.get("latest_post_timestamp"))
                            if cutoff and known_timestamp and known_timestamp <= cutoff:
                                cutoff_hits += 1
                                cutoff_this_scroll += 1
                            continue
                        post_id, inserted = self.db.upsert_post(post)
                        if not inserted:
                            duplicates += 1
                            duplicate_this_scroll += 1
                            continue
                        saved_posts += 1
                        new_this_scroll += 1
                        self.db.rebuild_thread_chunk(post_id)
                        self.db.update_run(run_id, stage="comments", completed_items=saved_posts, duplicate_items=duplicates, failed_items=failures, current_item=post_url)
                        self.db.add_event(run_id, "post_saved", str(post_url), metadata={"post_timestamp": post.get("timestamp")})
                        try:
                            post_replies_saved = self._collect_comments_for_post(
                                context,
                                str(post_url),
                                max_reply_scrolls=max_reply_scrolls,
                                max_replies_per_post=max_replies_per_post,
                            )
                            replies_saved += post_replies_saved
                            self.db.rebuild_thread_chunk(post_id)
                            self.db.update_run(
                                run_id,
                                stage="profile-scan",
                                completed_items=saved_posts,
                                duplicate_items=duplicates,
                                failed_items=failures,
                                comments_saved=replies_saved,
                                current_item=post_url,
                            )
                            self.db.add_event(
                                run_id,
                                "comments_saved",
                                str(post_url),
                                metadata={"comments_saved": post_replies_saved},
                            )
                        except Exception as error:
                            failures += 1
                            self.db.add_event(run_id, "post_failed", str(error), level="error", metadata={"post_url": post_url})
                        if saved_posts >= max_posts:
                            break
                    overlap_only = bool(seen_this_scroll) and new_this_scroll == 0 and (
                        duplicate_this_scroll + cutoff_this_scroll
                    ) >= len(seen_this_scroll)
                    overlap_scrolls = overlap_scrolls + 1 if overlap_only else 0
                    self.db.add_event(
                        run_id,
                        "scroll",
                        f"profile scroll {scroll_index}",
                        metadata={
                            "visible_posts": len(visible_posts),
                            "unique_urls": len(seen_this_scroll),
                            "new_this_scroll": new_this_scroll,
                            "duplicate_this_scroll": duplicate_this_scroll,
                            "cutoff_this_scroll": cutoff_this_scroll,
                            "overlap_scrolls": overlap_scrolls,
                            "saved_posts": saved_posts,
                            "cutoff_hits": cutoff_hits,
                            "duplicates": duplicates,
                        },
                    )
                    if (
                        saved_posts >= max_posts
                        or cutoff_hits >= cutoff_hits_to_stop
                        or overlap_scrolls >= overlap_scrolls_to_stop
                    ):
                        break
                    page.mouse.wheel(0, 1800)
                    time.sleep(1.2)
        except StopStateError as error:
            status = "stopped"
            error_message = str(error)
            failures += 1
            self.db.add_event(run_id, "stopped", error_message, level="error")
        except Exception as error:
            status = "failed"
            error_message = str(error)
            failures += 1
            self.db.add_event(run_id, "failed", error_message, level="error")

        self.db.update_run(run_id, status=status, stage="done", completed_items=saved_posts, duplicate_items=duplicates, failed_items=failures, comments_saved=replies_saved, message="incremental collection complete")
        return {
            "run_id": run_id,
            "status": status,
            "posts_saved": saved_posts,
            "duplicates": duplicates,
            "failures": failures,
            "cutoff_hits": cutoff_hits,
            "overlap_scrolls": overlap_scrolls,
            "replies_saved": replies_saved,
            "error": error_message,
        }

    def backfill_post_screenshots(self, screenshots_dir: Path, max_posts: int = 100) -> dict[str, Any]:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as error:
            raise RuntimeError("Playwright is not installed. Run: pip install -e . && playwright install chromium") from error

        screenshots_dir.mkdir(parents=True, exist_ok=True)
        self.db.init()
        rows = self.db.posts_missing_screenshots(limit=max_posts)
        saved = 0
        failed = 0
        errors: list[dict[str, str]] = []
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(self.cdp_url)
            context = browser.contexts[0]
            page = context.new_page()
            try:
                for row in rows:
                    try:
                        image = self._capture_post_screenshot(page, str(row["post_url"]), screenshots_dir)
                        self.db.add_post_screenshot(int(row["id"]), str(row["post_url"]), image)
                        saved += 1
                    except Exception as error:
                        failed += 1
                        errors.append({"post_url": str(row["post_url"]), "error": str(error)})
            finally:
                page.close()
        return {"requested": len(rows), "saved": saved, "failed": failed, "errors": errors[:10], "screenshots_dir": str(screenshots_dir)}

    def backfill_post_media_metadata(self, max_posts: int = 100, source: str = "browser") -> dict[str, Any]:
        if source == "vxtwitter":
            return self.backfill_post_media_metadata_vxtwitter(max_posts=max_posts)

        try:
            from playwright.sync_api import sync_playwright
        except ImportError as error:
            raise RuntimeError("Playwright is not installed. Run: pip install -e . && playwright install chromium") from error

        self.db.init()
        rows = self.db.posts_missing_media_metadata(limit=max_posts)
        updated = 0
        failed = 0
        errors: list[dict[str, str]] = []
        with sync_playwright() as pw:
            browser = pw.chromium.connect_over_cdp(self.cdp_url)
            context = browser.contexts[0]
            page = context.new_page()
            try:
                for row in rows:
                    try:
                        target = canonical_status_url(str(row["post_url"]))
                        page.goto(target, wait_until="domcontentloaded", timeout=60_000)
                        self._soft_wait_for_articles(page)
                        article = self._matching_article(page, target)
                        record = self._record_from_article(article, source="media_backfill")
                        record["post_url"] = target
                        self.db.upsert_post(record)
                        updated += 1
                    except Exception as error:
                        failed += 1
                        errors.append({"post_url": str(row["post_url"]), "error": str(error)})
            finally:
                page.close()
        return {"source": "browser", "requested": len(rows), "updated": updated, "failed": failed, "errors": errors[:10]}

    def backfill_post_media_metadata_vxtwitter(self, max_posts: int = 100) -> dict[str, Any]:
        self.db.init()
        rows = self.db.posts_missing_media_metadata(limit=max_posts)
        updated = 0
        failed = 0
        errors: list[dict[str, str]] = []
        run_id = self.db.create_run("twit-media-backfill", total_items=len(rows), metadata={"source": "vxtwitter"})
        for row in rows:
            post_url = str(row["post_url"])
            try:
                payload = self._fetch_vxtwitter_payload(str(row["status_id"] or post_url.rstrip("/").rsplit("/", 1)[-1]))
                record = self._record_from_vxtwitter_payload(payload, fallback_url=post_url)
                self.db.upsert_post(record)
                updated += 1
                self.db.update_run(
                    run_id,
                    stage="vxtwitter",
                    completed_items=updated,
                    failed_items=failed,
                    current_item=post_url,
                )
                self.db.add_event(run_id, "media_backfilled", post_url, metadata={"media_count": len(record.get("images") or []) + len(record.get("videos") or [])})
            except Exception as error:
                failed += 1
                errors.append({"post_url": post_url, "error": str(error)})
                self.db.add_event(run_id, "media_backfill_failed", post_url, level="error", metadata={"error": str(error)})
            time.sleep(0.15)
        self.db.update_run(
            run_id,
            status="completed" if failed == 0 else "failed",
            stage="done",
            completed_items=updated,
            failed_items=failed,
            message="media metadata backfill complete",
        )
        return {"source": "vxtwitter", "run_id": run_id, "requested": len(rows), "updated": updated, "failed": failed, "errors": errors[:10]}

    def recapture_posts(
        self,
        max_posts: int = 0,
        max_reply_scrolls: int = 6,
        max_replies_per_post: int = 80,
        newest_first: bool = True,
        page_settle_seconds: float = 0.8,
        workers: int = 4,
        resume: bool = True,
        resume_max_age_hours: float = 12.0,
        max_consecutive_failures: int = 8,
    ) -> dict[str, Any]:
        """Re-visit stored posts and re-extract them with the current (richest)
        extractor. Old raw_json versions are kept; a new version row is written
        whenever anything changed.

        Concurrency: N threads, each with its OWN sync_playwright instance and CDP
        connection (empirically the fast path: separate websockets parallelize CDP
        traffic; a single shared connection serializes it ~6x slower). Connects are
        staggered; callers must start from a FRESH Chrome — killed clients leave
        Chrome's CDP wedged and every later connect times out.

        resume=True (default) skips posts already recaptured within
        resume_max_age_hours, so a stopped/restarted run does not redo work --
        found live 2026-07-04, without this a second run redid 86% of a first
        run's posts. max_consecutive_failures aborts the whole run (not just
        one post) once that many attempts fail back-to-back with no success in
        between, since a systemic cause (browser/context death) otherwise gets
        miscounted as hundreds/thousands of independent post failures.
        """
        import queue as queue_module
        import threading

        try:
            from playwright.sync_api import sync_playwright
        except ImportError as error:
            raise RuntimeError("Playwright is not installed. Run: pip install -e . && playwright install chromium") from error

        self.db.init()
        cutoff = None
        if resume and resume_max_age_hours > 0:
            cutoff = (datetime.now(timezone.utc) - timedelta(hours=resume_max_age_hours)).isoformat()
        rows = self.db.all_posts(newest_first=newest_first, recaptured_before=cutoff)
        skipped_recent = 0
        if not rows and cutoff:
            # Everything is within the resume window -- fall back to the full
            # corpus rather than silently doing nothing.
            rows = self.db.all_posts(newest_first=newest_first)
        elif cutoff:
            all_rows = self.db.all_posts(newest_first=newest_first)
            skipped_recent = len(all_rows) - len(rows)
        if max_posts:
            rows = rows[:max_posts]
        workers = max(1, min(int(workers or 1), 8, len(rows) or 1))
        run_id = self.db.create_run("twit-recapture", total_items=len(rows),
                                    metadata={"max_posts": max_posts, "workers": workers,
                                              "resume": resume, "resume_max_age_hours": resume_max_age_hours,
                                              "skipped_recently_recaptured": skipped_recent,
                                              "max_consecutive_failures": max_consecutive_failures})
        lock = threading.Lock()
        state = {"recaptured": 0, "new_versions": 0, "replies_saved": 0, "quotes_found": 0,
                 "stats_found": 0, "failures": 0, "unavailable": 0, "stopped": "",
                 "consecutive_failures": 0,
                 "ms": {"goto": 0.0, "extract": 0.0, "scroll": 0.0, "db": 0.0}}
        work: queue_module.Queue = queue_module.Queue()
        for row in rows:
            work.put(row)

        def process_post(page: Any, db: TwitDB, row: dict[str, Any]) -> None:
            post_url = canonical_status_url(str(row["post_url"]))
            t0 = time.perf_counter()
            page.goto(post_url, wait_until="domcontentloaded", timeout=60_000)
            self._soft_wait_for_articles(page)
            if page_settle_seconds:
                time.sleep(page_settle_seconds)
            t1 = time.perf_counter()
            records = self._extract_articles(page, source="recapture")
            if not records:
                page.reload(wait_until="domcontentloaded", timeout=60_000)
                try:
                    page.wait_for_selector("article", timeout=20_000)
                except Exception:
                    pass
                time.sleep(max(page_settle_seconds, 1.0))
                records = self._extract_articles(page, source="recapture")
            t2 = time.perf_counter()
            main = next((r for r in records if r.get("post_url") == post_url), None)
            if main is None and records:
                main = records[0]
            if main is None:
                body = ""
                try:
                    body = page.locator("body").inner_text(timeout=2_000).lower()
                except Exception:
                    pass
                gone_markers = ("page doesn’t exist", "page doesn't exist", "post was deleted",
                                "account doesn’t exist", "account doesn't exist", "account suspended",
                                "post is unavailable", "posts are protected")
                if any(marker in body for marker in gone_markers):
                    with lock:
                        state["unavailable"] += 1
                    db.add_event(run_id, "post_unavailable", "post/account gone on X",
                                 metadata={"post_url": post_url})
                    return
                raise RuntimeError("no articles extracted after retry")
            main["post_url"] = post_url
            seen: set[str] = {post_url}
            replies: list[dict[str, Any]] = []

            def collect(batch: list[dict[str, Any]]) -> None:
                for record in batch:
                    reply_url = record.get("post_url")
                    if not reply_url or reply_url in seen:
                        continue
                    seen.add(str(reply_url))
                    record["parent_post_url"] = post_url
                    replies.append(record)

            collect(records)
            t3 = time.perf_counter()
            for _scroll in range(max_reply_scrolls):
                if len(replies) >= max_replies_per_post:
                    break
                page.mouse.wheel(0, 1600)
                time.sleep(0.6)
                collect(self._extract_articles(page, source="recapture-reply"))
            t4 = time.perf_counter()
            before_hash = str(row.get("latest_version_hash") or "")
            post_id, _ = db.upsert_post(main)
            saved = 0
            for record in replies[:max_replies_per_post]:
                _cid, inserted = db.upsert_comment(record, rebuild_chunk=False)
                saved += int(inserted)
            db.rebuild_thread_chunk(post_id)
            after = db.get_post_by_url(post_url) or {}
            t5 = time.perf_counter()
            db.mark_recaptured(post_url)
            with lock:
                state["recaptured"] += 1
                state["replies_saved"] += saved
                state["consecutive_failures"] = 0
                if str(after.get("latest_version_hash") or "") != before_hash:
                    state["new_versions"] += 1
                if main.get("quoted_post"):
                    state["quotes_found"] += 1
                if main.get("stats"):
                    state["stats_found"] += 1
                state["ms"]["goto"] += (t1 - t0) * 1000
                state["ms"]["extract"] += (t2 - t1) * 1000 + (t3 - t2) * 1000
                state["ms"]["scroll"] += (t4 - t3) * 1000
                state["ms"]["db"] += (t5 - t4) * 1000
                done = state["recaptured"]
            if done % 25 == 0 or done == len(rows):
                db.update_run(run_id, stage="recapture", completed_items=done,
                              failed_items=state["failures"],
                              comments_saved=state["replies_saved"], current_item=post_url)
                db.add_event(run_id, "recapture_progress", f"{done}/{len(rows)}",
                             metadata={"new_versions": state["new_versions"],
                                       "quotes": state["quotes_found"],
                                       "replies_saved": state["replies_saved"],
                                       "failures": state["failures"],
                                       "unavailable": state["unavailable"],
                                       "avg_ms": {k: round(v / max(1, done), 1)
                                                  for k, v in state["ms"].items()}})

        def worker(index: int) -> None:
            time.sleep(index * 0.75)  # stagger CDP handshakes
            db = TwitDB(self.db.path)
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.connect_over_cdp(self.cdp_url, timeout=30_000)
                    context = browser.contexts[0]
                    page = context.new_page()
                    try:
                        while True:
                            with lock:
                                if state["stopped"]:
                                    return
                            try:
                                row = work.get_nowait()
                            except queue_module.Empty:
                                return
                            try:
                                process_post(page, db, row)
                            except StopStateError as error:
                                with lock:
                                    state["stopped"] = str(error)
                                return
                            except Exception as error:  # noqa: BLE001 - one bad post must not kill the worker.
                                if _is_browser_death(error):
                                    # Systemic: the browser/context is gone, not this one post.
                                    # Counting it as a per-post failure is how a single crash
                                    # became "1,136 failures" live on 2026-07-04.
                                    with lock:
                                        if not state["stopped"]:
                                            state["stopped"] = f"browser/context died: {error}"
                                    db.add_event(run_id, "recapture_browser_died", str(error)[:300], level="error",
                                                 metadata={"post_url": str(row.get("post_url") or "")})
                                    return
                                with lock:
                                    state["failures"] += 1
                                    state["consecutive_failures"] += 1
                                    if state["consecutive_failures"] >= max_consecutive_failures:
                                        state["stopped"] = (
                                            f"{state['consecutive_failures']} consecutive post failures "
                                            f"(limit {max_consecutive_failures}) -- treating as systemic, not per-post"
                                        )
                                db.add_event(run_id, "recapture_failed", str(error)[:300], level="error",
                                             metadata={"post_url": str(row.get("post_url") or "")})
                                if state["stopped"]:
                                    return
                    finally:
                        try:
                            page.close()
                        except Exception:
                            pass
            except Exception as error:  # noqa: BLE001 - connect failures surface as stopped state.
                with lock:
                    if not state["stopped"]:
                        state["stopped"] = f"worker {index} could not connect: {error}"

        threads = [threading.Thread(target=worker, args=(i,), daemon=True, name=f"recapture-{i}")
                   for i in range(workers)]
        started = time.perf_counter()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        elapsed = time.perf_counter() - started

        done = state["recaptured"]
        status = "stopped" if (state["stopped"] and done < len(rows) - state["failures"] - state["unavailable"]) else "completed"
        self.db.update_run(run_id, status=status, stage="done", completed_items=done,
                           failed_items=state["failures"], comments_saved=state["replies_saved"],
                           message="recapture complete")
        return {
            "run_id": run_id,
            "status": status,
            "workers": workers,
            "resume": resume,
            "skipped_recently_recaptured": skipped_recent,
            "posts_total": len(rows),
            "recaptured": done,
            "new_versions": state["new_versions"],
            "quotes_found": state["quotes_found"],
            "stats_found": state["stats_found"],
            "replies_saved": state["replies_saved"],
            "failures": state["failures"],
            "unavailable": state["unavailable"],
            "elapsed_seconds": round(elapsed, 1),
            "avg_seconds_per_post": round(elapsed / max(1, done), 2),
            "avg_phase_ms": {k: round(v / max(1, done), 1) for k, v in state["ms"].items()},
            "error": state["stopped"] or None,
        }


    def _fetch_vxtwitter_payload(self, status: str) -> dict[str, Any]:
        status = status.rstrip("/").rsplit("/", 1)[-1]
        url = f"https://api.vxtwitter.com/Twitter/status/{status}"
        req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if not isinstance(payload, dict) or not payload.get("tweetID"):
            raise RuntimeError("empty vxtwitter payload")
        return payload

    def _record_from_vxtwitter_payload(self, payload: dict[str, Any], fallback_url: str) -> dict[str, Any]:
        status = str(payload.get("tweetID") or fallback_url.rstrip("/").rsplit("/", 1)[-1])
        handle = str(payload.get("user_screen_name") or "").strip()
        post_url = canonical_status_url(payload.get("tweetURL") or fallback_url or f"https://x.com/{handle}/status/{status}")
        images: list[dict[str, str]] = []
        videos: list[dict[str, str]] = []
        for item in payload.get("media_extended") or []:
            if not isinstance(item, dict):
                continue
            media_type = str(item.get("type") or "").lower()
            media_url = str(item.get("url") or item.get("thumbnail_url") or "").strip()
            poster = str(item.get("thumbnail_url") or "").strip()
            if media_type in {"image", "photo"} and media_url:
                images.append({"src": media_url, "alt": str(item.get("altText") or ""), "source": "vxtwitter"})
            elif media_type in {"video", "animated_gif", "gif"}:
                videos.append(
                    {
                        "src": media_url,
                        "poster": poster,
                        "aria_label": media_type,
                        "duration_millis": str(item.get("duration_millis") or ""),
                        "width": str((item.get("size") or {}).get("width") or ""),
                        "height": str((item.get("size") or {}).get("height") or ""),
                        "source": "vxtwitter",
                    }
                )
        text = str(payload.get("text") or "")
        links = [{"url": url, "text": url, "source": "vxtwitter_text"} for url in re.findall(r"https?://[^\s]+", text)]
        if isinstance(payload.get("article"), dict):
            article = payload["article"]
            for key in ("url", "expanded_url", "destination_url"):
                url = str(article.get(key) or "").strip()
                if url:
                    links.append({"url": url, "text": str(article.get("title") or url), "source": "vxtwitter_article"})
        return {
            "source": "vxtwitter_media_backfill",
            "post_url": post_url,
            "text": text,
            "author_handle": f"@{handle}" if handle and not handle.startswith("@") else handle or None,
            "author_name": payload.get("user_name"),
            "timestamp": _twitter_date_to_iso(payload.get("date")),
            "stats": {
                "likes": payload.get("likes"),
                "retweets": payload.get("retweets"),
                "replies": payload.get("replies"),
                "lang": payload.get("lang"),
            },
            "links": links,
            "images": images,
            "videos": videos,
            "vxtwitter": payload,
            "captured_at": utc_now(),
        }

    def _resolve_cutoff(self, explicit_cutoff: str | None = None) -> Any:
        if explicit_cutoff:
            return parse_iso(explicit_cutoff)
        for run in self.db.list_runs(limit=20):
            if run.get("kind") != "twit-incremental":
                continue
            if run.get("status") == "completed":
                break
            cutoff = self._run_cutoff(run)
            if cutoff:
                return cutoff
        return parse_iso(str(self.db.stats().get("latest_post_timestamp") or ""))

    def _run_cutoff(self, run: dict[str, Any]) -> Any:
        try:
            metadata = json.loads(run.get("metadata_json") or "{}")
        except (TypeError, json.JSONDecodeError):
            return None
        cutoff = metadata.get("cutoff")
        return parse_iso(str(cutoff)) if cutoff else None

    def _find_or_open_profile(self, context: Any) -> Any:
        target_path = "/" + self.profile_url.rstrip("/").split("/")[-1]
        page = None
        for page in context.pages:
            if page.url.split("?", 1)[0].rstrip("/").endswith(target_path):
                page.bring_to_front()
                break
        else:
            page = context.new_page()

        # A one-button run must not inherit an old scrolled profile viewport.
        page.goto(self.profile_url, wait_until="domcontentloaded", timeout=60_000)
        try:
            page.evaluate("window.scrollTo(0, 0)")
        except Exception:
            pass
        self._click_see_new_posts(page)
        return page

    def _click_see_new_posts(self, page: Any) -> None:
        try:
            page.get_by_text("See new posts", exact=True).click(timeout=2_000)
            time.sleep(0.5)
        except Exception:
            pass

    def _collect_comments_for_post(self, context: Any, post_url: str, max_reply_scrolls: int, max_replies_per_post: int) -> int:
        page = context.new_page()
        saved = 0
        try:
            target = canonical_status_url(post_url)
            page.goto(target, wait_until="domcontentloaded", timeout=60_000)
            self._soft_wait_for_articles(page)
            for _scroll in range(max_reply_scrolls + 1):
                self._raise_on_stop(page)
                for article in self._extract_articles(page, source="post"):
                    article_url = article.get("post_url")
                    if not article_url or canonical_status_url(article_url) == target:
                        continue
                    article["parent_post_url"] = target
                    _comment_id, inserted = self.db.upsert_comment(article, rebuild_chunk=False)
                    saved += int(inserted)
                    if saved >= max_replies_per_post:
                        break
                if saved >= max_replies_per_post:
                    break
                page.mouse.wheel(0, 1400)
                time.sleep(1.0)
        finally:
            page.close()
        return saved

    def _capture_post_screenshot(self, page: Any, post_url: str, screenshots_dir: Path) -> dict[str, Any]:
        target = canonical_status_url(post_url)
        page.goto(target, wait_until="domcontentloaded", timeout=60_000)
        self._soft_wait_for_articles(page)
        article = self._matching_article(page, target)
        status = target.rstrip("/").rsplit("/", 1)[-1]
        png_path = screenshots_dir / f"{status}.png"
        webp_path = screenshots_dir / f"{status}.webp"
        article.screenshot(path=str(png_path))
        image_path = _compress_screenshot(png_path, webp_path)
        data = image_path.read_bytes()
        width = height = 0
        try:
            from PIL import Image

            with Image.open(image_path) as image:
                width, height = image.size
        except Exception:
            pass
        return {
            "image_path": str(image_path),
            "image_width": width,
            "image_height": height,
            "image_bytes": len(data),
            "image_sha256": hashlib.sha256(data).hexdigest(),
            "captured_at": utc_now(),
        }

    def _matching_article(self, page: Any, target_url: str) -> Any:
        articles = page.locator("article")
        for index in range(articles.count()):
            article = articles.nth(index)
            links = article.locator('a[href*="/status/"]')
            for link_index in range(links.count()):
                href = links.nth(link_index).get_attribute("href")
                if not href:
                    continue
                url = canonical_status_url("https://x.com" + href if href.startswith("/") else href)
                if url == target_url:
                    return article
        return articles.first

    def _assemble_record(self, data: dict[str, Any], source: str) -> dict[str, Any]:
        """Turn the one-shot JS extraction payload into a scrape record.

        Pure Python, no CDP round-trips: stats aria-labels become counts, quoted
        containers become structured quoted_post fields, and the real post_url is
        chosen so a quoted status link can't shadow the outer post's own id.
        """
        def canon(href: str) -> str:
            return canonical_status_url("https://x.com" + href if href.startswith("/") else href)

        status_urls: list[str] = []
        for href in data.get("status_hrefs") or []:
            if "/status/" in (href or ""):
                url = canon(href)
                if url not in status_urls:
                    status_urls.append(url)

        quoted_raw = data.get("quoted")
        quoted = None
        if isinstance(quoted_raw, dict):
            quoted_urls = []
            for href in quoted_raw.get("status_hrefs") or []:
                if "/status/" in (href or ""):
                    url = canon(href)
                    if url not in quoted_urls:
                        quoted_urls.append(url)
            quoted_text = str(quoted_raw.get("text") or "").strip()
            quoted_handles = HANDLE_PATTERN.findall(quoted_text)
            quoted = {
                "post_url": quoted_urls[0] if quoted_urls else None,
                "author_handle": quoted_handles[0] if quoted_handles else None,
                "text": quoted_text,
                "images": quoted_raw.get("images") or [],
                "videos": quoted_raw.get("videos") or [],
            }

        quoted_id = status_id(quoted["post_url"]) if quoted and quoted.get("post_url") else None
        post_url = None
        for url in status_urls:
            sid = status_id(url)
            if sid and sid != quoted_id:
                post_url = url
                break
        if not post_url and status_urls:
            post_url = status_urls[0]
        if quoted and quoted.get("post_url") and post_url and status_id(post_url) == quoted_id:
            quoted = None

        stats: dict[str, int] = {}
        for key, label in (data.get("stats") or {}).items():
            count = _leading_count(str(label or ""))
            if count is not None:
                stats[key] = count

        text = str(data.get("text") or "")
        handles = HANDLE_PATTERN.findall(text)
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        social_context = str(data.get("social_context") or "")
        return {
            "source": source,
            "post_url": post_url,
            "text": text,
            "author_handle": handles[0] if handles else None,
            "author_name": lines[0] if lines else None,
            "timestamp": data.get("timestamp"),
            "stats": stats,
            "social_context": social_context,
            "is_repost": "reposted" in social_context.lower(),
            "quoted_post": quoted,
            "links": data.get("links") or [],
            "images": data.get("images") or [],
            "videos": data.get("videos") or [],
            "captured_at": utc_now(),
        }

    def _record_from_article(self, article: Any, source: str) -> dict[str, Any]:
        return self._assemble_record(article.evaluate(_ARTICLE_JS_ONE), source)

    def _extract_articles(self, page: Any, source: str) -> list[dict[str, Any]]:
        # One CDP call extracts every article on the page at once.
        try:
            payloads = page.eval_on_selector_all("article", _ARTICLE_JS_ALL)
        except Exception:
            return []
        records: list[dict[str, Any]] = []
        for payload in payloads if isinstance(payloads, list) else []:
            try:
                record = self._assemble_record(payload, source=source)
            except Exception:
                continue
            if record.get("post_url"):
                records.append(record)
        return records

    def _raise_on_stop(self, page: Any) -> None:
        body = ""
        try:
            body = page.locator("body").inner_text(timeout=2_000).lower()
        except Exception:
            return
        has_articles = page.locator("article").count() > 0
        if has_articles:
            return
        for pattern in STOP_TEXT_PATTERNS:
            if pattern in body:
                raise StopStateError(f"detected X stop state: {pattern}")

    def _recover_refresh(self, page: Any) -> None:
        try:
            body = page.locator("body").inner_text(timeout=2_000).lower()
        except Exception:
            return
        if any(pattern in body for pattern in REFRESH_PATTERNS) and page.locator("article").count() == 0:
            page.reload(wait_until="domcontentloaded", timeout=60_000)
            self._soft_wait_for_articles(page)

    def _soft_wait_for_articles(self, page: Any) -> None:
        try:
            page.locator("article").first.wait_for(timeout=15_000)
        except Exception:
            pass


def _compress_screenshot(png_path: Path, webp_path: Path) -> Path:
    try:
        from PIL import Image

        with Image.open(png_path) as image:
            image.thumbnail((1100, 2200))
            image.save(webp_path, "WEBP", quality=82, method=6)
        png_path.unlink(missing_ok=True)
        return webp_path
    except Exception:
        return png_path


def _twitter_date_to_iso(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.strptime(value.strip(), "%a %b %d %H:%M:%S %z %Y")
        return parsed.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None