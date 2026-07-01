# 2026-07-01 Suite AI-Chat Hot-Path Maintenance Proof

Status: verified partial repair, not full Suite trust-gap completion.

## Scope

This slice addresses the open P0 risk that a normal AI-chat local pull could
still perform broad maintenance work while a user thinks it is only syncing new
chat rows.

## What Changed

| area | result |
|---|---|
| Normal AI-chat sync | `run_sync()` validates runtime readiness and no longer calls `seed_registry()` or `backfill_existing_aichats()` |
| Schema helper defaults | `ensure_columns`, `ensure_all_child_typed_schema`, and `ensure_aichat_schema` default to validation-only `repair=False` |
| Explicit maintenance | Broad legacy backfill is available only through `--typed-ready --backfill-existing` while writers are idle |
| Read API action | `_start_ai_chat_action()` still calls the manager wrapper without `--typed-ready` or `--repair-schema` |
| Confidence gate | `aichat_hot_path_schema_safety` now checks that normal sync omits registry seed and legacy backfill |

## Live DB Readiness Before Patch

| check | value |
|---|---:|
| AI-chat rows needing legacy backfill | 0 |
| `suite_data_registry` aichats table rows | 1 |
| `suite_data_registry` aichats row_type rows | 8 |
| `suite_data_registry` aichats source_lane rows | 5 |
| `suite_data_registry` aichats consumption_lane rows | 9 |
| `suite_data_registry` aichats id_rule rows | 9 |

## Verification

| command/check | result |
|---|---|
| `py_compile backend/children/aichats/sync.py backend/tools/suite_confidence_gate.py backend/tests/test_aichat_hot_path_schema_safety.py` | passed |
| `runtime/venv/bin/python backend/tests/test_aichat_hot_path_schema_safety.py` | passed |
| `runtime/venv/bin/python backend/tools/suite_confidence_gate.py --json` | completed |
| `completion_permission` | `DENIED` |
| `aichat_hot_path_schema_safety` | `PASS` |
| `normal_run_sync_omits_registry_seed` | true |
| `normal_run_sync_omits_legacy_backfill` | true |
| `normal_run_sync_validates_runtime_ready` | true |
| `schema_helpers_default_to_validation_only` | true |

## Still Open

| gate | status |
|---|---|
| `redis_kafka_clickhouse_truth` | `NO PASS` |
| `global_cost_latency_cpu_ledger` | `NO PASS` |
| `annotation_metadata_labeling_versioning` | `NO PASS` |

## No Claims

- No paid annotation was started.
- No AI-chat local pull was run for this proof.
- No Redis/Kafka/ClickHouse completion is claimed.
- This does not close the full Suite trust-gap goal.
