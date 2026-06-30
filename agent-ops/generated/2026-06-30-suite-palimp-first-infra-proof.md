# Suite Palimpsest-First Data Flow And Infra Proof - 2026-06-30

## Scope

This is the backend/data proof round for the user request:

- Normal product UI/API reads Palimpsest father projections by default.
- Child-table reads are allowed only for annotation/admin/source-detail exceptions and must be labeled.
- Every durable child row must carry registry/father/source identity.
- Redis is a derived read cache only; SQL/Postgres/Palimpsest remains truth.
- Kafka/Redpanda is an action/event log layer only until a real consumer/executor exists.

No paid annotation, heavy pull, full ingest, infrastructure install, or service restart was performed in this proof round.

## Changes

| file | change |
|---|---|
| `backend/api/read_api.py` | `GET /api/palimpsest/activities?stream=ai_chat` is Palimpsest father-backed by default; child detail requires `source=child` or equivalent. Product search/items now expose father source metadata. Newspaper Redis fallback reports actual cache status instead of always `miss`. |
| `backend/children/aichats/sync.py` | Legacy AI-chat backfill now treats blank `source_event_id` as missing identity and fills it from existing source ids. |
| `backend/tests/test_runtime_optional.py` | Proves Redis unavailable fallback returns live payload and top-level cache status is `unavailable`. |

## All-Lane Palimpsest Projection Audit

Live Postgres audit after the AI-chat identity repair:

| table | child_rows | distinct_child_fathers | joined_fathers | missing_required | orphan_rows | blank_source_event_id |
|---|---:|---:|---:|---:|---:|---:|
| x | 15621 | 1454 | 1454 | 0 | 0 | 0 |
| meetings | 14 | 14 | 14 | 0 | 0 | 0 |
| switchboard | 154 | 154 | 154 | 0 | 0 | 0 |
| agentops | 204 | 134 | 134 | 0 | 0 | 0 |
| maps | 169 | 169 | 169 | 0 | 0 | 0 |
| charts | 147 | 147 | 147 | 0 | 0 | 0 |
| aichats | 401861 | 6788 | 6788 | 0 | 0 | 0 |
| communications | 22 | 22 | 22 | 0 | 0 | 0 |
| articles | 44 | 44 | 44 | 0 | 0 | 0 |
| youtube | 8 | 8 | 8 | 0 | 0 | 0 |
| notes | 0 | 0 | 0 | 0 | 0 | 0 |
| media | 163 | 145 | 145 | 0 | 0 | 0 |
| finances | 11502 | 11502 | 11502 | 0 | 0 | 0 |

Important: the older planning language said 12 child tables. Current Suite has 13 typed child tables because `finances` is present and populated. This report uses current runtime truth.

## User-Style API Flow Checks

Verified on temp API `127.0.0.1:8799` from the patched code:

| check | API call | source_label | surface_kind | result |
|---|---|---|---|---|
| AI chat default product activity | `/api/palimpsest/activities?stream=ai_chat&limit=2` | `source: palimpsest father` | `palimpsest father activities` | 2 rows |
| AI chat child detail exception | `/api/palimpsest/activities?stream=ai_chat&source=child&limit=2` | `source: child table/internal` | `assistant chat child activity detail` | 2 rows |
| X product item | `/api/items?item_type=tweet&limit=1` | `source: palimpsest father` | `palimpsest father items` | 1 row |
| Maps product item | `/api/items?item_type=map&limit=1` | `source: palimpsest father` | `palimpsest father items` | 1 row |
| Media product item | `/api/items?item_type=media&limit=1` | `source: palimpsest father` | `palimpsest father items` | 1 row |
| Search product result | `/api/search?q=ai&limit=1` | `source: palimpsest father` | `palimpsest father search` | 1 row |
| Newspaper cached product projection | `/api/search/newspaper?limit=5` | `source: palimpsest father` | `product father projection` | Redis cache status reported |

Proof screenshot:

- `agent-ops/proof/2026-06-30-suite-trust-gap/34-aichat-activities-father-default.png`

## Redis / Kafka / ClickHouse Status

Verified on temp API `127.0.0.1:8799/api/infra/status`:

| component | status | role | done? |
|---|---|---|---|
| Redis | reachable | read-through cache / fast UI acceleration only; Postgres/Palimpsest remains durable truth | partially, cache layer exists for selected payloads |
| Kafka/Redpanda | reachable | event orchestration log for concurrent Suite actions; not a source-of-truth store | not complete; producer/topic proof only |
| ClickHouse | reachable | analytical/time-series mirror candidate for observability; Postgres/Palimpsest remains truth until mirror jobs are added | not complete; mirror jobs not proven |

Proof screenshot:

- `agent-ops/proof/2026-06-30-suite-trust-gap/35-infra-redis-kafka-status.png`

## Redis Cache Fallback Proof

| check | result |
|---|---|
| `test_newspaper_cache_unavailable_falls_back_to_live_payload` | pass |
| top-level cache status on Redis unavailable | `unavailable`, not fake `miss` |
| UI/API correctness depends on Redis being warm | no for tested newspaper path |
| business truth stored only in Redis | no evidence in this slice |

## Kafka / Parallel Action Proof

| check | result |
|---|---|
| Redpanda TCP probe | reachable |
| topics | `suite.sync.events`, `suite.actions.events` |
| action event idempotency tests | pass |
| lock-scope tests | pass |
| real consumer groups | none found |
| broker executor/consumer | not done |
| generic `drain_local()` behavior | marks consumed only; explicitly does not execute actions |

## Tests

| command | result |
|---|---|
| `runtime/venv/bin/python -m py_compile backend/api/read_api.py backend/children/aichats/sync.py backend/sync/manager.py backend/api/runtime_optional.py` | pass |
| `runtime/venv/bin/python backend/tests/test_runtime_optional.py` | `13 passed, 0 failed` |
| `runtime/venv/bin/python backend/tests/test_action_queue.py` | `19 passed, 0 failed` |
| `git diff --check` | pass |

## Not Done / Not Claimed

| item | status |
|---|---|
| Live `8790` serving the new source-label route behavior | done after commit `4896cc1`; read-api reloaded from PID `30859` to `72950`; live proof screenshot `agent-ops/proof/2026-06-30-suite-trust-gap/36-live-8790-aichat-father-source.png` |
| Full Suite-wide Redis cache for every UI payload | not done |
| Kafka/Redpanda consumer/executor for every heavy action | not done |
| ClickHouse analytical mirror jobs and dashboard reads | not done |
| Full user-style browser E2E for every UI page/card | not done |
| Notes data lane | empty; no source rows to project |
| Repo bloat cleanup | not done; snapshot only |

## Repo Size Snapshot

| path | size |
|---|---:|
| `.git` | 4.4G |
| `data` | 4.0G |
| `runtime` | 690M |
| `agent-ops` | 176M |
| `backend` | 8.7M |
| `frontend` | 216K |
| git pack size | 4.35 GiB |

## Live 8790 Reload Addendum

After commit `4896cc1`, the read API was reloaded without restarting the UI or infra stack.

| check | result |
|---|---|
| old read-api PID | `30859` |
| new read-api PID | `72950` |
| `start.sh status` tracks read-api | yes |
| live `/api/palimpsest/activities?stream=ai_chat&limit=2` | `source_label=source: palimpsest father`, `surface_kind=palimpsest father activities`, 2 rows |
| live `/api/palimpsest/activities?stream=ai_chat&source=child&limit=2` | `source_label=source: child table/internal`, `surface_kind=assistant chat child activity detail`, 2 rows |
| live `/api/infra/status` | Redis reachable, Kafka/Redpanda reachable, ClickHouse reachable, truth contract says Postgres/Palimpsest is durable truth |
| live identity/orphan audit | no bad tables |
