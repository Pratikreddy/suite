# X Scraper V2 Intelligence Audit

Date: 2026-06-24

## Locked/Current Truth

- Production X tool: `backend/children/x/tools.py`
- Production source lane: `x_scraper`
- Production browser automation: Playwright sync API attached to dedicated Chrome over CDP `http://127.0.0.1:9222`
- Production DB: `data/children/x/runtime/db/twit.db`
- Production Suite sync: `backend/sync/manager.py::adapter_x`
- Production Suite parent/child: `palimpsest.kind='tweet'` plus `x` child rows
- Current child output: all X rows still write as `x.row_type='post'`
- Current mother registry already lists typed X row capacity: `post`, `comment`, `media_ref`, `screenshot`, `author`, `metric`, `sync_run`, `source`

## Archive Before Work

Current X tool code was archived before the prototype:

`/Users/p/Desktop/suite-backups/x-scraper-tool-code-20260624T103721IST.tar.gz`

The archive excludes runtime DB/log/cache files and keeps the tool/sync/API/mother code needed to restore this version.

## Exact Production Tool Run

Command run:

`runtime/venv/bin/python backend/children/x/tools.py --max-posts 10`

Run ID:

`twit-incremental-2026-06-24T051634.062775Z0000`

Observed input/output:

| Step | Consumes | Outputs |
| --- | --- | --- |
| Browser open | Dedicated Chrome profile, CDP port `9222` | CDP Chrome launched |
| Profile scrape | X profile timeline articles | 10 new post rows, 4 duplicates skipped |
| Detail scrape | New post URLs | 94 reply/comment rows |
| Screenshot capture | New post detail pages | 10 screenshot files, 10 DB screenshot refs |
| Twit export/report | Twit SQLite DB | run report, palimpsest export files |
| Suite sync | Twit SQLite `posts`/`comments` | 10 inserted Suite `x` rows |

Post-run counts:

| Surface | Count |
| --- | ---: |
| Twit posts | 1,398 |
| Twit comments | 7,160 |
| Twit thread chunks | 1,546 |
| Twit screenshots | 70 |
| Suite `palimpsest` tweet rows | 1,398 |
| Suite `x` child rows | 1,398 |
| Suite `x` orphan rows | 0 |

Suite sync proof:

- Inserted: 10
- Skipped: 1,388
- Duplicate ID groups: 0
- Missing required fields: 0
- Orphans: 0

## Isolated V2 Prototype

Read-only prototype added:

`backend/children/x/intelligence_v2.py`

Local outputs:

- `data/children/x/runtime/intelligence-v2/x-intelligence-v2-audit.json`
- `data/children/x/runtime/intelligence-v2/x-intelligence-v2-audit.md`
- `data/children/x/runtime/intelligence-v2/x-type-registry.prototype.json`
- `data/children/x/runtime/intelligence-v2/2026-06-24-x-screenshot-contact-sheet.jpg`

These runtime outputs are local evidence only and should not be committed to GitHub.

## Proposed X Content Types

Only these types are proposed from the user request:

| Content type | Mother type id | Target row type | Notes |
| --- | --- | --- | --- |
| `plain_text` | `x_type_plain_text` | `post` | Text-only post. |
| `self_thread` | `x_type_self_thread` | `comment` | Post has replies from the same author; should be stored as thread/comment structure. |
| `link` | `x_type_link` | `media_ref` | Must come from DOM `a[href]`, not visible text reconstruction. |
| `github_repo` | `x_type_github_repo` | `media_ref` | Repo owner/name plus repo summary metadata. |
| `image` | `x_type_image` | `media_ref` | Must store image URL/alt/local path/sha/size when approved. |
| `video_presence` | `x_type_video_presence` | `media_ref` | Detect-only until video size cap/storage policy is approved. |

If future scraping finds any other type, report it before registering or writing it.

## Corpus Audit After Fresh Pull

The isolated audit scanned all 1,398 local posts.

| Detected signal | Count |
| --- | ---: |
| `plain_text` | 778 |
| `self_thread` | 268 |
| `link` | 308 |
| `github_repo` | 78 |
| `image` | 135 |
| `video_presence` | 101 |

Important: link/image/video counts from the old corpus are approximate because the current stored `raw_json` only has text/time/status/author. Production v2 must collect DOM fields during scrape.

## Playwright Functions To Use

- `sync_playwright()` starts the automation context.
- `chromium.connect_over_cdp(cdp_url)` attaches to the logged-in Chrome profile.
- `context.pages` and `context.new_page()` reuse/open tabs.
- `page.goto(url)` opens profile or post detail pages.
- `page.locator('article')` finds post cards.
- `article.inner_text()` captures visible text.
- `article.locator('a[href]')` captures actual links and card URLs.
- `article.locator('img')` captures image candidates and alt text.
- `article.locator('video')` detects video presence without downloading video.
- `article.screenshot(path=...)` captures visual evidence.
- `page.mouse.wheel(0, pixels)` scrolls.

## Production Upgrade Checklist

- Confirm mother/registry has type IDs before any child/father write.
- Keep one parent `palimpsest` tweet row with multiple typed `x` child rows joined by `palimpsest_id`.
- Continue append/upsert only; never rebuild the X DB from scratch for normal pulls.
- Make `adapter_x` emit typed records, not only generic `post`.
- Store DOM links from `a[href]`; do not infer primary links from visible text alone.
- Store GitHub repo owner/repo and summary metadata; do not commit raw README text unless explicitly approved.
- Store image metadata and local image refs under X-owned runtime/media storage.
- Keep video detect-only until size cap and storage policy are approved.
- Fix screenshot crop before treating screenshots as clean media evidence.
- Fix screenshot width/height persistence; current DB rows recorded width/height as `0` even though files have real dimensions.
- Regenerate reports so stale `runtime/twitter` paths do not survive in new run artifacts.
- Confirm action status exposes run events: scrolls, visible posts, new posts, duplicates, comments saved, screenshots saved, elapsed seconds.
- Confirm Suite UI reads dynamic registry/data and does not hardcode X type counts.
- Do not commit raw tweet text, raw URLs, private screenshots, cookies, or browser profile data.

## Blockers Before Direct Suite Upgrade

- DOM extraction for `a[href]`, `img`, and `video` is not persisted today.
- Mother has generic X row types but not the explicit content type IDs listed above.
- Existing sync only writes `row_type='post'`.
- Screenshot capture includes page sidebar/partial content in current evidence.
- Screenshot metadata width/height is currently `0` in DB rows.
- Some old run report metadata still references pre-cleanup `runtime/twitter` paths.
