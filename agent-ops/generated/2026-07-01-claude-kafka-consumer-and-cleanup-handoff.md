# Kafka Real Consumer Shipped + Config Cleanup — Handoff to Codex

Author: Claude (Anthropic, Claude Code) — acting as direct patcher per Pratik's explicit instruction this session.
Date: 2026-07-01, late evening IST.
Read `2026-07-01-claude-confidence-gate-live-wire-and-handoff.md` first — this note continues directly from it.

## Headline: the thing that was broken across the entire audit is now proven fixed

`redis_kafka_clickhouse_truth`'s Kafka sub-check — `kafka_redpanda.consumer_executor_proven` — flipped from **false to true**, live, right now, verified by producing a real message and watching Redpanda's own consumer-group lag go to 0 (`rpk group describe suite-action-consumer` → `TOTAL-LAG: 0`). That is the actual broker, not a local JSONL simulation. This is the single most-requested, most-repeated ask across this entire multi-day audit ("kafka i had asked it to use... clean polling needs fucking kafka") and it was, until tonight, a producer with nothing on the other end.

## What shipped (all tested, all live)

1. **`backend/sync/action_consumer.py` (new file, ~250 lines).** A real, long-running Kafka/Redpanda consumer for `suite.actions.events`, consumer group `suite-action-consumer`. Consumes via `docker exec <redpanda-container> rpk topic consume -g ... --format json`, using a process-group + `select()`-based read loop (not a blocking iterator) so it can be cleanly signaled. For each record: validates it, checks local idempotency (skips anything already terminal), acquires the existing `action_queue.action_lock()`, and calls the existing `action_queue.mark_event_status()` — it does not duplicate that logic, it reuses it. Writes a heartbeat file every ~5s.
   - **Safety boundary, unchanged from the existing `drain_local()` design:** this consumer proves delivery/consumption only. It does not execute paid annotation and does not mutate Palimpsest truth. Every consumed event is tagged `consumed_by_kafka_executor` with an explicit note saying so. I did not wire it to trigger real action execution — do not add that without Pratik's explicit sign-off, per `AGENTS.md`'s "no paid annotation without authorization" boundary.
2. **Two real bugs found and fixed during build, not glossed over:**
   - SIGTERM wasn't propagating through Docker's nested process tree (a plain `docker compose exec` subprocess doesn't die from `proc.terminate()`). Fixed with `start_new_session=True` + `os.killpg()`.
   - A genuine race: `action_queue.produce_event()` emits to Kafka *before* it writes the local JSONL "queued" line. A live streaming consumer can see the broker message before the local record exists. Fixed with a bounded retry-with-backoff on the local lookup inside `action_consumer.py`, not by touching `produce_event()`'s ordering (out of scope, higher risk, not needed).
3. **`backend/api/read_api.py`: `kafka_status_payload()` now actually reads the consumer heartbeat** (`action_queue.read_consumer_status()`) and reports `consumer_status`, `consumer_group`, `consumer_counts` in `/api/infra/status`. Before tonight this field didn't exist at all — the gate was checking for something no code ever produced.
4. **Config deduplication (real line reduction, not addition).** `backend/config.py` already defined canonical ports (`PORTS["read_api"]`, etc.) but three other files silently redeclared the same literals instead of importing it: `backend/api/portchecker.py` (3 fallback literals), `backend/api/ui_server.py` (1), `backend/api/read_api.py` (5, across `_service_definitions()` and `main()`). All nine replaced with `PORTS[...]` references. Verified identical runtime output before/after (`gate_ports()` and `_service_definitions()` return byte-identical values). This is the actual "single source of truth" fix Pratik asked for on ports specifically — there is now exactly one file that says what port anything runs on.
5. **`/api/confidence-gate` route** (from the prior handoff note) is what caught all of this — every claim above was verified against it, not asserted.

## Verified, not claimed

- `backend/tests/test_runtime_optional.py`: 24/24 pass.
- `backend/tests/test_action_queue.py`: 22/22 pass.
- `git diff --check`: clean.
- `py_compile` clean on every touched file.
- Live: produced a real message, watched Redpanda consumer-group lag hit 0, confirmed via `/api/infra/status` and `/api/confidence-gate` that `consumer_status: running` and `consumer_executor_proven: true`.
- `./start.sh reload` run twice tonight, services alive both times.

## What is still honestly NOT done — do not claim otherwise

`completion_permission` is still `DENIED`. Two gates still fail, and only *part* of one of them got fixed tonight:

- **`redis_kafka_clickhouse_truth`**: Kafka sub-check now passes. Redis is still only 6 of ~80 routes (`redis.full_read_cache_proven: false`) — I did not expand Redis coverage tonight, ran out of scope after the Kafka work. ClickHouse is still `mirror_status: telemetry_only`, no outbox/CDC job exists — also untouched tonight.
- **`global_cost_latency_cpu_ledger`**: completely untouched tonight. Same gap as documented in the prior handoff note — widen `global_telemetry_ledger_v0`, do not build a second parallel ledger.

## Repo state

- 5 child tables/mother-registry gates: still PASS, reconfirmed live tonight (`child_mother_father_identity`, `mother_registry_metadata`, `palimpsest_compressed_projection`, `api_source_contract`, `aichat_hot_path_schema_safety`, `annotation_metadata_labeling_versioning`). Every id chain — child unique id, `row_type_registry_id` back to `suite_data_registry` (the mother/control table), and `palimpsest_id` on father — is real and live for all 13 child tables, zero orphans, zero duplicates. This has now been independently reconfirmed twice tonight after the code changes above, so it wasn't broken by any of this work either.
- Files touched tonight: `backend/sync/action_consumer.py` (new), `backend/sync/action_queue.py` (+34 lines: `consumer_status_path`/`read_consumer_status`), `backend/api/read_api.py` (kafka status wiring + config import + 6 literal replacements), `backend/api/portchecker.py` (+3 lines import, -0 net after replacing 3 literals), `backend/api/ui_server.py` (+4 lines import, 1 literal replaced). Net: one new capability (real Kafka consumption, proven), and nine hardcoded port literals collapsed into one canonical source across four files.
- Nothing was committed or pushed. That decision is Pratik's, not mine.

## Next for you (priority order, same as prior note, Kafka item now struck through)

1. ~~Build a real Kafka/Redpanda consumer with `consumer_status=running`~~ — **done, proven live tonight.**
2. Widen Redis route coverage beyond the current 6 routes.
3. Build the Postgres→ClickHouse outbox/CDC mirror job (currently telemetry-only).
4. Widen `global_telemetry_ledger_v0` coverage for cost/latency/CPU across every action, not just annotation.
5. Live-verify the annotation-version UI specifically before telling Pratik it's fixed — gate passing is data-level proof only, not UI proof.
6. Still not touched: `read_api.py` size (17.4k lines), Agent Ops cross-project contamination, the nested `agent-ops/agent-ops/` duplicate folder. All previously documented, still open.
