# Suite UI/Data Finish Proof - 2026-07-02

## Dataflow Map

```mermaid
flowchart LR
  A["Source tools/actions"] --> B["Typed child tables and source indexes"]
  B --> C["suite_data_registry mother/control rows"]
  C --> D["palimpsest father timeline/search rows"]
  D --> E["Redis derived read cache"]
  E --> F["Read API"]
  D --> F
  F --> G["Suite UI: On This Day, Calendar, Tools, Enrichment"]
  G --> H["Tool drilldowns by icon/count"]
```

```mermaid
flowchart LR
  P["Father packet + child evidence"] --> Q["Annotation source_packet"]
  Q --> R["OpenRouter model call"]
  R --> S["annotation_json current version"]
  S --> T["annotation_json versions[]"]
  T --> U["suite_data_registry annotation_version row"]
  U --> V["Mother/father visible annotation state"]
```

## Tool Map

- UI: `frontend/suite.html` renders On This Day, calendar, tools, media ingest, AI chat cards, and enrichment review.
- API: `backend/api/read_api.py` serves father projections, child admin/detail endpoints, action rows, media ingest actions, and cache freshness.
- Mother/father sync: `backend/sync/manager.py` registers typed child rows into `suite_data_registry` and projects them to `palimpsest`.
- Media ingest: `backend/children/media/media_ingest.py` uses Pillow/WebP or original fallback; lossless is supported for proof screenshots.
- Meeting extractor: `backend/children/meetings/process_meeting.py` uses local whisper.cpp/tinydiarize fallback today; recommended speaker upgrade shown in UI is pyannote community-1 local or pyannote precision-2 when API use is allowed.
- AI chat sync: `backend/children/aichats/sync.py` pulls local chat rows and no longer blocks normal pulls on missing legacy backfill files.
- Annotation/enrichment: `backend/children/_shared/annotation.py` sends dense source packets, timestamps, speaker turns, artifacts, media refs, prior versions, and source IDs to OpenRouter. Text model is `deepseek/deepseek-v4-flash`; multimodal model is `google/gemini-2.5-flash-lite` with fallback configured in code.
- Redis is only a derived read cache. Postgres/Palimpsest remains the source of truth. Redpanda/Kafka records action orchestration events, not durable business truth.

## UI Fix Proof

- Removed the fake metrics text from tools submenu: no `active first`, `actions`, `rows`, or `lanes` labels remain in the tool buttons.
- Tools submenu now shows full tool names; X is shown as icon `X` plus label `Scraper`.
- Removed the `Custom` date button. The date control is an icon-only full-button date picker.
- On This Day summary defaults to only `Date` and `Years`; other stream counts stay behind the arrow ribbon.
- Wiki cards are capped and dense instead of full-width. Desktop card target is about 340px wide by 96px high.
- Phone opens with the main nav collapsed by default so the content gets the screen width; the nav toggle remembers mobile and desktop separately.
- Calendar hourly view now uses icon/count chips instead of full cards, so a phone viewport shows many hours at once.
- AI chat `Breakdown unavailable` was replaced with a truthful empty state: no token/source totals recorded yet.
- Newspaper cards adapt by content length and media type.

## Data Fix Proof

- Meeting source mismatch fixed: `Father rows 17`, `Visible here 17`, `Index-only 0`.
- Stale action rows are reconciled against legacy JSON/progress files. Old canonical `running` rows become blocked/finished in the read API instead of polling forever.
- Media ingest supports one path, newline lists, quoted Mac paths, and pasted multiple `/Users/...` paths. Proof ingest used lossless mode.
- Proof media ingest increased media rows from `270` to `279` with 9 stored screenshots.
- Latest AI chat local pull completed successfully with `sync_inserted: 10309`, `sync_updated: 1`, and rows `461842 -> 472124`.
- Annotation packets now include common fields: `sentiment`, `evidence`, `source_anchors`, `quality_notes`, `eli15_explanation`, `knowledge_gaps`, and `teaching_notes`.
- Meeting annotation packets include transcript snippets, speaker turn samples, speaker engine/status, screenshot references, artifact paths, manifest status, and source IDs.
- AI chat annotation packets include message samples, models, providers, source IDs, token totals, tool data, and source timeline evidence.
- Annotation versioning keeps old annotations in `annotation_json.versions[]` and registers annotation-version rows through the mother/control registry.

## Inserted vs Metadata Checked

- `New pull` means a durable source row exists but has not been reviewed by the annotation packet preflight.
- `Ready to annotate` means the source packet was checked and has enough metadata/evidence to send to the model.
- `Enhanced` means an annotation exists and the current version plus older versions are available.

## Proof Files

- Before: `before-ribbon-bad.png`, `before-tools-too-skinny.png`, `before-card-too-wide.png`.
- After desktop cards: `final-card-density-desktop.jpg`.
- After phone cards: `final-card-density-phone.jpg`.
- After phone calendar hours: `final-calendar-hours-phone-clicked.jpg`.
- After tools menu: `final-tools-x-desktop.jpg`, `final-tools-x-phone.jpg`.
- After media ingest: `final-media-post-ingest-desktop.jpg`, `final-media-post-ingest-phone.jpg`.
- After enrichment: `final-enrichment-desktop.jpg`, `final-enrichment-phone.jpg`.
