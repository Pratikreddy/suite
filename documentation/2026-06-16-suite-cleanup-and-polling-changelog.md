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
- Summary: Added one explicit backend sync manager for all 12 typed child tables, removed the meeting read-path write, converted the meeting direct script into a manager shim, synced fresh AI-chat source/index rows into Postgres, and reloaded live read API port `8790`.
- Changed paths:
  - `runtime/services/suite_data_sync.py`
  - `runtime/services/suite_read_api.py`
  - `runtime/services/sync_meetings_direct.py`
- Verification:
  - DB backup was taken before writes: `/Users/p/Desktop/suite-backups/suite-before-universal-sync-manager-20260622T153151Z.dump`.
  - `sync --all` ran twice; the second run inserted `0` rows.
  - Final `aichats` max event is `2026-06-22T05:37:24.390000+00:00`.
  - June 21/22 AI-chat rows are visible through DB-backed `/api/palimpsest/activities`, `/api/palimpsest/token-stats`, `/api/palimpsest/ai-usage`, and `/api/palimpsest/activity-index`.
  - Duplicate primary-key groups, missing required fields, and orphan child rows were `0` across all 12 child tables.
  - GET route checks did not mutate `palimpsest`, `aichats`, `meetings`, `x`, or `suite_data_registry` counts.
- Operator feedback / broken edges found while doing this:
  - Agent Ops canonical writer works as an allowlisted write boundary, but it still does not enforce a per-record schema or auto-project Agent Ops writes into Postgres; explicit sync remains a separate step.
  - Live `8790` had an untracked read-api process, so `start.sh status` could not own it until the process was restarted with the absolute service path and PID file.
  - `suite-data-gate.json` still reports stale in `/api/health` even when Postgres itself is fresh.
  - `notes` adapter is correctly blocked because no real OCR/source rows exist.
  - Switchboard still relies on manual `tasks-completed.md` edits for task closeout; there is no Suite-local structured task append/verify command exposed here yet.
