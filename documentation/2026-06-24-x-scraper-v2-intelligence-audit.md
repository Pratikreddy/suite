# X Scraper V2 Intelligence Audit

Date: 2026-06-24

## Single Plan

This is the one plan for the X upgrade. New requests should append to this plan unless they genuinely change the core direction.

Goal:

- Enhance existing X data. Do not clear, rebuild, or replace it.
- Keep the current one-button X tool flow: Tools page button -> action route -> poll action status -> sync Suite rows.
- Add richer typed data around each existing tweet: links, GitHub repos, images, video metadata, clean crops, comments/self-threads, metrics, and run telemetry.
- Feed Tools, Suite, and Newspaper from the same typed data, not separate hardcoded UI logic.

Order:

1. Keep current `x_pull` stable and restorable from archive.
2. Extend source capture in Twit: DOM links, image sources, video posters/duration, metrics, and self-thread evidence.
3. Register explicit X content type IDs in mother.
4. Update sync so one tweet parent can own multiple typed `x` child rows.
5. Store real images and clean thumbnails under X runtime media storage.
6. Store video metadata first; add capped download/compression only after the size cap is active.
7. Make Tools UI show pull deltas, post viewer data, and small media thumbnails from dynamic media refs.
8. Make Suite X page describe live structure from mother/registry.
9. Make Newspaper read the richer X rows dynamically.
10. Prove every run with counts, action status, screenshots, duplicates, missing fields, and orphan checks.

Do:

- Append and enrich existing data.
- Use deterministic IDs.
- Keep all X media under `data/children/x/runtime`.
- Keep the action status pollable.
- Keep read API page loads read-only.
- Store raw/private media locally only.
- Prefer real media files and DOM metadata over screenshots.

Do not:

- Do not rebuild the X corpus from scratch for normal pulls.
- Do not delete old X data.
- Do not fake image/video/link facts from dirty screenshots.
- Do not use right-sidebar screenshots as final thumbnails.
- Do not download uncapped videos.
- Do not hardcode type counts or demo media in UI.
- Do not redesign the X Tools page while doing data wiring.
- Do not commit raw tweets, direct private media URLs, cookies, browser profiles, runtime DBs, or screenshots.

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

## One-Button Action Proof

This is the same route used by the X Tools page button.

Action route:

`POST /api/palimpsest/actions/x/sync`

Status route:

`GET /api/palimpsest/actions`

Proof run:

- Action id: `x-collect-fresh-0744aa1049`
- Tool run id: `twit-incremental-2026-06-24T054043.972549Z0000`
- Started: `2026-06-24T05:40:40.113122+00:00`
- Finished: `2026-06-24T05:41:24.300844+00:00`
- Action result: `ok`
- Polling worked: running -> finished

Before/after counts:

| Surface | Before | After |
| --- | ---: | ---: |
| Twit posts | 1,398 | 1,398 |
| Twit comments | 7,160 | 7,160 |
| Twit screenshots | 70 | 70 |
| Suite `x` rows | 1,398 | 1,398 |
| Suite tweet parents | 1,398 | 1,398 |
| Suite X orphans | 0 | 0 |

Run output:

- Fresh posts found: 0
- Replies saved: 0
- Failures: 0
- Sync inserted: 0
- Sync updated: 0
- Sync skipped: 1,398
- Duplicate ID groups: 0
- Missing required fields: 0
- Orphans: 0

This proves the current one-button automation is runnable and pollable. It also proves the latest run had nothing new to append.

Fit issues found during proof:

- Suite still writes all X child rows as `row_type='post'`; typed rows are not active yet.
- Tool payload showed `Screenshot rows: 0` even though Twit has 70 screenshot rows; the current tool metric reads Suite metadata refs, not the Twit screenshot table.
- Current tool list has no dynamic media thumbnails yet.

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

## Video Policy

Video should be handled in phases. Do not start by downloading X videos.

| Phase | What we do | What we do not do | Suite result |
| --- | --- | --- | --- |
| `v0_detect` | Detect that a post has video using DOM `video`, poster, duration text, or media card signals. | No video download, no HLS capture, no large file write. | `x_type_video_presence` row only. |
| `v1_metadata` | Store duration label, poster/thumb ref if available, status URL, source post id, detection method, and confidence. | No raw video file. No direct media URL unless it is stable and private-local only. | `media_ref` metadata points to the post and optional poster/thumb. |
| `v2_capped_capture` | Download only if a configured size cap is approved and the size can be checked before/while downloading. | No uncapped video. No background mass backfill. | Local video artifact under X-owned runtime media, with bytes/hash/duration. |
| `v3_processing` | Optional later extraction: thumbnail contact sheet, transcript/OCR, or summary. | No auto-processing until storage and compute cost are approved. | Separate typed child rows or media rows, not mixed into the base post row. |

Default production v2 should stop at `v1_metadata`. `v2_capped_capture` needs an explicit `X_VIDEO_MAX_BYTES` setting and a hard failure state when a video is too large or size cannot be known.

Recommended first cap: `25 MB` per video, `100 MB` per pull run. Anything over that becomes `video_download_status='blocked_size_cap'`.

## Suite-Side Fit Checklist

These checks must pass before the registered Suite X tool changes from current generic post sync to typed v2 sync.

### 1. Mother Registry Gate

- `suite_data_registry` must have explicit active IDs for:
  - `x_type_plain_text`
  - `x_type_self_thread`
  - `x_type_link`
  - `x_type_github_repo`
  - `x_type_image`
  - `x_type_video_presence`
- Each type must declare:
  - child table: `x`
  - parent table: `palimpsest`
  - parent kind: `tweet`
  - source lane: `x_scraper`
  - target row type: `post`, `comment`, or `media_ref`
  - required metadata fields
  - allowed consumption lanes
- Registry read API must expose these dynamically to Suite UI. The UI must not carry a hand-written list of X content types.

### 2. Parent/Child Join Gate

- One X status id creates exactly one stable parent `palimpsest` row.
- Typed child rows use deterministic IDs, for example:
  - `x_post_<status_id>`
  - `x_comment_<status_id>_<comment_hash>`
  - `x_link_<status_id>_<link_hash>`
  - `x_github_<status_id>_<owner>_<repo>`
  - `x_image_<status_id>_<image_hash>`
  - `x_video_<status_id>_<video_hash_or_presence_hash>`
- Every typed child row must carry the parent `palimpsest_id`.
- Orphan count must be zero after sync.
- Duplicate deterministic IDs must be zero after repeated pulls.

### 3. Source Tool Output Gate

The Twit scraper must persist richer source evidence before Suite sync tries to write typed rows.

Required new source fields:

| Source shape | Fields |
| --- | --- |
| Post DOM | `status_id`, `post_url`, `author_handle`, `timestamp`, `visible_text`, `article_text_hash` |
| Links | `href`, `display_text`, `aria_label`, `domain`, `is_card_link`, `is_status_link` |
| GitHub repo | `owner`, `repo`, `repo_url`, `summary_status`, `summary_generated_at` |
| Images | `src`, `alt`, `width`, `height`, `stored_path`, `sha256`, `bytes`, `download_status` |
| Video presence | `poster`, `duration_label`, `has_video_element`, `download_status`, `blocked_reason` |
| Thread | `parent_status_id`, `comment_status_id`, `comment_author`, `is_self_reply`, `reply_order` |
| Run telemetry | `run_id`, `scroll_index`, `visible_posts`, `new_posts`, `duplicates`, `comments_saved`, `screenshots_saved`, `elapsed_seconds` |

If any field cannot be captured reliably, the tool should write `parse_status='partial'` and an `error_summary`, not fake the value.

### 4. Sync/Adapter Gate

- `adapter_x` must move from one generic row per post to typed rows produced from source facts.
- Existing generic `post` rows must remain readable during migration.
- Re-running sync should be idempotent:
  - same source DB, same output row count
  - no duplicate primary keys
  - no parent/child orphan rows
  - changed metadata updates only the affected typed row
- Old data must not be rebuilt from scratch. Backfill should be an explicit `x_v2_backfill --limit N` style action.

### 5. Storage Gate

All X-owned runtime files stay inside:

`data/children/x/runtime`

Approved layout:

| Artifact | Path |
| --- | --- |
| DB | `data/children/x/runtime/db/twit.db` |
| Run reports | `data/children/x/runtime/runs/<run_id>/` |
| Post screenshots | `data/children/x/runtime/screenshots/` |
| Image media | `data/children/x/runtime/media/images/<status_id>/` |
| Video metadata | `data/children/x/runtime/media/videos/<status_id>/metadata.json` |
| Video files, if approved later | `data/children/x/runtime/media/videos/<status_id>/<asset_hash>.<ext>` |

Runtime media, raw screenshots, browser logs, DBs, and direct URLs stay out of GitHub.

### 6. Suite API Gate

Before UI work, read API must expose:

- X tool status with latest run delta.
- X registry/type map from mother.
- X typed row counts by content type.
- X recent pull summary: inserted/updated/skipped, comments saved, screenshots saved, media refs saved, blocked videos.
- X post detail endpoint that returns one parent post plus its typed children.
- X media endpoint for approved local images/video metadata.
- X run detail endpoint with scroll events and latency.

The API must be read-only during page load. Writes only happen through explicit action routes.

### 7. Suite UI Gate

The X tool page should show operational data, not Suite schema docs.

Required UI behavior:

- Pull button starts an action and shows live progress from run events.
- Latest pull row shows:
  - `+posts`
  - `+comments`
  - `+links`
  - `+github repos`
  - `+images`
  - `+video presence`
  - `blocked videos`
  - elapsed seconds
- Per-source/per-type counts refresh after pull without full page reload.
- Clicking a post opens a viewer that shows:
  - post text summary
  - thread/self-replies
  - links
  - GitHub repo cards
  - images
  - video presence metadata
- Video UI shows a blocked/metadata state unless capped capture is explicitly enabled.
- No new design redesign is required; this is data wiring and viewer behavior.

### 7A. Tools UI Thumbnail/Crop Review Task

Append this as a separate review task before changing the X Tools UI.

Goal:

- In the X Tools tweet list, show a small media preview at the end of the tweet card when the post has image or video media.
- Image posts should show the image thumbnail.
- Video posts should show the video poster/thumbnail, not a downloaded full video.
- Plain text/link-only posts should not show a fake thumbnail.

Required source order:

1. Use locally stored image media thumbnail if v2 image capture saved it.
2. Use DOM image/poster URL metadata if stored and displayable through a safe local/proxy path.
3. Use a clean cropped post screenshot only as fallback.
4. Show no thumbnail if all media evidence is missing or low confidence.

Crop review requirements:

- Review current `post_screenshots` separately before using them in card thumbnails.
- Current screenshots are not clean enough: they include sidebars/partial page content and some DB rows recorded width/height as `0`.
- Fixed crop can be used only for a known stable X layout and must be verified against multiple post shapes.
- Dynamic crop is preferred:
  - locate the matching `article`
  - identify first `img`/poster/video media region inside that article
  - crop by DOM bounding box
  - store width/height/hash/bytes
  - mark `crop_status='ok' | 'partial' | 'failed'`
- If no clean media crop exists, the UI should show text-only rather than a bad thumbnail.

Thumbnail UI constraints:

- Thumbnail must be small and at the end of the card.
- It must not cover tweet text, buttons, metrics, or status labels.
- It must not resize the card unpredictably after load.
- It must use fixed dimensions/aspect ratio with `object-fit: cover`.
- It must be read from dynamic post media data, not a hardcoded demo image.
- It must degrade cleanly: image -> poster -> clean screenshot crop -> no thumbnail.

Do-not-do list:

- Do not use the dirty right-sidebar screenshots as final card thumbnails.
- Do not download videos just to make thumbnails.
- Do not redesign the X tool page while adding thumbnails.
- Do not add hardcoded content-type labels in UI if mother/API can provide them.
- Do not show thumbnails for posts that are only text, links, or GitHub metadata.
- Do not commit raw screenshots, private media, direct media URLs, cookies, or browser profile data.
- Do not let failed media capture fail the whole X pull.
- Do not rebuild the old X corpus from scratch for thumbnail backfill.

Task list before UI thumbnail work:

- Add source media metadata capture to scraper.
- Add crop audit command that reads current screenshots and rates them `ok/partial/failed`.
- Add clean media thumbnail storage under `data/children/x/runtime/media/images/`.
- Add video poster metadata under `data/children/x/runtime/media/videos/<status_id>/metadata.json`.
- Add read API media refs to the X post detail/list endpoint.
- Add UI thumbnail rendering only after the API returns stable media refs.
- Screenshot proof: X list with image thumbnail, X list with video poster, X list with text-only post, bad-crop fallback hidden.

### 8. Suite Page Gate

The Suite `x` page should describe structure, not behave like the tool viewer.

It should dynamically show:

- source lane: `x_scraper`
- tool: `x_pull`
- storage source: `twit.db`
- row types from mother
- content type IDs from mother
- required fields per type
- consumption lanes:
  - `palimpsest_timeline`
  - `post_browser`
  - `newspaper`
  - `search`
  - `media_viewer`
- current live counts by row type and content type
- last successful sync run
- blocked/partial counts

No hardcoded X type labels in the UI once mother exposes them.

### 9. Proof Gate

Before production cutover, run this proof set:

- Archive current X code again.
- Run prototype audit against full corpus.
- Run v2 scrape with `--max-posts 5`.
- Run v2 sync.
- Verify:
  - X source DB post count only appends/updates
  - Suite parent tweet count matches expected parents
  - child typed rows increased by expected typed artifacts
  - orphans = 0
  - duplicate id groups = 0
  - missing required fields = 0
  - blocked videos have clear blocked reason
  - Suite X tool UI latest pull deltas match DB run output
  - Suite X schema page reflects mother registry dynamically
- Capture screenshots:
  - action status during run
  - X tool after run
  - one post viewer with links/images/video-presence
  - Suite X structure page
- Store screenshot proof locally in media/runtime; do not commit raw screenshots.

### 10. Rollback Gate

- Keep current `x_pull` command path restorable from archive.
- Keep v2 behind a version flag until proof passes:
  - `X_SCRAPER_VERSION=v1`
  - `X_SCRAPER_VERSION=v2`
- If v2 fails, action status should show failed stage and leave old DB rows intact.
- A failed media capture must not fail the whole post ingest; mark media row partial/blocked.
- No delete/truncate/rebuild path is allowed in normal pull.

## Blockers Before Direct Suite Upgrade

- DOM extraction for `a[href]`, `img`, and `video` is not persisted today.
- Mother has generic X row types but not the explicit content type IDs listed above.
- Existing sync only writes `row_type='post'`.
- Screenshot capture includes page sidebar/partial content in current evidence.
- Screenshot metadata width/height is currently `0` in DB rows.
- Some old run report metadata still references pre-cleanup `runtime/twitter` paths.
- Video handling has no size cap/config gate yet, so production v2 must stay metadata-only for videos.
- Suite API does not yet expose typed X content counts or a post detail bundle built from typed child rows.
- Suite UI cannot be fully dynamic for X typed structure until mother exposes the explicit content type IDs.
