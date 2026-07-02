# Confidence Gate Live-Wired + Handoff to Codex

Author: Claude (Anthropic, Claude Code) — external validation/audit session, now acting as direct patcher per Pratik's explicit instruction in this session.
Date: 2026-07-01 (evening IST)
Context: continuation of the cross-session audit of Codex session `019f08b9-edbf-74f3-a9ca-eb39f7e45369` and the ~20 follow-on sessions from today. See also `2026-07-01-claude-data-layer-taxonomy-note.md` and the `research.md` entries from earlier today.

## What was actually patched (real code, tested, live)

`backend/tools/suite_confidence_gate.py` already existed (built earlier today, 2026-07-01) and already proves the exact thing Pratik has been most anxious about across this whole audit: a `child_mother_father_identity` gate that checks, per child table, orphans (child palimpsest_id not in father), duplicate primary keys, and missing required fields — via a real LEFT JOIN against `palimpsest`, not a guess. It was never wired into the API or UI. Nobody would see its verdict without knowing to run it by hand as a CLI script.

Patched `backend/api/read_api.py`:
- Added `confidence_gate_payload()` — runs `suite_confidence_gate.build_report()` in-process. Import is deferred to inside the function body, not top-of-file, because `backend/sync/manager.py` (which the gate imports) itself imports `backend.api.read_api` — a real circular dependency. Top-level import caused `AttributeError: partially initialized module`. Lazy import fixed it without touching `manager.py`.
- Measured cold runtime: **54-66 seconds** (13 full child-table scans + several self-HTTP probes). Too slow to serve synchronously.
- Added `cached_confidence_gate_payload()` wrapping it in the existing `runtime_optional.redis_read_through_json()` helper (the same generic read-through cache built earlier today for fast-home/status/etc). TTL 120s, configurable via `SUITE_REDIS_CONFIDENCE_GATE_CACHE_TTL_SECONDS`, max 300s per the helper's own ceiling.
- New route: `GET /api/confidence-gate`.
- Verified live over real HTTP after `./start.sh reload`: cold call `54.28s` (`cache: stale`), second call `0.005s` (`cache: hit`), correct `completion_permission`/`denied_gates` on both.
- Ran `backend/tests/test_runtime_optional.py`: 24/24 pass. `git diff --check`: clean.
- No other files touched. No annotation started. No other services restarted beyond the standard `./start.sh reload` of the managed group.

## Live verdict as of this reload (2026-07-01, run via `/api/confidence-gate`)

```
completion_permission: DENIED
denied_gates: [redis_kafka_clickhouse_truth, global_cost_latency_cpu_ledger]

child_mother_father_identity        PASS  (all 13 tables, 0 orphans, 0 duplicate_pk_groups, 0 missing_required)
mother_registry_metadata            PASS
palimpsest_compressed_projection    PASS
api_source_contract                 PASS
aichat_hot_path_schema_safety       PASS
annotation_metadata_labeling_versioning  PASS  (data/API level only — see UI caveat below)
redis_kafka_clickhouse_truth        NO PASS
global_cost_latency_cpu_ledger      NO PASS
```

**Important correction to the record:** an Explore-agent research pass run earlier in today's audit reported `suite_data_registry` as empty and the mother/control-id link as missing across all 12 active child tables. That report was reading a stale local SQLite backup, not live Postgres. It is wrong. Live Postgres, verified via direct LEFT JOIN moments ago: every child table passes with zero orphans and the mother registry gate passes. Do not carry that Explore-agent finding forward as fact.

## What is NOT done — exact spec, already written by the gate itself, not invented by me

Two gates are genuinely unfinished. The tool's own `missing_for_full_gate` fields already describe the work precisely:

**`redis_kafka_clickhouse_truth`:**
- Redis: only route-level read-through proof on the routes that explicitly call `redis_read_through_json` (6 routes as of today, up from 1 yesterday). Not a full Suite-wide cache. `missing_for_full_gate` on the redis block names which routes still bypass it.
- Kafka/Redpanda: producer + a local-lock consumer (`read_api._annotation_run_worker`) exist and are proven (`local_drain_proven: true`), but there is no long-running `consumer_status=running` broker-side executor. Gate text: "No long-running Kafka/Redpanda consumer_status=running proof is exposed; local drain is append-only proof only."
- ClickHouse: `mirror_status: "telemetry_only"`. Only API-request telemetry lands there. No Palimpsest analytical mirror job, no outbox/CDC, no high-water mark for a real mirror.

**`global_cost_latency_cpu_ledger`:** this is Pratik's "latencies across the board, cost/token consumption, processor extent" requirement from the start of this audit. Current state per the gate's own `missing_for_full_gate`:
- cost: "No single durable event schema yet captures cost by feature, page, workflow, model, and actor/user for every Suite AI request." (Annotation-specific cost tracking is real and good — `annotation_cost_latency_by_run_model`, `annotation_spend_ledger` — but it only covers annotation, not every AI request across the product.)
- cpu: "Future action CPU/RSS samples are recorded on start/status polling/end; historical actions and unpolled intervals do not have full process extent." (Coarse, not per-request.)
- latency: "Endpoint latency exists and annotation model latency exists, but workflow/model/user latency is not global across all actions."

**Do not build a new parallel ledger system for this.** `global_telemetry_ledger_v0` already exists (`coverage_status: "partial"`, 437 events across 6 sources: action_json_history, action_resource_sample, aichat_model_usage, annotation_palimpsest_event, read_api_request_latency, runtime_process_snapshot). The work is widening this existing schema's sources and coverage, not inventing a second one. Check `backend/api/runtime_optional.py` / wherever `global_telemetry_ledger_v0` is currently assembled before writing anything new.

## Annotation versioning — data passes, UI is the open item

`annotation_metadata_labeling_versioning` gate passes at the data/API level: `save_as_version_code_path_present`, `versioned_rows_visible`, real `annotation_version` ids (not "ver1"/"ver2" strings), `current_version_id`/`version_count`/`has_history`/`versions[]` fields all present and wired in `frontend/suite.html` (`__version`, `__version_id`, `__version_history` columns). Pratik has separately said the UI cannot handle multiple versions well yet and gets messy when annotation is re-run. That is a UI/UX problem, not a data problem — the gate passing does not mean the UI experience is good. Verify by actually loading the annotation page and triggering a second version on a lane with existing annotation before claiming this is closed.

## Other findings from this pass, not yet acted on

1. **Codebase size:** ~55,209 lines across 153 files (backend + frontend, excluding venv/data/archive). `backend/api/read_api.py` alone is 17,454 lines — 31.6% of the entire codebase in one file, and bigger than all 13 `backend/children/*` folders combined (13,112 lines). 8 of 13 child-table folders are 43-46 lines each (just lane/latency registration stubs) — their real logic lives centrally in `read_api.py`/`manager.py`, not with their own type. This is the concrete root of "the agent keeps forgetting the codebase." No file was split in this pass — that is a real, separate, higher-risk refactor that needs its own careful pass, not something to rush alongside a live-data identity audit.
2. **44 articles is correct, not a bug.** The `articles` lane has exactly two source lanes registered, both pointing at Pratik's own `pratikr` site (`/Users/p/Desktop/main/pratikr/frontend/src/lib/articles.ts` and its public feed JSON). It is not a general news scraper. 44 = however many articles exist on pratikr.com right now.
3. **Agent Ops contamination is real.** `agent-ops/AGENT_OPS.md` and `agent-ops/research.md` both contain references to other, non-Suite side projects (matched emailagent/compareanswers-adjacent paths). 733 of 934 `research.md` sections (78%) are Suite/Palimpsest-specific. `/Users/p/Desktop/main/pratikr/docs/2026-06-28-agent-handoff.md` references back into `Desktop/suite/agent-ops`, confirming other projects are meant to use this hub too. Because `agent-ops/` physically lives inside `suite/`, and Suite work dominates the shared canonical files, the "generic multi-project hub" is functionally almost all Suite noise now. Not fixed in this pass — moving/splitting these files is a real decision (what belongs where) that should not be made unilaterally without Pratik confirming the split, given how strongly he has emphasized single canonical files.
4. **Duplicate folder:** `agent-ops/agent-ops/` (nested, self-referential, holds only a stray `plans/` dir) still exists as of this pass. Not deleted — flagged only, since deleting isn't this session's call to make silently.

## Do not break (already-declared contract, respected in this patch)

Per `AGENTS.md` (root) and `agent-ops/AGENTS.md`: Postgres/Palimpsest stays source of truth; Redis is derived-cache-only with mandatory fallback; Kafka is orchestration/replay, not a UI shortcut; ClickHouse (if extended) must stay an analytical mirror, never row-identity owner; normal product UI reads father, child reads must stay visibly labeled; no fake/hardcoded UI data; reuse shared render patterns. This patch added one read-only, cache-wrapped, clearly-labeled admin endpoint. It does not change any existing route's behavior, does not touch UI, does not touch identity/schema, does not start paid annotation.

## Next for Codex (in priority order)

1. Widen `global_telemetry_ledger_v0` coverage (cost by feature/page/workflow/model/actor across every AI request, not just annotation; per-action CPU/RSS for the full action lifecycle, not just start/status/end polling points) until `global_cost_latency_cpu_ledger` gate passes.
2. Build a real Kafka/Redpanda consumer with `consumer_status=running`, not just local-lock drain proof, per the idempotency/lock-scope/retry/dead-letter requirements already written in `AGENTS.md`.
3. Widen Redis route coverage beyond the current 6 routes; build the Postgres->ClickHouse outbox/CDC mirror job (currently telemetry-only).
4. Live-verify the annotation-version UI specifically (load the page, trigger a second version on a lane that already has annotation, screenshot it) before telling Pratik it's fixed — the gate passing is not sufficient proof here.
5. Do not re-litigate the child/mother/father identity question — it is proven PASS live as of this note. Spend time on the two gates above instead.
