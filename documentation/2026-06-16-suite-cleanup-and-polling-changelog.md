# Suite cleanup + polling + append-spine changelog

Date: 2026-06-16
Branch: `suite`. All changes are in the working tree (not committed). Everything is git-reversible.

## 1. Live polling/progress for tool actions (meeting "running running running" fix)
- `runtime/services/suite_read_api.py`
  - New `_meeting_progress(meeting_id)` reads the meeting `manifest.json` and exposes per-stage
    status, percent, current stage, blocked stages, frame count.
  - `_action_status` now enriches **any** `meeting*` action (was only `meeting-extract`), adds a
    `progress` block, and surfaces the real outcome (`result: completed_with_warnings` +
    `result_detail`) instead of a misleading "finished" when transcription/extraction was blocked.
  - `fast_action_summary` now carries `progress`/`result`/`result_detail` (was stripped by the
    key whitelist, so the home payload showed no progress).
- `palimpsest/html/palimpsest_fast.html`
  - Action table gained a **Progress** column (inline progress bar + stage + blocked count) and a
    real status cell (`done` / `done · warnings` / `running…`).
  - Added a self-stopping auto-poll: while any action is `running`, the `#actionHistory` block
    refreshes every 3s (via `outerHTML`, so an open meeting/video is not disturbed); stops when
    nothing is running.

## 2. Palimpsest spine is now append/upsert-only (no more full wipe on every refresh)
- `runtime/services/suite_read_api.py`
  - Extracted `_needs_structural_reset(db_path)` from `_db_is_stale` (missing tables/columns/forbidden
    objects → True).
  - `ensure_database` now only drops + rewrites the **product** tables (palimpsest spine + satellites)
    on a structural reset. A routine source-change refresh keeps the data and upserts by the
    deterministic `palimpsest_id` (`uuid5`, proven stable across rebuilds).
  - `_clear_rows(clear_product=...)` and `_sync_child_tables_from_palimpsest(clear_first=...)` gate the
    product-table deletes on the structural-reset flag.
  - Verified: a sentinel row survives a normal refresh; 0 duplicate ids; satellites sum == spine.
  - Tradeoff: rows removed from a source now linger (append semantics, as requested). A structural
    reset reconciles. The projection still re-reads sources on refresh — true per-source incremental
    reads would be a larger follow-up.

## 3. Switchboard UI — restored company→project→task drilldown, cleaned up
- `switchboard/ui/app.py` (529 → 501 lines)
  - `load_projection_data` falls back to the on-disk `project-tree-projection.json` when the read API
    returns 0 companies (the projection is retired in the API) — this is why the company structure
    "disappeared".
  - Home now renders a company grid (`company_grid`); dispatch routes `?view=company` / `?view=project`
    (the `company_view`/`project_view` were unreachable dead code before).
  - Removed force-open of the first task card ("dropdowns randomly open").
  - Removed dead git "Sync project" / "Pull" actions from `project_view` and the UI-only "Add project"
    popover; removed now-dead helpers `action_with_note`, `lane_is_live`, `ui_mutations_enabled`,
    `gate_lane`, and the `synced` session state.

## 4. Terminated dead Switchboard backend (61 files)
Switchboard is now just the read-only task-clicker served over HTTP by the read API. Removed the old
git-lane / approval / bric orchestration cluster — proven import-safe (no running service imports it;
both `suite` trees are namespace packages so `suite.walls.assistant_usage` still resolves via
`palimpsest/suite`):
- `switchboard/switchboard/*.py` (all `*_adapter.py`), `switchboard/switchboard/api_routes/`,
  `switchboard/switchboard/brics/`
- `switchboard/suite/` entirely (walls: git_gateway, approval_ledger, context_assembler, hook_injector,
  control_file, project_tree, work_ledger, canonical_editor; plus `core/contracts` and `tests`)
- **Kept** (read API data + the UI): `switchboard/switchboard/evidence/*.json`,
  `switchboard/switchboard/local/tasks-completed.md`, `switchboard/ui/`.
- Verified after deletion: assistant_usage import OK, read API health OK, streams/task-ledger intact,
  switchboard UI still renders the company grid. Reversible via `git checkout`.

## Deferred data-quality items (diagnosed, NOT changed — semantic ingestion changes, do with care)
1. **agent-ops noise**: 326 `agentops_note` rows use dead `archive/2026-06-04-desktop-relics/...` paths
   as `source_system`. The relic files are deleted, but stale entries in
   `agent-ops/generated/agent-timestamps.jsonl` (and RAG chunks) still list them, and the materializer
   sets `source_system` to the per-row `source_ref` path. Fix: normalize agent-ops `source_system` to a
   stable `agent_ops` key (path → `source_path`), and/or skip entries whose `source_ref` no longer
   exists. Then a structural reset to drop the stale rows.
2. **`articles` satellite overloaded**: holds `timeline_day` (843) + `readiness_note` (34) in addition
   to `article` (44). Either rename to a generic content table or route those kinds to their own
   satellites.
3. **`maps.happened_at = 2074-01-01`**: date-parse bug in the maps-annotations ingestion (likely a
   placeholder/format issue).

## 2026-06-23 - Universal explicit data sync manager closeout

- Commit: `287b539f73124ecd0cafe8ea5555340947f46923`
- Summary: Added one explicit backend sync manager for the then-current 12 typed child tables, removed the meeting read-path write, converted the meeting direct script into a manager shim, synced fresh AI-chat source/index rows into Postgres, and reloaded live read API port `8790`. Current 2026-06-28 truth is 13 child tables after `finances` joined the typed child set.
- Changed paths:
  - `runtime/services/suite_data_sync.py`
  - `runtime/services/suite_read_api.py`
  - `runtime/services/sync_meetings_direct.py`
- Verification:
  - DB backup was taken before writes: `/Users/p/Desktop/suite-backups/suite-before-universal-sync-manager-20260622T153151Z.dump`.
  - `sync --all` ran twice; the second run inserted `0` rows.
  - Final `aichats` max event is `2026-06-22T05:37:24.390000+00:00`.
  - June 21/22 AI-chat rows are visible through DB-backed `/api/palimpsest/activities`, `/api/palimpsest/token-stats`, `/api/palimpsest/ai-usage`, and `/api/palimpsest/activity-index`.
  - Duplicate primary-key groups, missing required fields, and orphan child rows were `0` across all then-current child tables.
  - GET route checks did not mutate `palimpsest`, `aichats`, `meetings`, `x`, or `suite_data_registry` counts.
- Operator feedback / broken edges found while doing this:
  - Agent Ops canonical writer works as an allowlisted write boundary, but it still does not enforce a per-record schema or auto-project Agent Ops writes into Postgres; explicit sync remains a separate step.
  - Live `8790` had an untracked read-api process, so `start.sh status` could not own it until the process was restarted with the absolute service path and PID file.
  - `suite-data-gate.json` still reports stale in `/api/health` even when Postgres itself is fresh.
  - `notes` adapter is correctly blocked because no real OCR/source rows exist.
  - Switchboard still relies on manual `tasks-completed.md` edits for task closeout; there is no Suite-local structured task append/verify command exposed here yet.

## 2026-06-29 - Live wallet and dynamic count cleanup

- Summary: Removed misleading wallet-style local spend from the OpenRouter UI/API, increased the Daily Prophet newspaper to a live dynamic Palimpsest-backed section view, and added "shown of total" labels to capped product surfaces.
- Changed paths:
  - `backend/api/read_api.py`
  - `frontend/suite.html`
  - `data/children/media/runtime/media-index.jsonl`
  - `agent-ops/research.md`
  - `agent-ops/canonical-edits/suite-edit-log.jsonl`
  - `data/children/switchboard/source/local/tasks-completed.md`
- Fixes:
  - OpenRouter wallet now shows live provider balance, provider usage, and total credits. Internal local model-usage estimate is named `local_model_usage_estimated_cost_usd` and explicitly marked as not the wallet balance.
  - Annotation spend cap is labeled as a local run-protection cap, not provider balance.
  - Newspaper now requests a larger live payload and exposes `items_shown`, `per_section_limit`, `section_counts`, `section_totals`, and per-section `has_more`.
  - X latest posts now shows `120 shown of 369` when the list is capped.
  - Annotation review now shows `526 shown of 526 annotated` and exposes `total_available` / `has_more` in the rows payload.
  - Action history now says how many rows are shown out of the filtered action set.
  - AI-chat cost labels now say "Estimated catalog cost" instead of "Money spent".
- Verification:
  - `runtime/venv/bin/python -m py_compile backend/api/read_api.py` passed.
  - Extracted `frontend/suite.html` script passed `node --check`.
  - `git diff --check -- frontend/suite.html backend/api/read_api.py` passed.
  - Live `/api/openrouter/wallet` returns provider balance `$17.805043`, no old `local_estimated_spend_usd` key, and the internal estimate note.
  - Live `/api/search/newspaper?limit=200` returns `580` shown, cap `200`, and section totals for capped sections.
  - Live `/api/palimpsest/tool/x` returns latest post metadata: `120` shown of `369`, `has_more=true`.
  - Live `/api/annotation/rows?type=x&limit=2000` returns `526` shown of `526`, `has_more=false`.
  - Browser proof ran with `consoleMessages=[]`.
- Proof media:
  - wallet final: media `item:7fabc38c85da526182e1ecafe441a992`, palimpsest `item:fc8167200e3f5b8c9967232a6c0254f8`
  - newspaper final: media `item:3fc51578effa507e9505676b606aebfd`, palimpsest `item:b76002f399635fcea9bcdcceea4428c1`
  - X latest shown-total final: media `item:05b42d96ffa0532e97e8b89b9b1fe5ef`, palimpsest `item:a99369bb33b559e58b3770cb26b5a089`
  - annotation review shown-total final: media `item:a2a95dbe97965e5aaee449f5292a3d72`, palimpsest `item:3918bba41f925e4191b4e94bb12730cb`

## 2026-06-28 - Annotation X v1 dense visual contract

- Summary: Kept the existing 205 X annotations as `v0` first-pass rows and made `x-v1-dense-visual-20260628` the current X annotation contract for future paid/retry work.
- Changed behavior:
  - X prompt now includes 2-3 shot examples and a strict JSON envelope.
  - The model packet is one canonical logical item: post text, comments, thread context, media refs, links/repos, metrics, and raw evidence refs together in the same OpenRouter request.
  - Required v1 fields include `annotation_version`, `extracted_text`, `media_descriptions`, `media_ocr`, `visual_data`, `evidence_summary`, `visual_detail_score`, `ocr_present`, `packet_coverage_score`, `quality_flags`, `needs_retry`, and `retry_reason`.
  - Backend validation rejects shallow media-backed X outputs before write.
  - Annotation side panel now refreshes the exact active/latest row packet by row id instead of staying stuck on the first preview packet.
- Verification:
  - `runtime/venv/bin/python -m py_compile backend/children/_shared/annotation.py backend/api/read_api.py` passed.
  - Frontend inline script `node --check` passed.
  - Live `/api/annotation/packet-preview?type=x` reports 17 X v1 fields, the v1 quality gate, v1 prompt examples, one media ref, and canonical packet keys.
  - Headless Chrome proof showed the v1 side panel with quality gate, `annotation_version`, `visual_detail_score`, and exact packet details with no console errors.
  - Proof screenshot was ingested into the media lane as media id `713df11e9502f34b`.
- Current line:
  - Existing 205 visible X rows are v0 and should be treated as rough first-pass annotations.
  - New X rows/retries should use v1 and start with a small sample before any bulk spend.

## 2026-06-28 - Annotation canonical monitor and documentation reset

- Summary: Repaired the Annotation live/review experience after the X run exposed three real product failures: the side panel kept showing the first packet, the viewer was capped by old process code, and malformed model JSON created row failures that were hard to inspect.
- Current run proof:
  - Run id: `ann-x-mqwyvll0-6d593a`.
  - State: stopped by operator after current item.
  - Written logical items: `140`.
  - Failed rows: `22`.
  - Live `/api/annotation/rows?type=x&run_id=ann-x-mqwyvll0-6d593a&limit=2000` now returns all `140` rows.
- Backend changes:
  - Added backend-rendered HTML pages for Annotation live monitoring, review rows, latest packet, and failures:
    - `/annotation/live?run_id=<run_id>`
    - `/annotation/review?type=<lane>&run_id=<run_id>&limit=200`
    - `/annotation/packet?run_id=<run_id>`
    - `/annotation/failures?run_id=<run_id>`
  - Added plain HTML form cancel at `/annotation/cancel`, stopping after the current item.
  - Kept run-specific review rows ordered by the run ledger row order instead of timestamp-only sorting.
  - Increased run-status row ids and run row queries so completed rows are not hidden behind old 20/50 caps.
  - Tightened the Annotation prompt and OpenRouter call around JSON object mode and added JSON repair/salvage before declaring a row failed.
- Documentation reset:
  - `documentation/README.md`, `documentation/API.md`, `documentation/2026-06-21-suite-current-data-system.md`, and `documentation/2026-06-28-annotation-canonical-readiness.md` now mark old mock/dead-image/capped-viewer/pre-canonical notes as historical only.
  - The current product shape is corrected to `15` product tables and `13` child tables, including `finances`.
- Operator feedback / broken edges found:
  - Product viewers must not depend on a cached first packet when a run is moving row by row.
  - All completed rows from a run must be reviewable immediately; capped previews are not acceptable for run review.
  - Visual annotation must ask for OCR/visible text, chart/map data extraction, and detailed image description, not just a generic gist.
  - Annotation failures need a first-class failure page so model-output errors are visible.
  - JavaScript-heavy polling in the monolithic HTML file is brittle here; the new live/review/failure pages are Python-rendered HTML with normal links/forms/meta refresh.

## 2026-06-28 - Annotation polling and telemetry hardening

- Summary: Fixed the frontend false-timeout that made a live X annotation run look stalled even though the backend completed. Added per-row cost, latency, token, model, run id, and status visibility to the annotation review surfaces.
- Run diagnosed:
  - `ann-x-mqxhwn6a-ef45c5`
  - Backend wrote `321` rows and failed `16` rows.
  - The run stopped because the `$1.00` spend cap would be exceeded before the next row.
  - X is now `526 / 1432` annotated; total annotation spend is `$0.9982 / $1.00`.
- Changed behavior:
  - The browser run card no longer has a fixed polling timeout. It keeps polling until the backend returns complete, capped/blocked, cancelled, or errored.
  - Transient polling failures show as retry warnings and clear when backend state is received.
  - Recoverable X v1 omissions (`key_points`, `evidence_summary`, etc.) are completed from the canonical packet, flagged with `auto_recovered_missing_*`, and capped at lower confidence instead of wasting a paid response.
  - `/annotation/review` and the in-page viewer show cost, latency, tokens/model, run id, and status.
- Verification:
  - Backend `py_compile` passed.
  - Frontend inline script `node --check` passed.
  - `./start.sh reload` completed; live read-api PID `21328`, UI PID `21331`.
  - Live `/api/annotation/rows?type=x&limit=3` returns `annotation_telemetry.latest`.
  - Live `/annotation/review?type=x&limit=20` renders `cost`, `latency`, and `tokens/model` columns.
  - Live `/api/annotation/telemetry?type=x&limit=2000` reports `705` X annotation events, `660` ok, `45` failed, and `$0.9982128`.
  - Screenshot proof: `agent-ops/proof/2026-06-28-annotation-review-telemetry-proof.png`.
- Remaining edge:
  - The review table is now data-complete but still visually dense; scan polish is a later UI task.
  - Do not run another bulk paid annotation until the spend cap is reset/raised.

## 2026-06-28 - Data lane story and annotation board clarification

- Summary: Clarified the mother/father/child data contract and fixed the
  Annotation board so partial annotation progress appears in the Annotated
  column immediately.
- Changed behavior:
  - Lanes with pending rows still appear in Metadata checked as runnable cards.
  - Lanes with any completed rows now also appear in Annotated as review cards,
    even when coverage is partial.
  - Annotated review cards are not draggable; only Metadata checked cards can
    start paid annotation.
- Documentation:
  - Added `documentation/2026-06-28-data-lane-stories-and-agent-guide.md`.
  - Linked it from `documentation/README.md`.
  - Added the mother/father/child and column contract to
    `documentation/2026-06-21-suite-current-data-system.md` and
    `documentation/2026-06-28-annotation-canonical-readiness.md`.
- Current answer:
  - The 526 X annotations are written on father `palimpsest` rows as
    `annotation_json`; they were not in Metadata checked. The old UI simply
    withheld the Annotated card until 100 percent coverage.

## 2026-07-03 - Desktop defaults stopped and Desktop cleanup applied

- Added central path policy in `backend/path_policy.py`.
- Media screenshot batch ingest now defaults to `data/children/media/inbox`
  instead of Desktop.
- Meeting source action now scans `data/children/meetings/inbox`; the UI and
  meetings contract no longer advertise `Scan Desktop`.
- Provider roots for PratikR, finance, X/Twit, XScrapin, annotation media refs,
  and legacy meeting MLX fallback now resolve through central config/env
  policy instead of scattered `/Users/p/Desktop/...` literals.
- Desktop cleanup:
  - moved `google-photos-trips` to `/Users/p/Desktop/main/google-photos-trips`;
  - archived `insultbench-sidecar` to
    `data/archive/desktop-cleanup-20260703/insultbench-sidecar`;
  - moved `suite-backups/*` to `data/backups/desktop-suite-backups-20260703/`;
  - moved `Pratik_Reddy_Resume.pdf` to
    `/Users/p/Desktop/main/pratik docs/Pratik_Reddy_Resume.pdf`;
  - removed stale `Activity Monitor` alias and `commands.md`.
- Desktop now contains only macOS metadata, `Suite Control.app`, `main`,
  `suite`, and `work`.
- Verification: backend `py_compile` passed; active absolute Desktop scan is
  limited to central path policy plus one meeting test fixture.
- Final roundoff: backend syntax, meetings contract validation, inline frontend
  JavaScript syntax, live `/api/health`, live status counts, mother registry
  verification, and Palimpsest projection verification all passed. Repo-local
  generated artifacts (`__pycache__`, `*.pyc`, `.DS_Store`) were removed
  outside `runtime/venv`.
