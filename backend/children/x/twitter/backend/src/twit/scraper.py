from __future__ import annotations

import json
import re
import time
import hashlib
from pathlib import Path
from typing import Any
from urllib.request import urlopen

from .db import TwitDB
from .utils import canonical_status_url, parse_iso, utc_now


HANDLE_PATTERN = re.compile(r"@[A-Za-z0-9_]{1,15}")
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

    def _extract_articles(self, page: Any, source: str) -> list[dict[str, Any]]:
        articles = page.locator("article")
        records: list[dict[str, Any]] = []
        for index in range(articles.count()):
            article = articles.nth(index)
            try:
                text = article.inner_text(timeout=2_000)
            except Exception:
                continue
            links = article.locator('a[href*="/status/"]')
            post_url = None
            for link_index in range(links.count()):
                href = links.nth(link_index).get_attribute("href")
                if href and "/status/" in href:
                    post_url = canonical_status_url("https://x.com" + href if href.startswith("/") else href)
                    break
            if not post_url:
                continue
            timestamp = None
            times = article.locator("time")
            if times.count():
                timestamp = times.first.get_attribute("datetime")
            handles = HANDLE_PATTERN.findall(text)
            lines = [line.strip() for line in text.splitlines() if line.strip()]
            records.append(
                {
                    "source": source,
                    "post_url": post_url,
                    "text": text,
                    "author_handle": handles[0] if handles else None,
                    "author_name": lines[0] if lines else None,
                    "timestamp": timestamp,
                    "captured_at": utc_now(),
                }
            )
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
