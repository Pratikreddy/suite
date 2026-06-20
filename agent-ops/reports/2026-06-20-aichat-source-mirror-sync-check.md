# AI Chat Source Mirror Sync Check - 2026-06-20

## Scope

Implemented the first registry-backed typed child-table mirror for AI Chat:

- `suite_data_registry` is the universal control/contract table.
- `palimpsest` remains the parent timeline spine.
- `aichats` is the first one-to-many typed child implementation.
- No six AI Chat mirror tables were created.
- No raw source export files, JSONL source files, or DB dumps are committed.

## Backups

| Backup | Path |
|---|---|
| Before-count/schema JSON | `/Users/p/Desktop/suite-backups/before-aichat-sync-20260620T164236Z.json` |
| Postgres custom dump | `/Users/p/Desktop/suite-backups/suite-before-aichat-sync-20260620T164241Z.dump` |

## DB Before/After

| Metric | Before | After | Status |
|---|---:|---:|---|
| public base tables | 13 | 14 | `suite_data_registry` added |
| total base columns | 265 | 335 | expected schema expansion |
| palimpsest rows | 6055 | 6271 | +216 AI chat/session parent rows |
| aichats rows | 3240 | 269311 | typed rows added |
| suite_data_registry rows | 0 | 161 | seeded |
| switchboard rows | 101 | 101 | preserved |
| x rows | 1359 | 1359 | preserved |
| agentops rows | 70 | 70 | preserved |
| meetings rows | 13 | 13 | preserved |
| communications rows | 2 | 2 | preserved |

## Aichats Row Types

| row_type | rows |
|---|---:|
| chat | 3253 |
| message | 139361 |
| model_usage | 3257 |
| token_receipt | 36038 |
| tool_call | 87402 |

## Source Lane Counts

| source_lane_id | rows | chats | messages | token_receipts | earliest | latest | missing IDs |
|---|---:|---:|---:|---:|---|---|---:|
| chatgpt_web | 102616 | 2779 | 85115 | 0 | 2023-12-24 | 2026-05-27 | 0 |
| claude_local | 37873 | 56 | 16882 | 11285 | 2026-05-28 | 2026-06-19 | 0 |
| claude_web | 5145 | 257 | 4631 | 0 | 2024-05-21 | 2026-05-09 | 0 |
| codex_local | 123677 | 161 | 32733 | 24753 | 2025-08-25 | 2026-06-20 | 0 |

Artifacts by lane:

| source_lane_id | artifacts | degraded rows | error rows |
|---|---:|---:|---:|
| chatgpt_web | 28 | 0 | 0 |
| claude_local | 66 | 0 | 0 |
| claude_web | 1 | 0 | 0 |
| codex_local | 161 | 0 | 0 |

## Duplicate And ID Checks

| Check | Count | Status |
|---|---:|---|
| missing aichat_id | 0 | pass |
| missing row_type | 0 | pass |
| missing source_lane_id | 0 | pass |
| missing source_record_id | 0 | pass |
| duplicate aichat_id groups | 0 | pass |
| message/token rows missing aichat_chat_id | 0 | pass |
| orphan child rows | 0 | pass |
| duplicate weak source-key groups | 4652 | classified |
| duplicate groups with source_artifact_id + aichat_chat_id included | 0 | pass |

Weak source-key groups were caused by diagnostic grouping that omitted chat/artifact scope. `aichat_id` is the deterministic idempotency key. Reruns should upsert by `aichat_id`, not by the weak source-key tuple.

| row_type | source_lane_id | duplicate groups | max group size | likely reason |
|---|---|---:|---:|---|
| message | claude_local | 2084 | 6 | weak diagnostic key omitted chat/artifact scope |
| token_receipt | claude_local | 1436 | 6 | weak diagnostic key omitted chat/artifact scope |
| tool_call | claude_local | 1119 | 6 | weak diagnostic key omitted message/chat scope |
| message | chatgpt_web | 9 | 2 | repeated source ids across export context |
| model_usage | claude_local | 4 | 3 | synthetic model rows need chat scope |

## Palimpsest Linkage

| Check | Count | Status |
|---|---:|---|
| aichats rows missing palimpsest_id | 0 | pass |
| chat rows missing palimpsest_id | 0 | pass |
| message rows missing palimpsest_id | 0 | pass |
| token rows missing palimpsest_id | 0 | pass |
| aichats rows whose palimpsest_id has no parent | 0 | pass |
| palimpsest agent_session rows without aichats chat row | 203 | classified |

The 203 gap is old `ai_chat/search_documents` projection rows, not missing chat/session parents.

| source_system | source_table | feature_key | tool_key | count | likely explanation |
|---|---|---|---|---:|---|
| ai_chat | search_documents | ai_chat_ingest | assistant_usage_index | 203 | old private message/token projection rows |

## Constraint Proof

| child_table | UNIQUE(palimpsest_id)? | Status |
|---|---|---|
| aichats | no | expected one-to-many |
| x | yes | preserved |
| meetings | yes | preserved |
| switchboard | yes | preserved |
| agentops | yes | preserved |
| maps | yes | preserved |
| charts | yes | preserved |
| communications | yes | preserved |
| articles | yes | preserved |
| youtube | yes | preserved |
| notes | yes | preserved |
| media | yes | preserved |

`aichats` still has:

- primary key on `aichat_id`
- foreign key to `palimpsest(palimpsest_id)`
- index on `palimpsest_id`
- indexes on typed-row query paths

## Forbidden Table Check

These tables do not exist:

- `aichat_sources`
- `aichat_sync_runs`
- `aichat_source_artifacts`
- `aichat_chats`
- `aichat_messages`
- `aichat_token_receipts`
- `aichat_records`

## API Temp-Port Proof

Temp service ran from this worktree on port `8894`; live `8790` was not touched during this proof.

| Endpoint | Result |
|---|---|
| `/api/health` | HTTP 200 JSON |
| `/api/switchboard/task-ledger` | HTTP 200 JSON, 101 rows |
| `/api/search/newspaper?limit=8` | HTTP 200 JSON, 6 sections |
| `/api/data/table?table=aichats&limit=5` | HTTP 200 JSON, row_count 269311 |
| `/api/palimpsest/observability` | HTTP 200 JSON, source_lane_health present |

## Raw Safety

| Check | Result |
|---|---|
| raw source export files staged | no |
| source JSONL files staged | no |
| DB dump files staged | no |
| runtime raw dumps staged | no |
| assistant private index JSON staged | no |
| message text committed to Git | no |

Message/content text is stored only in local Postgres rows created by the approved sync, not in this repository.

## Known Risks Left

| Risk | Severity | Next action |
|---|---|---|
| Live `8790` still needs controlled reload to use fixed read API code | high | reload Suite services from `main` after commit/push |
| AI Chat sync script is large | medium | keep as explicit one-shot command; do not run automatically |
| Weak duplicate source-key diagnostic is misleading without chat/artifact scope | medium | use `aichat_id` or include `source_artifact_id + aichat_chat_id` |
| 203 old projection rows remain parent-only | low | leave as historical projections unless a cleanup task is approved |

