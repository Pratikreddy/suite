#!/usr/bin/env python3
"""Read-only X intelligence audit/prototype.

This module is intentionally not registered as the production X pull tool.
It audits the existing Twit SQLite corpus and documents the DOM fields the
next scraper version must collect before Suite writes richer typed rows.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


URL_RE = re.compile(r"https?://[^\s)\]>]+", re.IGNORECASE)
LOOSE_URL_RE = re.compile(
    r"(?:https?://\s*)?(?:www\.)?[a-z0-9](?:[a-z0-9-]*\.)+"
    r"(?:com|org|net|io|ai|dev|co|app|site|ly|gg|gle|me|in|so|xyz|cloud|run)"
    r"(?:/[^\s]*)?",
    re.IGNORECASE,
)
GITHUB_RE = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)",
    re.IGNORECASE,
)
VIDEO_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}\s*/\s*\d{1,2}:\d{2}\b")
STATUS_RE = re.compile(r"/status/(\d+)")

MENTION_AND_METRIC_LINE_RE = re.compile(
    r"^(?:@[A-Za-z0-9_]{1,15}|[·•]|\d+[KMkm]?$|Show more|Reply|Repost|Like|View quotes)$"
)


TYPE_CONTRACTS: dict[str, dict[str, Any]] = {
    "plain_text": {
        "mother_type_id": "x_type_plain_text",
        "row_type": "post",
        "source_lane_id": "x_scraper",
        "tool": "x_pull",
        "storage_structure": {
            "twit.posts": ["status_id", "post_url", "author_handle", "latest_post_timestamp"],
            "twit.post_versions": ["text", "raw_json", "post_timestamp", "version_hash"],
            "suite.x.metadata_json": ["content_types", "content_type_ids", "text_chars"],
        },
        "consumers": ["palimpsest_timeline", "post_browser", "newspaper", "search"],
    },
    "self_thread": {
        "mother_type_id": "x_type_self_thread",
        "row_type": "comment",
        "source_lane_id": "x_scraper",
        "tool": "x_pull",
        "storage_structure": {
            "twit.comments": ["parent_post_id", "comment_url", "author_handle", "latest_timestamp"],
            "twit.comment_versions": ["text", "raw_json", "comment_timestamp", "version_hash"],
            "suite.x.metadata_json": ["self_reply_count", "thread_comment_count", "thread_chunk_id"],
        },
        "consumers": ["post_browser", "search", "palimpsest_timeline"],
    },
    "link": {
        "mother_type_id": "x_type_link",
        "row_type": "media_ref",
        "source_lane_id": "x_scraper",
        "tool": "x_pull",
        "storage_structure": {
            "dom.article.a[href]": ["href", "text", "aria_label", "display_url", "domain"],
            "suite.x.metadata_json": ["links", "domains", "link_count"],
        },
        "consumers": ["post_browser", "newspaper", "search"],
    },
    "github_repo": {
        "mother_type_id": "x_type_github_repo",
        "row_type": "media_ref",
        "source_lane_id": "x_scraper",
        "tool": "x_pull",
        "storage_structure": {
            "dom.article.a[href]": ["github_owner", "github_repo", "repo_url"],
            "repo_summary": ["description", "stars", "language", "default_branch", "readme_summary"],
            "suite.x.metadata_json": ["github_repos", "repo_summary_status"],
        },
        "consumers": ["post_browser", "newspaper", "search"],
    },
    "image": {
        "mother_type_id": "x_type_image",
        "row_type": "media_ref",
        "source_lane_id": "x_scraper",
        "tool": "x_pull",
        "storage_structure": {
            "dom.article.img": ["src", "alt", "naturalWidth", "naturalHeight"],
            "local_media": ["stored_path", "sha256", "bytes", "width", "height"],
            "suite.x.metadata_json": ["images", "image_count"],
        },
        "consumers": ["media_viewer", "post_browser", "search"],
    },
    "video_presence": {
        "mother_type_id": "x_type_video_presence",
        "row_type": "media_ref",
        "source_lane_id": "x_scraper",
        "tool": "x_pull",
        "storage_structure": {
            "dom.article.video": ["poster", "duration_label", "source_present"],
            "suite.x.metadata_json": ["video_presence", "video_download_status", "size_cap_required"],
        },
        "consumers": ["post_browser", "search"],
        "note": "Detect only until video size-cap policy is approved.",
    },
}


@dataclass(frozen=True)
class PostRow:
    post_id: int
    status_id: str
    post_url: str
    author_handle: str
    author_name: str
    latest_post_timestamp: str
    first_seen_at: str
    text: str
    raw_json: dict[str, Any]
    comment_count: int
    self_reply_count: int
    screenshot_path: str


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def canonical_status_id(url: str) -> str:
    match = STATUS_RE.search(url or "")
    return match.group(1) if match else ""


def safe_json_loads(value: Any, default: Any) -> Any:
    if not isinstance(value, str) or not value.strip():
        return default
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return default


def normalized_text(text: str) -> str:
    return "\n".join(line.strip() for line in (text or "").splitlines() if line.strip())


def readable_text_lines(text: str) -> list[str]:
    lines = []
    for line in normalized_text(text).splitlines():
        if MENTION_AND_METRIC_LINE_RE.match(line):
            continue
        if line.lower() in {"you reposted", "from"}:
            continue
        lines.append(line)
    return lines


def text_preview(text: str, limit: int = 140) -> str:
    preview = " ".join(readable_text_lines(text))[:limit].strip()
    return preview + ("..." if len(preview) == limit else "")


def extract_urls_from_text(text: str) -> list[str]:
    compact = re.sub(r"https://\s+", "https://", text or "")
    compact = re.sub(r"http://\s+", "http://", compact)
    compact = compact.replace("\n", "")
    urls = URL_RE.findall(compact)
    loose = [
        match.group(0)
        for match in LOOSE_URL_RE.finditer((text or "").replace("\n", " "))
        if "." in match.group(0)
    ]
    out = []
    for url in [*urls, *loose]:
        cleaned = url.strip().strip(".,;:)]}…")
        cleaned = re.sub(r"^(https?://)\s+", r"\1", cleaned, flags=re.IGNORECASE)
        if not cleaned:
            continue
        if not cleaned.startswith(("http://", "https://")) and "." in cleaned:
            cleaned = "https://" + cleaned
        cleaned = cleaned.replace("https:// ", "https://").replace("http:// ", "http://")
        if cleaned not in out:
            out.append(cleaned)
    return out


def github_repos(urls: list[str]) -> list[dict[str, str]]:
    repos = []
    for url in urls:
        match = GITHUB_RE.search(url)
        if not match:
            continue
        owner, repo = match.group(1), match.group(2).rstrip(".")
        repos.append(
            {
                "owner": owner,
                "repo": repo,
                "repo_url": f"https://github.com/{owner}/{repo}",
            }
        )
    return repos


def safe_domain(url: str) -> str:
    try:
        parsed = urlparse(url)
    except ValueError:
        return ""
    return parsed.netloc.lower()


def detect_image_signal(text: str, raw: dict[str, Any], screenshot_path: str) -> dict[str, Any]:
    lower = (text or "").lower()
    signals = []
    if "pic.twitter.com" in lower:
        signals.append("pic_twitter_text")
    if re.search(r"\b(image|photo|screenshot)\b", lower):
        signals.append("text_word")
    if raw.get("images"):
        signals.append("raw_images")
    if screenshot_path:
        signals.append("tweet_screenshot_exists")
    return {"present": bool(signals), "signals": sorted(set(signals))}


def detect_video_signal(text: str, raw: dict[str, Any]) -> dict[str, Any]:
    lower = (text or "").lower()
    signals = []
    if VIDEO_TIME_RE.search(text or ""):
        signals.append("duration_label")
    if re.search(r"\b(video|watch)\b", lower):
        signals.append("text_word")
    if raw.get("videos"):
        signals.append("raw_videos")
    return {"present": bool(signals), "signals": sorted(set(signals))}


def classify_post(row: PostRow) -> dict[str, Any]:
    urls = extract_urls_from_text(row.text)
    repos = github_repos(urls)
    image = detect_image_signal(row.text, row.raw_json, row.screenshot_path)
    video = detect_video_signal(row.text, row.raw_json)
    content_types = []
    evidence: dict[str, Any] = {
        "comment_count": row.comment_count,
        "self_reply_count": row.self_reply_count,
        "url_count": len(urls),
        "github_repo_count": len(repos),
        "image_signals": image["signals"],
        "video_signals": video["signals"],
    }
    if row.self_reply_count:
        content_types.append("self_thread")
    if repos:
        content_types.append("github_repo")
    if urls:
        content_types.append("link")
    if image["present"]:
        content_types.append("image")
    if video["present"]:
        content_types.append("video_presence")
    if not content_types:
        content_types.append("plain_text")
    return {
        "post_id": row.post_id,
        "status_id": row.status_id,
        "post_url_hash": sha256_text(row.post_url)[:16],
        "author_handle_hash": sha256_text(row.author_handle)[:16] if row.author_handle else "",
        "latest_post_timestamp": row.latest_post_timestamp,
        "content_types": content_types,
        "content_type_ids": [TYPE_CONTRACTS[item]["mother_type_id"] for item in content_types],
        "evidence": evidence,
        "domains": sorted({domain for url in urls if (domain := safe_domain(url))}),
        "github_repos": repos[:5],
        "has_screenshot": bool(row.screenshot_path),
        "preview": text_preview(row.text),
    }


def load_posts(db_path: Path) -> list[PostRow]:
    sql = """
        SELECT p.id, p.status_id, p.post_url, p.author_handle, p.author_name,
               p.latest_post_timestamp, p.first_seen_at,
               pv.text, pv.raw_json,
               COUNT(c.id) AS comment_count,
               SUM(CASE WHEN c.author_handle = p.author_handle
                         AND c.author_handle IS NOT NULL
                         AND c.author_handle <> ''
                        THEN 1 ELSE 0 END) AS self_reply_count,
               COALESCE(s.image_path, '') AS screenshot_path
        FROM posts p
        LEFT JOIN post_versions pv ON pv.post_id = p.id AND pv.version_hash = p.latest_version_hash
        LEFT JOIN comments c ON c.parent_post_id = p.id
        LEFT JOIN post_screenshots s ON s.post_id = p.id
        GROUP BY p.id
        ORDER BY COALESCE(p.latest_post_timestamp, p.first_seen_at) DESC, p.id DESC
    """
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(sql).fetchall()
    posts = []
    for row in rows:
        raw = safe_json_loads(row["raw_json"], {})
        posts.append(
            PostRow(
                post_id=int(row["id"] or 0),
                status_id=str(row["status_id"] or canonical_status_id(row["post_url"] or "")),
                post_url=str(row["post_url"] or ""),
                author_handle=str(row["author_handle"] or ""),
                author_name=str(row["author_name"] or ""),
                latest_post_timestamp=str(row["latest_post_timestamp"] or ""),
                first_seen_at=str(row["first_seen_at"] or ""),
                text=str(row["text"] or ""),
                raw_json=raw if isinstance(raw, dict) else {},
                comment_count=int(row["comment_count"] or 0),
                self_reply_count=int(row["self_reply_count"] or 0),
                screenshot_path=str(row["screenshot_path"] or ""),
            )
        )
    return posts


def audit_corpus(db_path: Path, limit: int | None = None) -> dict[str, Any]:
    posts = load_posts(db_path)
    scoped = posts[:limit] if limit else posts
    classified = [classify_post(row) for row in scoped]
    type_counts: Counter[str] = Counter()
    domain_counts: Counter[str] = Counter()
    overlap_counts: Counter[str] = Counter()
    samples: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in classified:
        types = item["content_types"]
        for content_type in types:
            type_counts[content_type] += 1
            if len(samples[content_type]) < 8:
                samples[content_type].append(item)
        if len(types) > 1:
            overlap_counts["+".join(types)] += 1
        for domain in item["domains"]:
            domain_counts[domain] += 1
    return {
        "schema_version": "x-intelligence-v2-audit",
        "generated_at": utc_now(),
        "db_path": str(db_path),
        "scope": {"posts_total": len(posts), "posts_scanned": len(scoped), "limit": limit},
        "content_type_contracts": TYPE_CONTRACTS,
        "counts": {
            "by_content_type": dict(sorted(type_counts.items())),
            "by_type_overlap": dict(overlap_counts.most_common(30)),
            "top_domains": dict(domain_counts.most_common(30)),
        },
        "samples_redacted": dict(samples),
        "current_gaps": [
            "Current stored raw_json has text/time/status/author only; DOM href/img/video data is not persisted.",
            "Suite x child currently syncs row_type=post only, even though mother registry already knows more X row types.",
            "Existing run reports can contain stale pre-cleanup runtime/twitter paths and must be regenerated after v2.",
            "Image/video classification from old corpus is low-confidence unless DOM media attributes are collected during scrape.",
        ],
        "production_gate": [
            "Register/confirm mother content type ids before child/father writes.",
            "Write typed x rows only through the sync path; no manual palimpsest writes.",
            "Keep video download blocked until explicit size cap and storage policy exist.",
            "Do not commit raw tweet text, raw URLs, cookies, browser profile data, or private screenshots.",
        ],
    }


def markdown_report(audit: dict[str, Any]) -> str:
    counts = audit["counts"]["by_content_type"]
    lines = [
        "# X Scraper V2 Intelligence Audit",
        "",
        f"- Generated: `{audit['generated_at']}`",
        f"- DB: `{audit['db_path']}`",
        f"- Posts scanned: `{audit['scope']['posts_scanned']}` of `{audit['scope']['posts_total']}`",
        "",
        "## Current Production Path",
        "",
        "1. `backend/children/x/tools.py` runs `twit collect fresh`.",
        "2. The Twit collector uses Playwright CDP against the dedicated logged-in Chrome profile.",
        "3. `twit.db` stores posts, comments, thread chunks, screenshots, runs, and events.",
        "4. `backend/sync/manager.py::adapter_x` converts posts into generic Suite records.",
        "5. Suite currently writes `palimpsest.kind='tweet'` and `x.row_type='post'` rows only.",
        "",
        "## Proposed Content Types",
        "",
    ]
    for content_type, contract in TYPE_CONTRACTS.items():
        lines.append(
            f"- `{content_type}` -> `{contract['mother_type_id']}` / row `{contract['row_type']}` / lane `{contract['source_lane_id']}` / observed `{counts.get(content_type, 0)}`"
        )
    lines.extend(
        [
            "",
            "## Playwright Functions To Use",
            "",
            "- `sync_playwright()` starts the automation context.",
            "- `chromium.connect_over_cdp(cdp_url)` attaches to your already logged-in Chrome.",
            "- `context.pages` and `context.new_page()` reuse/open tabs without another login.",
            "- `page.goto(url)` opens profile or post pages.",
            "- `page.locator('article')` finds post cards.",
            "- `article.inner_text()` captures visible text.",
            "- `article.locator('a[href]')` captures real links, including GitHub and card URLs.",
            "- `article.locator('img')` captures image/media candidates and alt text.",
            "- `article.locator('video')` detects video presence without downloading video.",
            "- `article.screenshot(path=...)` stores cropped visual evidence when needed.",
            "- `page.mouse.wheel(0, pixels)` scrolls the profile/detail page.",
            "",
            "## Production Upgrade Checklist",
            "",
            "- Archive current tool code before any production patch.",
            "- Run corpus audit and confirm count deltas are append/upsert only.",
            "- Confirm mother has ids for every content type being written.",
            "- Confirm one parent `palimpsest` tweet row can own multiple typed `x` child rows.",
            "- Confirm `post`, `comment`, `media_ref`, `screenshot`, `author`, `metric`, and `sync_run` rows still join by `palimpsest_id`.",
            "- Confirm link extraction uses DOM `href`, not only visible text.",
            "- Confirm GitHub repo summary is metadata-only unless raw README storage is explicitly approved.",
            "- Confirm image save writes under the X child runtime/media area and registers media refs.",
            "- Confirm video is detect-only until a size cap/storage policy is approved.",
            "- Confirm Suite UI reads dynamic registry/data; no hardcoded X type counts.",
            "- Confirm action status shows run events: scrolls, visible posts, new posts, duplicates, comments saved, screenshots saved, elapsed seconds.",
            "- Confirm no raw tweets, private URLs, cookies, browser session data, or screenshots are committed to GitHub.",
            "",
            "## Current Gaps",
            "",
        ]
    )
    lines.extend(f"- {gap}" for gap in audit["current_gaps"])
    return "\n".join(lines) + "\n"


def write_outputs(audit: dict[str, Any], output_dir: Path) -> dict[str, str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    json_path = output_dir / "x-intelligence-v2-audit.json"
    md_path = output_dir / "x-intelligence-v2-audit.md"
    registry_path = output_dir / "x-type-registry.prototype.json"
    json_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(markdown_report(audit), encoding="utf-8")
    registry_path.write_text(
        json.dumps(
            {
                "schema_version": "x-type-registry-prototype-v1",
                "generated_at": audit["generated_at"],
                "status": "prototype_not_registered",
                "types": audit["content_type_contracts"],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return {"json": str(json_path), "markdown": str(md_path), "registry_prototype": str(registry_path)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-path", required=True, help="Twit SQLite DB path")
    parser.add_argument("--output-dir", required=True, help="Where local audit artifacts should be written")
    parser.add_argument("--limit", type=int, default=0, help="Limit posts scanned; 0 means all")
    parser.add_argument("--json", action="store_true", help="Print machine-readable result")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    db_path = Path(args.db_path).expanduser()
    if not db_path.exists():
        raise SystemExit(f"DB not found: {db_path}")
    audit = audit_corpus(db_path, limit=args.limit or None)
    outputs = write_outputs(audit, Path(args.output_dir).expanduser())
    result = {
        "status": "ok",
        "outputs": outputs,
        "counts": audit["counts"],
        "scope": audit["scope"],
    }
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(markdown_report(audit))
        print(json.dumps({"outputs": outputs}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
