# DB Observability Source-Lane Build Check

Date: 2026-06-20
Branch: `codex/build-db-observability-source-lanes-20260620`
Base: `51b730283b6628cc10357e46bd1f6b0752cf49e8`

Requested MVP coverage: 100% (5/5 requested build items complete).
Full Pro roadmap coverage: 29% (2/7 plan phases implemented or partially exercised: baseline snapshots and JSON/API projection; later schema, Postgres truth switch, AI Chat materialization, Agent Ops validator, Metabase, and UI phases intentionally not built).

| Plan area | Done/Partial/Not done | Evidence | Files changed |
|---|---|---|---|
| One-shot collector | Done | `runtime/services/suite_observability_collector.py` is 264 lines and runs once from CLI. | `runtime/services/suite_observability_collector.py` |
| Append JSONL snapshots | Done | Run wrote ignored local evidence under `runtime/observability/{route_latency,db_queries,table_storage,source_lanes,system_processes,collector_runs}.jsonl`. | none committed; output is ignored runtime evidence |
| Route latency from read API log | Done | Latest run read 1858 log lines, latest route log at `2026-06-20T10:36:36.560098+00:00`, 9 endpoints summarized. | `runtime/services/suite_observability_collector.py` |
| Postgres query stats | Done | `pg_stat_statements_read=true`, extension available, 15 top statement summaries captured. | `runtime/services/suite_observability_collector.py` |
| Table/storage health | Done | 13 Postgres tables summarized; top rows included `aichats`, `palimpsest`, `x`, `agentops`, `maps`. | `runtime/services/suite_observability_collector.py` |
| Parent-child/orphan counts | Done | Cheap orphan joins use `palimpsest.palimpsest_id`; latest checked child tables returned zero orphan errors. | `runtime/services/suite_observability_collector.py` |
| Source-lane health | Done | 19 lanes summarized from `suite-data-gate.json`, action files, and materialized file facts: 18 live, 1 degraded (`palimpsest.communications`). | `runtime/services/suite_observability_collector.py` |
| Machine accessibility flags | Done | Each lane includes `machine_accessible`, materialized file existence, action count, latest action status, blocker, and lag fields. | `runtime/services/suite_observability_collector.py` |
| System/process snapshot | Done | Uses stdlib `ps` against runtime pid files; no `psutil`. | `runtime/services/suite_observability_collector.py` |
| `/api/palimpsest/observability` source-lane exposure | Done | Added read-only `_latest_source_lane_observability()` projection; helper loaded 19 latest lanes without service restart. | `runtime/services/suite_read_api.py` |
| Build-check report | Done | This report records tests, evidence, scope locks, and coverage. | `agent-ops/reports/2026-06-20-db-observability-build-check.md` |

## Tests And Checks

- `python3 -m py_compile runtime/services/suite_observability_collector.py runtime/services/suite_read_api.py`: passed.
- Collector run: passed with `pg_stat_statements_read=true`, 9 route endpoints, 13 tables, 19 source lanes.
- JSONL raw-payload scan: `raw_payload_key_violations 0`.
- Endpoint helper check: `_latest_source_lane_observability()` returned `available=true`, latest source-lane path, and 19 lanes.
- No live service restart was performed.
- No DB writes or schema changes were performed; Postgres reads use `default_transaction_read_only=on`, SQLite fallback opens `mode=ro`, and only ignored JSONL runtime evidence is written.
- No UI files changed.
- No schema, migration, `suite_db.py`, `suite_bootstrap.py`, AI Chat adapter, or materialization files changed.
- No `CREATE TABLE`, `ALTER TABLE`, `CREATE INDEX`, migration, AI Chat materialization, or Agent Ops intake validator changes are present in the diff.

## JSONL Evidence Samples

- Route latency: top endpoint in the latest sample was `GET /api/palimpsest/actions`, `count=29`, `p50_ms=5277`, `p95_ms=504546`, `max_ms=527712`.
- Table/storage: top tables were `aichats` (`4725` rows, `1756463104` bytes), `palimpsest` (`6028` rows, `975241216` bytes), and `x` (`1359` rows, `25780224` bytes).
- Source lanes: `19` lanes total; `18` live and `1` degraded. The degraded lane is `palimpsest.communications` because the Matrix/Element source is registered with a remaining collector/export blocker.
- Query stats: `pg_stat_statements_available=true`, `pg_stat_statements_read=true`, `top_statement_count=15`.
