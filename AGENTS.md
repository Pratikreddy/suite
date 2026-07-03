# Suite Agent Instructions

## Canonical Data Contract

- Postgres is the durable runtime database.
- `palimpsest` is the father timeline/search/product spine.
- `suite_data_registry` is the mother/control table for row types, source lanes,
  consumption lanes, IDs, privacy, and cardinality.
- Typed child tables are ingest/source-detail/admin evidence stores. Normal
  product UI should read Palimpsest father projections unless a child read is
  explicitly labeled as an admin/source-detail exception.
- No durable row should sit in a father or child table without registry-derived
  identity: type, source, mother/control id, father `palimpsest_id`, and
  type-local stable data id where applicable.

## Redis / Cache Contract

- SQL/Postgres remains the source of truth.
- Redis is LIVE (docker `suite-infra-redis-1`, port 6379, managed by
  `./start.sh infra-start`) and is a derived read-model cache only.
- The fast path is:

```text
source/action -> Postgres/Palimpsest truth -> derived Redis cache -> API -> UI
```

- The required fallback path is:

```text
Redis miss/down/stale -> API reads Postgres/Palimpsest directly
```

- Never write business truth only to Redis.
- Never make UI correctness depend on Redis being warm.
- Cache keys must include source/version/freshness metadata so stale values can
  be detected and bypassed.
- Cache contents must be rebuildable from Postgres/Palimpsest without data loss.
- Redis is appropriate for derived status snapshots, recent activity,
  expensive read summaries, time-series windows, and UI-ready card/list payloads.
- Redis is not appropriate for durable annotation rows, source facts, payments,
  finance transactions, meeting artifacts, chat content, or system-of-record IDs.

## Kafka / Orchestration Contract

- Redpanda is LIVE (docker `suite-infra-redpanda-1`, kafka port 9092/19092,
  managed by `./start.sh infra-start`) for ordered action orchestration and
  event replay on topic `suite.actions.events`.
- Exactly ONE tracked consumer runs (`backend/sync/action_consumer.py`, group
  `suite-action-consumer`, managed by `./start.sh` as `action-consumer`). It
  proves broker delivery/locking only; it does NOT execute actions
  (`full_kafka_executor=false` everywhere). Do not start ad-hoc consumers in
  the same group: with one partition a second member steals the partition and
  the tracked heartbeat silently reads consumed_count=0 (live incident
  2026-07-02, 4 zombie members). The consumer purges stale in-container rpk
  members for its group at startup.
- Killing a host-side `docker exec` client does NOT kill the rpk process
  inside the container - never "clean up" consumers that way.
- Parallel heavy writers need idempotency keys, lock scope, retries,
  dead-letter behavior, and Palimpsest event packets before bulk use.
  Duplicate idempotency keys are suppressed with a `dup_*` marker event that
  must never re-claim the original key (Postgres partial unique index).
- Lock scope uses `fcntl.flock`: ownership is per-process (same-process
  relock succeeds by design); the contract protects cross-process conflicts.

## ClickHouse / Analytics Mirror Contract

- ClickHouse is disabled in the current Suite runtime. Do not start, probe,
  schedule, or mark ClickHouse work done without explicit user approval.
- If approved later, ClickHouse may only be an analytical serving mirror over
  Palimpsest/Postgres, never the durable write system.
- Current analytics and product UI must use Postgres/Palimpsest truth with Redis
  as a derived cache and Kafka/Redpanda as action orchestration.

## UI / Card Contract

- UI must be dynamic and data-backed. No fake balances, fake counts, or stale
  hardcoded card totals.
- Buttons must update selected state immediately, then show loading state, then
  fill data from the API.
- Cards must not spill text outside their boxes. Use snippets, line clamps,
  read-more, scrollable fixed boxes, and column pickers for table-like views.
- Cards should state the data source when it matters:
  `source: palimpsest father` or `source: child table/internal`.
- Reuse shared card/list/table rendering patterns instead of one-off layouts.
- Screenshots/proof for UI changes should be stored under `agent-ops/proof/`
  and, when requested, ingested into the media lane.

## Verification

- For backend changes, run syntax checks and live endpoint probes before
  reporting done.
- For frontend changes, run script syntax checks and screenshot the affected UI.
- For docs/Agent Ops/Switchboard closeouts, update the canonical docs/ledger and
  run explicit sync only for the affected lanes when database projection is
  needed.
- Do not start paid annotation, reload services, install infrastructure, or push
  commits unless the current request authorizes that scope.

## Active build notes (2026-07-03)
- English-compression + facets plan (task list, statuses, unknowns):
  `documentation/2026-07-03-english-compression-facets-plan.md`. Facet dossiers live in
  `data/father/facets/` (regenerate: `runtime/venv/bin/python backend/father/facets.py --write`;
  custom topics in `runtime/facets/topics.json`). X pipeline v2 + Signals notes:
  `documentation/2026-07-03-x-pipeline-v2-upgrade.md`.
