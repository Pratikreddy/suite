# Migration: X recapture, browser (Chrome/CDP) → lite HTTP (fxtwitter)

Date: 2026-07-04. Author: Claude session with CEO.
This document exists because these tools carry no version numbers — commit
hashes and this note are the only durable history.

## What was replaced

The in-repo recapture path in
`backend/children/x/twitter/backend/src/twit/scraper.py::recapture_posts()`:

| Commit | What it did | Verdict |
|---|---|---|
| `b70ab21` | first headless recapture (stats, quote structure) | superseded |
| `0a74814` | batched one-pass JS extraction — the real 7x speedup | KEEP this idea; it still powers `collect_incremental` |
| `21cdd31` | threads + per-worker CDP connections + fresh Chrome | THE REGRESSION — caused the 2026-07-04 meltdown |

Meltdown facts (full report:
`agent-ops/reports/2026-07-04-x-recapture-latency-heat-report.md`): 5h17m,
373/1550 recaptured, 1,176 phantom "post failures" that were really one
browser death, 31 Chrome PIDs, 7.21 GB RAM used on an 8 GB machine.

The old `recapture_posts()` code is NOT deleted — it stays in the repo,
unused. Do not "fix" it; the replacement below made it obsolete.
`collect_incremental` (profile scroll for NEW posts) still uses the browser
path and is untouched — HTTP mirrors cannot browse a profile timeline.

## What replaced it

`agent-ops/onetime/x_recapture_lite.py` — standalone, zero suite-backend
imports beyond read-only reuse of `twit.db`'s TwitDB class.

- Transport: plain HTTPS to `api.fxtwitter.com` (fallback `api.vxtwitter.com`).
  No browser. Single thread. ~87 MB RSS.
- Per post it writes ONE new `post_versions` row: `source='fx_recapture'`,
  `campaign='2026-07-04-lite'`, raw fx payload under `raw_json.fxtwitter`.
  Old versions are preserved (versioning design untouched).
- Richer per-post data: orig-quality image URLs (`?name=orig` + dimensions),
  direct mp4 URLs (+poster/duration/resolution), full quoted post (text,
  author, media, stats), views/bookmarks/quotes, resolved t.co links,
  community notes, repost attribution.
- NOT fetched on this path: reply threads. Existing 21k+ reply rows in
  `comments` remain and still ship in thread chunks.
- Resume: `agent-ops/onetime/state/2026-07-04-lite.json` + DB check; rerunning
  the script only touches pending/failed posts.
- Kill switch: 8 consecutive service failures aborts the RUN (never burns the
  corpus). 404 from BOTH mirrors ⇒ `unavailable`, not failure.

### Campaign result (2026-07-04)

1537/1540 recaptured, 168 quoted posts, 2 confirmed-deleted
(2069017829731377518, 2070318907773296992 + 2058720595622400227 earlier),
1 permanently gated (1822988911255097485, HTTP 401 protected/NSFW),
56 min wall-clock, 2.18 s/post.

## Physical media

`agent-ops/onetime/x_media_download.py` downloaded the actual files:
938 posts, 1,098 files, 6.16 GB → `data/children/x/runtime/media/` named
`<status_id>.imageN.<ext>` / `.videoN.mp4` / `.qimageN` / `.qvideoN` (quoted),
sha256-indexed in `media-files-index.jsonl` in the same directory.
Legacy files from the June-24 pass (`<status>-<urlhash>.<ext>`, 1,547 files,
927 MB) coexist; no deletions were made without CEO approval.

## Suite integration (2026-07-04, same session)

- `backend/sync/manager.py`: `x_download_image_refs` / `x_download_video_refs`
  now check `media-files-index.jsonl` by URL first and reuse lite files
  instead of re-downloading (`_x_lite_media_file`).
- `backend/children/x/lanes.py`: new source lane `x_fx_recapture` registered
  so mother-registry provenance is explicit.
- Child sync run: `./runtime/venv/bin/python -m backend.sync.manager sync --table x`
  ingests the fx versions into the `x` child table (latest-version reads pick
  up fx data automatically because it is the newest version per post).

## RAG (context, same date)

`agent-ops/rag/` embeds the corpus with the SUITE Gemini key
(`runtime/secrets/google-gemini.json`), model `gemini-embedding-2`
(multimodal, 3072-dim, text AND images in one space — verified live).
Collections: `x_text` (posts+quotes+replies), `x_media` (downloaded images).
A UserPromptSubmit hook in `~/.claude/settings.json` injects corpus hits into
Claude prompts. The earlier OpenAI-embedded collection is archived at
`agent-ops/rag/collections/x_text.openai.2026-07-04.bak` (do not mix: vectors
are model-incompatible).

## How to re-run (any future agent)

```sh
# recapture new/changed posts over HTTP (safe to rerun any time)
python3 agent-ops/onetime/x_recapture_lite.py --limit 5   # smoke first
python3 agent-ops/onetime/x_recapture_lite.py

# fetch any new physical media
python3 agent-ops/onetime/x_media_download.py

# flow into suite child table
./runtime/venv/bin/python -m backend.sync.manager sync --table x

# refresh RAG (suite venv has numpy)
./runtime/venv/bin/python agent-ops/rag/ingest_text.py
./runtime/venv/bin/python agent-ops/rag/ingest_media.py
```

Note: a NEW campaign (fresh full re-pull) needs `CAMPAIGN`/`CAMPAIGN_START`
bumped inside `x_recapture_lite.py` — deliberate, so a casual rerun never
restarts from zero.
