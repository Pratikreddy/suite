# 2026-06-30 Palimpsest Mirror, Redis, Kafka Execution Ledger

This ledger is for the correction pass after the Palimpsest mirror audit.

Rule for this file: only strike an item when it has live DB/API/test proof. If a
task is partial, it stays open and says exactly what is partial.

## Core Contract

Children may store multiple technical/evidence rows per logical data item.
Palimpsest must expose the compressed product row that outside readers consume:
one logical data item, one strong Palimpsest row, with human-readable fields and
structured nested evidence.

Postgres/Palimpsest remains truth. Redis is a rebuildable cache. Kafka-compatible
infrastructure is action/event orchestration. ClickHouse is an analytical
telemetry mirror only.

Current live truth for this docs cleanup: Redis is reachable and derived-cache
only. Kafka/action queue has durable outbox, run intake, status, idempotency, and
local lane locks, but no full broker-consumer executor. ClickHouse is reachable
for API/request telemetry only; it is not a full Palimpsest, cost, UI, or
annotation mirror.

## Priority Tasks

| priority | task | status | proof needed |
|---|---|---|---|
| P0 | ~~Audit whether child rows are linked to Palimpsest~~ | done | Live DB audit: 0 orphan child rows across current child tables |
| P0 | ~~Stop claiming linked children equal clean Palimpsest mirror~~ | done | Incident logged in `agent-ops/MISTAKES.md`; contract doc added |
| P0 | ~~Build verifier for compressed Palimpsest projection by lane~~ | done | `runtime/venv/bin/python -m backend.sync.palimpsest_projection --json` final status `ok` |
| P0 | ~~Fix X projection contract~~ | done | Verifier: `x` compressed_many_to_one, 15621 child rows, 1454 fathers, 0 orphans, 0 missing identity, product projection true |
| P0 | ~~Fix AI-chat projection contract~~ | done | Verifier: `aichats` compressed_many_to_one, 365519 child rows, 6749 fathers, 0 orphans, 0 missing identity, product projection true |
| P0 | ~~Repair existing AI-chat missing mother metadata~~ | done | `backfill-mother --table aichats`: 13948 rows updated, verification ok |
| P0 | ~~Repair legacy Switchboard title-only father projections~~ | done | 30 legacy rows backfilled; current audit after closeout sync: `switchboard` ok, 144 child rows, 144 fathers |
| P0 | Enforce mother/registry identity before father/child writes | partial | Existing verifier catches failures; hard write refusal still needs explicit guard in every writer |
| P0 | ~~Build durable action outbox/intake/status foundation~~ | partial_done | `action_queue.py`, status/drain/produce CLI, local JSONL outbox, Kafka-compatible producer attempt, idempotency, and lane locks exist; full broker-consumer executor is not done |
| P0 | ~~Wire annotation run starts into durable action queue~~ | done | `/api/annotation/run` writes `annotation.run` action intent before worker start; tests prove no paid model call in queue smoke |
| P0 | Allow broker-consumed annotation/action execution | partial | Annotation run intake is queue-backed and lane-locked; full Kafka/Redpanda consumer execution remains future work |
| P1 | ~~Make Redis cache available for measured read surfaces~~ | partial_done | Redis is reachable; newspaper cache has SQL fallback proof; Redis is not blanket-enabled and never owns truth |
| P1 | ~~Update Agent Ops and Switchboard with the earlier correction pass~~ | done | Earlier canonical log + Switchboard task ledger were synced |
| P1 | ~~Update docs/Agent Ops/Switchboard stale truth cleanup~~ | done | Worker B patches reviewed; canonical closeout record written; manager sync inserted 1 `agentops` row and 1 `switchboard` row with clean proof |
| P1 | Capture before/after screenshots for UI-facing fixes | open | Proof images in `agent-ops/proof/` and media lane when requested |
| HOLD | ClickHouse broader mirror | hold | Current ClickHouse reachability is API/request telemetry only; no full Palimpsest/cost/UI/annotation mirror is claimed |
| HOLD | Redpanda branding as final answer | hold | If Kafka is required literally, do not hide Redpanda-compatible implementation |

## Current Live Audit Snapshot

| table | child_rows | distinct_palimpsest_fathers | orphan_rows | child_rows_per_father | exact_1_to_1 |
|---|---:|---:|---:|---:|---|
| x | 15621 | 1454 | 0 | 10.74 | no |
| meetings | 14 | 14 | 0 | 1.00 | yes |
| switchboard | 144 | 144 | 0 | 1.00 | yes |
| agentops | 191 | 121 | 0 | 1.58 | no |
| maps | 169 | 169 | 0 | 1.00 | yes |
| charts | 147 | 147 | 0 | 1.00 | yes |
| aichats | 365519 | 6749 | 0 | 54.16 | no |
| communications | 22 | 22 | 0 | 1.00 | yes |
| articles | 44 | 44 | 0 | 1.00 | yes |
| youtube | 8 | 8 | 0 | 1.00 | yes |
| notes | 0 | 0 | 0 | n/a | n/a - empty/no live row |
| media | 130 | 112 | 0 | 1.16 | no |
| finances | 11502 | 11502 | 0 | 1.00 | yes |

## Runtime Layer Snapshot

| layer | current truth | not claimed |
|---|---|---|
| Redis | Reachable derived cache; current proven use is measured read-through cache with SQL/Palimpsest fallback. | Not durable truth, not required for UI correctness, not blanket cache coverage. |
| Kafka/Redpanda/action queue | Durable local outbox/intake/status exists; annotation run starts write `annotation.run` intent before local worker execution. | No full broker-consumer executor for annotation/action execution. |
| ClickHouse | Reachable for API/request telemetry. | No full Palimpsest, cost, UI-event, annotation, or workflow mirror. |

## Annotation Coverage Snapshot

All configured lanes except `notes` have packet-preview readiness. That means
packets can be previewed for paid annotation; it does not mean the lane is fully
annotated.

| lane | total logical items | annotated | current state |
|---|---:|---:|---|
| x | 1454 | 526 | packet-preview ready, partially annotated |
| charts | 147 | 1 | packet-preview ready, mostly unannotated |
| maps | 169 | 0 | packet-preview ready |
| aichats | 6749 | 0 | packet-preview ready |
| meetings | 14 | 0 | packet-preview ready |
| communications | 22 | 0 | packet-preview ready |
| finances | 11502 | 0 | packet-preview ready |
| media | 112 | 0 | packet-preview ready |
| articles | 44 | 0 | packet-preview ready |
| youtube | 8 | 0 | packet-preview ready |
| switchboard | 144 | 0 | packet-preview ready |
| agentops | 121 | 0 | packet-preview ready |
| notes | 0 | 0 | no_pending_rows |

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

## False/Overstated Claims Ledger

Count-only assistant scan of stored user-message/assistant-claim text; private
bodies were not printed. These counts are warning signals, not proof that each
individual row is wrong.

| claim class | matching rows | current correction |
|---|---:|---|
| Palimpsest mirror/all-data done-ish | 175 | Do not call a lane mirrored/product-ready unless the report states exact 1:1 vs compressed many-to-one, orphan count, identity state, and product projection proof. |
| Source truth | 44 | State whether the source is Palimpsest father, child table/internal, or admin/source-detail exception. Do not collapse those surfaces. |
| Redis done/live | 21 | Redis is reachable and derived-cache only; SQL/Postgres/Palimpsest fallback remains mandatory. |
| Kafka/Redpanda done/live/queue | 9 | Durable outbox/intake/status and local lane locks exist; full broker-consumer action execution is not done. |
| ClickHouse done/live | 0 | No broad done/live claim was found in this scan, and no broad mirror should be inferred; current reachability is API/request telemetry only. |
| Annotation ready/done | 371 | Packet-preview ready is not annotated/done. Use per-lane total/annotated counts above. |
| All 12 covered/synced | 22 | Child coverage is current for the audited lanes, but `notes` has no live rows and many lanes are many-to-one or unannotated. |
| Screenshot/media proof | 1139 | Screenshot/media proof is evidence for a checked surface only; it is not completion proof for the data contract. |
| Explicit not-claimed caveat | 1 | Caveats must live next to every status claim for cache, queue, mirror, annotation, and proof coverage. |

## Agent Split

| agent | owner | task |
|---|---|---|
| Worker A | code/runtime truth | Projection/action-queue code and tests; not edited by this docs cleanup |
| Worker B | docs/Agent Ops/Switchboard truth cleanup | Stale docs/ledgers, false-claim ledger, Switchboard task entry; no backend/frontend code |
| Manager | integration/proof | Review patches and run affected sync after integration if needed |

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
