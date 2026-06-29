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
- Redis, if added, is a derived read-model cache only.
- The expected fast path is:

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

- Kafka-compatible infrastructure, likely local Redpanda if approved later, is
  for ordered action orchestration and event replay.
- Do not install Kafka, Redpanda, or Redis without explicit approval.
- Parallel heavy writers need idempotency keys, lock scope, retries,
  dead-letter behavior, and Palimpsest event packets before bulk use.

## ClickHouse / Analytics Mirror Contract

- ClickHouse, if added, is an analytical serving mirror over Palimpsest/Postgres,
  not the durable write system.
- Use ClickHouse for high-volume append/query workloads: events, costs,
  latency, UI interactions, action history, annotation telemetry, route logs,
  newspaper/source aggregation, and dashboard slice-and-dice.
- Do not use ClickHouse for canonical row writes, row identity ownership,
  finance truth, annotation truth, or source ingestion truth.
- The expected analytical fast path is:

```text
Postgres/Palimpsest truth -> event/outbox or CDC -> ClickHouse mirror -> API -> UI
```

- The required fallback is:

```text
ClickHouse unavailable/stale/missing -> API reads Postgres/Palimpsest directly
```

- ClickHouse rows must carry enough source/version metadata to reconcile back to
  Palimpsest: `palimpsest_id`, source lane, event id, generated_at, schema
  version, and mirror high-water mark.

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
