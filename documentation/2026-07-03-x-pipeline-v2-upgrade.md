# 2026-07-03 — X pipeline v2: archive backfill, original-quality media, comment media, annotation v2, re-annotation abilities

Current verification: importer tested end-to-end against a synthetic archive, new API endpoints
verified against live Postgres, read API restarted and serving, focused backend/runtime tests pass,
and Signals UI proof is stored under `agent-ops/proof/2026-07-03-signals-ui/`.

## 1. One-time Twitter archive import (backfills everything old)
The official X data export ("Settings → Download an archive of your data") contains full text,
exact timestamps, stats, and **original-quality media files** for every historical post — things
the scraper can never recover. New importer:

```
# zip or extracted folder both work
python3 backend/children/x/tools.py --import-archive ~/Downloads/twitter-2026-07-03.zip
```

- Parses `data/tweets*.js` (all parts) + `data/account.js`.
- Upserts posts through the normal `twit.db` path (`source="archive_import"`), so
  `sync_table("x")` builds the palimpsest **father** rows and all child rows exactly like
  scraped posts — no special-casing anywhere downstream.
- Copies `data/tweets_media/*` files to `data/children/x/runtime/media/` using the exact
  `{status_id}-{sha256(src_url)[:24]}{ext}` names the sync layer expects → media refs resolve
  to original-quality local files with zero network fetches.
- Chooses the highest-bitrate mp4 variant for videos. Idempotent (re-run safe).
- Core logic: `backend/children/x/twitter/backend/src/twit/archive_import.py`;
  CLI: `twit import-archive <path> [--media-root DIR] [--no-media-copy]`.

## 2. Original-quality image downloads (new + backfill)
`pbs.twimg.com` URLs scraped from the DOM are timeline thumbnails. `x_best_quality_url()`
(backend/sync/manager.py) rewrites them to `name=orig` before download, with fallback to the
scraped URL. File names stay keyed on the scraped URL so existing `media_refs` paths stay valid;
a file is only overwritten when the new download is strictly larger.

Backfill every already-referenced image at original quality (then auto-sync):

```
python3 backend/children/x/tools.py --media-quality-backfill [--backfill-limit N]
```

## 3. Comment media captured end-to-end
Previously only **self**-comment media was downloaded. Now `adapter_x`:
- downloads images attached to every reply (`{status_id}-c{hash}` file prefix),
- stores `media_refs` / `video_refs` / counts on the comment row metadata,
- emits `row_type="image"` rows for comment media, parented to the same palimpsest father.
Also raised `twit collect fresh` comment depth: `--max-reply-scrolls 6` (was 1),
`--max-replies-per-post 80` (was 10).

## 4. Annotation v2 — every lane
- `X_PROMPT_VERSION = "x-v2-dense-relational-20260703"`.
- Five new **common fields on every lane** (envelope + schema + lane fields):
  - `relationship_hints[]` — "kind :: target :: why" (same_topic / same_entity / follow_up /
    cites / contradicts / part_of_series) — seeds the later relationship stage.
  - `metrics[]` — "name = value unit (timeframe) [anchor]" for EVERY number in the packet.
  - `search_phrases[]` — 5–10 refind queries (jargon + plain English).
  - `signal_strength` — 0–1 durable-value score.
  - `time_context` — what period the content covers (not when captured).
- X prompt upgraded to v2 (quality bar + worked v2 example fields + comment-media duty).
- Bumping the version intentionally marks all 1,497 previously annotated X posts **stale** —
  they are v1 and can now be re-annotated in controlled batches (below).

## 5. Enhancement-stage abilities (backend + UI)
- **GET `/api/annotation/reannotation-candidates?type=x&mode=stale|weak&limit=N`** — which
  annotated rows should be redone and why (stale = older prompt version / missing v2 fields;
  weak = confidence < 0.75, weakest first). Live counts right now: x stale 1,497 · x weak 25 ·
  charts stale 89.
- **POST `/api/annotation/run` accepts `select: "stale"|"weak"`** — one call picks the batch
  (≤50 rows), forces `save_as_version=true` (old output kept as a version), and queues the paid
  run through the normal action queue. `validate_only:true` still works for a free dry check.
- **UI (frontend/suite.html)** — Enhanced-column cards now have `↻ Re-annotate stale → v2`,
  `↻ Re-annotate weak` (candidate count + confirm before any paid run, live progress via the
  existing run follower), and a `Candidates` preview link.

## 6. Newspaper renamed to Signals, with stable local rotation
- Visible product surface is now **Signals** in the left menu, page title, masthead, and article
  back button. `/api/search/signals` is live as the product route; `/api/search/newspaper` remains
  as a compatibility alias over the same Palimpsest father projection.
- The old rotation loop re-rendered and re-fetched on every tick, causing loading flashes and all
  cards to animate together. The UI now loads the payload once, rotates locally, advances only one
  section at a time, and applies the entering animation only to the changed card.
- The section grid now uses the full desktop paper area with named layout regions instead of leaving
  the lower-right space dead; mobile proof confirms no horizontal overflow.

## Operational notes
- read API on :8790 was restarted (no `--reload` on that process) to load the new endpoints;
  ui_server on :8788 serves suite.html from disk so the UI change was live immediately.
- Signals proof:
  - `agent-ops/proof/2026-07-03-signals-ui/signals-desktop.png`
  - `agent-ops/proof/2026-07-03-signals-ui/signals-mobile-viewport.png`
- Suggested order for the full backfill session:
  1) `--import-archive` (one-time old-data backfill)
  2) `--media-quality-backfill` (upgrade existing images to orig)
  3) `twit collect fresh` (now deep-collects comments + their media)
  4) Enhanced column → `Re-annotate stale → v2` batches, watching spend
     (`runtime/annotation/spend-summary.json`, cap in `runtime/annotation/config.json`).
