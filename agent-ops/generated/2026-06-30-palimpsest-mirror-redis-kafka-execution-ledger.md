# 2026-06-30 Palimpsest Mirror, Redis, Kafka Execution Ledger

This ledger is for the correction pass after the Palimpsest mirror audit.

Rule for this file: only strike an item when it has live DB/API/test proof. If a
task is partial, it stays open and says exactly what is partial.

## Core Contract

Children may store multiple technical/evidence rows per logical data item.
Palimpsest must expose the compressed product row that outside readers consume:
one logical data item, one strong Palimpsest row, with human-readable fields and
structured nested evidence.

Postgres/Palimpsest remains truth. Redis is a rebuildable cache. Kafka is an
action/event queue. ClickHouse is not part of this correction pass unless
explicitly re-approved.

## Priority Tasks

| priority | task | status | proof needed |
|---|---|---|---|
| P0 | ~~Audit whether child rows are linked to Palimpsest~~ | done | Live DB audit: 0 orphan child rows across current child tables |
| P0 | ~~Stop claiming linked children equal clean Palimpsest mirror~~ | done | Incident logged in `agent-ops/MISTAKES.md`; contract doc added |
| P0 | ~~Build verifier for compressed Palimpsest projection by lane~~ | done | `runtime/venv/bin/python -m backend.sync.palimpsest_projection --json` final status `ok` |
| P0 | ~~Fix X projection contract~~ | done | Verifier: `x` compressed_many_to_one, 15621 child rows, 1454 fathers, 0 orphans, 0 missing identity, product projection true |
| P0 | ~~Fix AI-chat projection contract~~ | done | Verifier: `aichats` compressed_many_to_one, 365519 child rows, 6749 fathers, 0 orphans, 0 missing identity, product projection true |
| P0 | ~~Repair existing AI-chat missing mother metadata~~ | done | `backfill-mother --table aichats`: 13948 rows updated, verification ok |
| P0 | ~~Repair legacy Switchboard title-only father projections~~ | done | 30 legacy rows backfilled; verifier: `switchboard` ok, 141 child rows, 141 fathers |
| P0 | Enforce mother/registry identity before father/child writes | partial | Existing verifier catches failures; hard write refusal still needs explicit guard in every writer |
| P0 | ~~Build Kafka-compatible local consumer/drain queue foundation~~ | done | `action_queue.py`, status/drain/produce CLI, tests 16/16; local JSONL outbox plus Kafka-compatible producer attempt |
| P0 | ~~Wire annotation run starts into durable action queue~~ | done | `/api/annotation/run` writes `annotation.run` action intent before worker start; tests prove no paid model call in queue smoke |
| P0 | Allow broker-consumed annotation/action execution | partial | Annotation run intake is queue-backed and lane-locked; full Kafka/Redpanda consumer execution remains future work |
| P1 | ~~Make Redis cache available for measured read surfaces~~ | partial_done | Newspaper cache has SQL fallback test; not blanket-enabled across all endpoints |
| P1 | ~~Update Agent Ops and Switchboard with this correction pass~~ | done | Canonical log + Switchboard task ledger + explicit sync completed |
| P1 | Capture before/after screenshots for UI-facing fixes | open | Proof images in `agent-ops/proof/` and media lane when requested |
| HOLD | ClickHouse broader mirror | hold | User said ClickHouse later; do not expand now |
| HOLD | Redpanda branding as final answer | hold | If Kafka is required literally, do not hide Redpanda-compatible implementation |

## Current Live Audit Snapshot

| table | child_rows | distinct_palimpsest_fathers | orphan_rows | child_rows_per_father | exact_1_to_1 |
|---|---:|---:|---:|---:|---|
| x | 15621 | 1454 | 0 | 10.74 | no |
| meetings | 14 | 14 | 0 | 1.00 | yes |
| switchboard | 141 | 141 | 0 | 1.00 | yes |
| agentops | 188 | 118 | 0 | 1.59 | no |
| maps | 169 | 169 | 0 | 1.00 | yes |
| charts | 147 | 147 | 0 | 1.00 | yes |
| aichats | 365519 | 6749 | 0 | 54.16 | no |
| communications | 22 | 22 | 0 | 1.00 | yes |
| articles | 44 | 44 | 0 | 1.00 | yes |
| youtube | 8 | 8 | 0 | 1.00 | yes |
| notes | 0 | 0 | 0 | 0.00 | yes |
| media | 130 | 112 | 0 | 1.16 | no |
| finances | 11502 | 11502 | 0 | 1.00 | yes |

## Asked-Repeatedly Evidence Snapshot

Count-only scan of stored `aichats` user messages; private bodies were not
printed.

| evidence phrase class | matching user message rows |
|---|---:|
| palimpsest mentioned | 1819 |
| read + palimpsest | 739 |
| all + data + palimpsest | 426 |
| exist + palimpsest | 427 |
| palimpsest + child | 257 |
| palimpsest + child + father | 55 |
| mother + father + child | 46 |
| literal 2x | 100 |
| mirror | 214 |
| mirror + every | 82 |
| every + child | 129 |

## Agent Split

| agent | owner | task |
|---|---|---|
| Worker A | Palimpsest projection contract | Verifier, X/AI-chat compressed projection helpers, tests, contract docs |
| Worker B | Redis/Kafka/action queue | Queue abstraction, producer/consumer/drain/status, per-lane idempotency/locks, Redis fallback tests |
| Manager | integration/proof | Review patches, run tests, screenshots when UI affected, update Agent Ops/Switchboard, close agents |

## Verification After Repair

| check | command | result |
|---|---|---|
| Backend compile | `runtime/venv/bin/python -m py_compile backend/sync/palimpsest_projection.py backend/sync/action_queue.py backend/sync/manager.py backend/tests/test_palimpsest_projection.py backend/tests/test_action_queue.py backend/tests/test_runtime_optional.py` | passed |
| Projection tests | `runtime/venv/bin/python backend/tests/test_palimpsest_projection.py` | 12 passed, 0 failed |
| Action queue tests | `runtime/venv/bin/python backend/tests/test_action_queue.py` | 19 passed, 0 failed |
| Annotation queue integration | `runtime/venv/bin/python backend/tests/test_annotation_queue_integration.py` | 8 passed, 0 failed |
| Redis fallback tests | `runtime/venv/bin/python backend/tests/test_runtime_optional.py` | 12 passed, 0 failed |
| Live projection verifier | `runtime/venv/bin/python -m backend.sync.palimpsest_projection --json` | status `ok` |
| Action queue status | `runtime/venv/bin/python backend/sync/manager.py action-queue-status --json` | status `ok`, queue empty |

## Annotation Queue Intake Addendum

| item | status | evidence |
|---|---|---|
| Durable run intent | done | `annotation_run_post()` calls `action_queue.produce_event(action_type="annotation.run")` before spawning the worker |
| Per-lane lock | done | Worker wraps paid annotation in `action_queue.action_lock("lane:<type>:action:annotation.run")` |
| Duplicate same run protection | done | Duplicate idempotency key returns `already_queued`; same active lane returns `already_running` before enqueue |
| Queue lifecycle | done | Worker marks action `consumed` on local pickup and `dead_letter` on lane-lock/worker failure |
| Paid test safety | done | `test_annotation_queue_integration.py` stubs the worker thread; no model call or annotation write occurs |
| Full broker consumer | not claimed | Queue/run intake is durable; a separate Kafka/Redpanda consumer executor is still future work |
