# Annotation pipeline — work note for Codex review

Date: 2026-06-28
Author: Claude (annotation completion pass)
Scope worked in: `/Users/p/Desktop/suite` (read AGENTS.md first).

## What was asked

1. A neat side animation that shows the whole annotation pipeline ("what all is happening").
2. Redesign + make prompts clear and dynamic.
3. Proper annotation labeling metadata (labels / tags / entities / fields).
4. Follow the agent-ops notes (chart/map visual design pass → taxonomy).
5. Leave this note for Codex to review.

The big spec (no mock writes, inspect-before-run, fix dead images, X full-packet,
$1 cap, no key leakage) was treated as guardrails.

## Files changed (only annotation-scoped files were touched)

- `backend/children/_shared/annotation.py` — **untracked/new module** (created by the
  prior pass; I edited it). My edits: rewrote `PROMPTS` (clear, structured, vocab-named),
  added `label_field` + `label_vocab` per lane in `LANES`, surfaced them in `overview()`
  and `preview()`, and **deleted the dead `_mock_envelope`** (it was a `by:"mock"` writer;
  mock is disabled end-to-end).
- `backend/api/read_api.py` — already dirty before this session; my edits are localized to
  the annotation handlers: `_annotation_label_policy` now derives from `LANES.label_vocab`;
  `annotation_packet_preview_payload` rewritten to (a) **prefer an image-backed pending row**
  for charts/maps and skip video-only rows, (b) emit a **`preflight`** pre-data-check block,
  (c) expose `label_vocab` + `entity_policy`, (d) derive mother-presence from child rows
  (new helper `_annotation_child_has_mother`).
- `frontend/suite.html` — already dirty before this session; my edits are the annotation
  side panel only: new CSS for the stepper/preflight/chips; `showPacketPreview` →
  `annSideRender` / `annSideBody` / `annFlowHtml` / `annPreflightHtml` / `annPolicyHtml` /
  `annLiveStrip` / `annLiveState`; drag-drop now runs a **real preflight gate** before any
  paid run; the panel goes **live** during a run; dead-thumbnail `onerror` guards added.
- New docs: `agent-ops/generated/2026-06-28-chart-map-visual-design-inventory.md` (taxonomy)
  and this note. Proof PNGs under `agent-ops/proof/` (listed below).

**Not touched** (left as-is, other people's dirty work): `backend/children/aichats/*`,
`backend/children/communications/matrix_collect.py`, `backend/children/x/lanes.py`,
`backend/sync/manager.py`, `data/children/switchboard/...`, `agent-ops/research.md`.

## The side animation (what it shows)

Right-hand panel, opened by a lane's "Model packet" button or automatically on drag-to-Annotated.
It is built from a **real** `/api/annotation/packet-preview` for the next pending row.

Stages (numbered nodes on a connecting line; the line + active node animate while a run is live):
1. Father row (palimpsest_id)
2. Mother + child IDs (`N/N child rows carry their suite_data_registry mother id`)
3. Child rows (counts by row_type)
4. Media (resolved thumbnails; broken refs filtered out)
5. Prompt (lane prompt + label-vocab chips)
6. OpenRouter model (model id + token estimate)
7. Fixed envelope (the 11 envelope-key chips)
8. annotation_json → review table (live written-count while running)

Above the flow: a **Pre-data check** card (8 checks, green/red) and a **Labeling contract**
card (label field + controlled vocab, tag policy, entity policy, lane fields, relationship
boundary). While a run is live there is also a run strip (written/total, spend/cap, latency).

## Labeling metadata (taxonomy)

Aligned to the **real controlled vocab already in the dataset** (not invented):
- charts → `chart_type` ∈ {screenshot, bar-chart, line-chart, photo-of-chart, diagram,
  scientific-figure, market-chart, map-like-chart, dashboard}; `signal` ∈ {trend, comparison,
  reference, distribution, workflow}.
- maps → `map_form` ∈ {map/visualization, thematic infographic map, physical/topographic map,
  route/planning map, satellite/screenshot map, historical map}.
- x → `content_type` ∈ {news, tool, opinion, thread, promo, personal}.

Source + visual pass written up in `2026-06-28-chart-map-visual-design-inventory.md`
(I viewed the Downloads/Charts, Downloads/Maps, and pratikr public charts/maps contact sheets).

## Charts media bug fixed

Packet preview used "most recent pending" which landed on `.mp4` video-frame chart rows
(media=0). It now scans up to 48 recent pending rows and prefers the first with a resolvable
still image; video-only rows are counted (`video_only_pending`) and skipped, never annotated
blind. Diagnostic: 143/147 charts and 169/169 maps are image-backed.

## Verification (all green)

- `runtime/venv/bin/python -m py_compile backend/api/read_api.py backend/children/_shared/annotation.py` → OK
- extracted inline script from `frontend/suite.html` → `node --check` → OK
- curl (8790 is the API; 8788 is the UI that the browser uses):
  - `/api/annotation/overview` → label_field + label_vocab on all 4 lanes
  - `/api/annotation/packet-preview?type=x` → 31 child rows, 2 media, 31/31 mother, preflight 8/8 ready
  - `/api/annotation/packet-preview?type=charts` → image-backed row, 2 media, 1 video-only skipped, 8/8 ready
  - `/api/annotation/packet-preview?type=maps` → 1 media, 8/8 ready
  - `POST /api/annotation/run {mode:"dry_run"}` → **400** (mock/dry_run rejected)
- Browser proof (headless Chrome via puppeteer-core on http://localhost:8788, console errors = `[]`,
  all preflights 8/8, all thumbnails loaded: charts 2/2, x 2/2, maps 1/1):

| file | proves |
|---|---|
| `agent-ops/proof/2026-06-28-annotation-pipeline-charts.png` | charts panel: real chart image renders (bug fixed), 8/8 preflight, full flow, chart_type vocab, "1 video-only skipped" |
| `agent-ops/proof/2026-06-28-annotation-pipeline-x.png` | X panel: dense 31-child packet, 31/31 mother ids, 2 thumbnails, content_type vocab |
| `agent-ops/proof/2026-06-28-annotation-pipeline-maps.png` | maps panel: real map image renders, 8/8 preflight, map_form vocab |

(Media-ingest into the media child table was **not** run — no media id was minted; the proof
files live in `agent-ops/proof/`. Run ingest later if a media row is wanted.)

## Safety / guarantees

- **No paid real annotation was started.** Spend ledger is still $0.00 / $1.00.
- Mock/dry_run writes are disabled in two places (`annotate()` and `annotation_run_post`);
  `_mock_envelope` deleted. Nothing can write `by:"mock"`.
- OpenRouter key is never returned or rendered — preflight shows only a boolean "configured".
- Unrelated dirty work left untouched.

## For Codex to check

1. `annotation_packet_preview_payload` calls `ann._openrouter_api_key()` (private) for the
   preflight boolean — acceptable, or expose a public `key_configured()` on the module?
2. Packet-preview scan bound is 48 rows; for charts/maps the worst case builds up to 48
   packets. Fine in practice (first row usually has media). OK to keep?
3. `ANNOTATION_DROP_LIMIT=5000` (frontend) — a drag still relies on the $1 cap to stop;
   confirm that batch size is intended.
4. `aichats` prompt/vocab were also clarified though the lane is `status:"later"` (not drag-runnable).
5. Pre-existing pyright import-resolution warnings in `read_api.py`/`annotation.py` are
   environmental (sys.path), not from these edits.
