# Runtime action queue/cache status - 2026-06-30

## Scope implemented

| Area | Current status |
|---|---|
| Source of truth | SQL/Postgres/Palimpsest remains truth. Queue and Redis helpers do not own durable business data. |
| Redis | Existing newspaper cache path keeps SQL/API fallback on miss/down and now has a targeted fallback test. |
| Kafka-compatible events | `backend/sync/action_queue.py` can produce action events to a Kafka-compatible broker when reachable and always records a local JSONL outbox event. |
| Redpanda labeling | Local compose/rpk support is labeled Kafka-compatible and explicitly notes Redpanda when that producer path is used. |
| Local outbox | Default path is `runtime/events/action-queue.jsonl`; records are append-only JSONL with idempotency and status changes. |
| Consumer/drain | `action-queue-drain` consumes local queued events by appending `consumed` records under per-lock-scope fcntl locks. It does not execute paid annotation or mutate Palimpsest rows. |
| Status | `action-queue-status` reports produced/queued/consumed/dead_letter/duplicate counts from the latest action states. |

## Event schema

Action queue events use `suite-action-event-v1` and require:

| Field | Meaning |
|---|---|
| `action_id` | Stable action id derived from idempotency key unless supplied. |
| `action_type` | Action family, such as `annotation.run` or `sync.table`. |
| `lane` / `type` | Lane/type key; both are present for compatibility. |
| `idempotency_key` | Prevents duplicate queueing of the same action intent. |
| `lock_scope` | Per-lane/per-run concurrency guard; unrelated lanes do not share one global lock. |
| `status` | `queued`, `consumed`, `dead_letter`, or `duplicate`; Kafka producer acknowledgement is delivery metadata, not execution. |
| `created_at` | UTC enqueue timestamp. |

## Commands

```bash
python backend/sync/manager.py action-queue-status --json
python backend/sync/manager.py action-queue-drain --limit 10 --json
python backend/sync/manager.py action-queue-produce --action-type sync.table --lane media --payload-json '{"table":"media"}' --json
```

`action-queue-drain` is intentionally safe: it records local consumer progress
only. Real action executors need a later explicit integration step per action
family.

## Honest gaps

| Gap | Current truth |
|---|---|
| Full Kafka action execution | Not complete. Producer delivery can be attempted, but broker consumer execution is not asserted. |
| Postgres action outbox table | Not added. The implemented durable fallback is local append-only JSONL to avoid hidden schema changes. |
| Annotation API queueing | Not wired into the UI/API action start path in this pass because UI/API files were outside the allowed write set. Existing annotation code already limits one active run per lane. |
| Paid annotation | Not run by this queue or its tests. |
| Infrastructure | No Redis, Kafka, Redpanda, or ClickHouse install/reload was performed. |
