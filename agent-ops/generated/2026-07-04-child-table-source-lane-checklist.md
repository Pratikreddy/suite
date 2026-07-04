# Suite Child Table / Source Lane Checklist

Date: 2026-07-04
Status: implementation checklist, verified against current Suite files

This is the end-to-end gate for adding a new Suite child table, a new source lane inside an existing child table, or a sub-source lane like `gmail_api` under Google.

## 1. Decide The Shape

- New child table: use when the data deserves its own durable table, tool page, IDs, sync lifecycle, and cleanup/actions. Example: `gmail`, `youtube`.
- New source lane inside a child: use when the data belongs to the child but comes from a different source/mechanism. Example: `google_oauth_inventory`, `gmail_api`, `takeout_export`.
- New sub-source lane: use when the same provider gives different record families that need separate counts/rules. Example: Gmail messages vs Gmail labels vs Gmail cleanup candidates.
- Father rule: product UI should prefer Palimpsest father rows; direct child reads are admin/source-detail exceptions and must say so.

## 2. Child Module Files

- Add/update `backend/children/<child>/lanes.py`.
- Add/update `backend/children/<child>/tools.py`.
- Add/update `backend/children/<child>/latency.py`.
- Add `backend/children/<child>/sync.py` only when the child needs a pull/parser entrypoint.
- Register the child in `backend/children/__init__.py` `CHILD_ORDER`.
- Keep names boring and deterministic: table name, source lane, row type, consumption lane, tool ID.

## 3. Mother Registry

- Mother table: `suite_data_registry`.
- Every durable row needs registry-derived identity: row type, source lane, consumption lane, source provider, child ID, father `palimpsest_id`, and source record ID.
- `backend/sync/manager.py` must call registry helpers for row types and write metadata keys like:
  - `row_type_registry_id`
  - `mother_row_type_registry_id`
  - `mother_registry`
  - `parent_palimpsest_id`
  - `source_fact_id`
- If adding new ID classes beyond row types, follow the `ensure_registry_row()` pattern.
- `backend/mother/registry.py` exposes lane metadata from child `lanes.py`; do not invent invisible lanes only in UI.

## 4. ID Rules

- Parent/father ID: deterministic `palimpsest_id`, usually via `fallback_parent_id()`.
- Child ID: deterministic table-local ID via `child_id_for()` / `resolve_child_id()`.
- Source ID: stable `source_record_id`, not a changing title or timestamp alone.
- Version ID: use when the same source fact can be re-read or re-annotated.
- Annotation ID: annotation rows/versions must point back to the source fact and father row.
- Minimum row identity fields: child primary key, `palimpsest_id`, `row_type`, `source_lane_id`, `source_record_id`.

## 5. SQL / Postgres

- Update `backend/mother/schema.py`:
  - `PALIMPSEST_KIND_CONFIG`
  - `CHILD_TABLE_NAMES`
  - `CHILD_TABLE_ID_COLUMNS`
  - `CHILD_TABLE_EXTRA_COLUMNS`
  - indexes for child ID, father ID, lane/type/event/source record
  - readable views only if needed
- Postgres remains truth. Redis and UI caches must be rebuildable from Postgres/Palimpsest.

## 6. Sync Adapter

- Update `backend/sync/manager.py`:
  - `PARENT_KIND`
  - `DEFAULT_ROW_TYPE`
  - `DEFAULT_SOURCE_LANE`
  - `DEFAULT_CONSUMPTION_LANE`
  - `SOURCE_PATHS`
  - `ADAPTERS`
- Implement `adapter_<child>()` using `base_record()`.
- Sync records must include source artifact path/hash/mtime when available.
- Run:

```bash
PYTHONPATH=/Users/p/Desktop/suite /Users/p/Desktop/suite/runtime/venv/bin/python /Users/p/Desktop/suite/backend/sync/manager.py dry-run --table <child> --json
PYTHONPATH=/Users/p/Desktop/suite /Users/p/Desktop/suite/runtime/venv/bin/python /Users/p/Desktop/suite/backend/sync/manager.py sync --table <child>
PYTHONPATH=/Users/p/Desktop/suite /Users/p/Desktop/suite/runtime/venv/bin/python /Users/p/Desktop/suite/backend/sync/manager.py verify-mother --table <child> --json
```

## 7. Palimpsest Father Projection

- Every child row must land in Palimpsest or link to an existing father row.
- For many child rows collapsing into one father row, follow `backend/sync/palimpsest_projection.py`.
- Test with `backend/tests/test_palimpsest_projection.py` when projection behavior changes.
- UI cards/day/wiki-style surfaces should read father projections unless explicitly marked as child/internal.

## 8. Source And Consumption Lanes

- In `backend/children/<child>/lanes.py`, use `source_lane()` and `consumption_lane()` from `backend/children/shared.py`.
- Include provider, mechanism, storage, current path, target home, data points, and tool IDs.
- Keep lane count meaningful. Too many tiny lanes make the mother registry noisy.
- Use split lanes only when access method, source truth, privacy, cleanup action, or annotation meaning is different.

## 9. API / Tool Page

- Add tool specs in `backend/children/<child>/tools.py`.
- `/api/tools` and `/api/registry` should pick up the child through `all_child_specs()`.
- If the generic payload is not enough, extend `tool_payload()` / `_tool_payload_postgres()` in `backend/api/read_api.py`.
- Direct table viewer path is `/api/data/table?table=<child>&limit=<n>`.
- Source label must be honest: `source: palimpsest father` for product rows, `source: child table/internal` for admin detail.

## 10. Suite UI / Cards / Day / Wiki

- Update `frontend/suite.html`:
  - `TOOL_LABELS`
  - `TOOL_ALIASES`
  - `TIMELINE_STREAMS`
  - `CARD_GROUPS`
  - `TOOL_PAGE`
  - `TOOL_ACTION_PATTERNS`
  - `SUITE_ICON`
- Add custom viewer only when the generic child data viewer is not enough.
- Keep Tools menu order stable; do not sort tools by latest/current activity.
- Cards must clamp text and avoid overflow.
- Day/wiki/topic surfaces should show father rows first, not raw child rows.

## 11. Redis Cache

- Redis is derived read cache only.
- Add `REDIS_UI_READ_CACHE_SPECS` entries only for new GET routes that benefit from caching.
- Add freshness paths in `_cache_freshness_paths()` for source files/runtime artifacts.
- Mutating sync/actions must touch the read-model marker through `touch_read_model_mutation_marker()` / `_touch_read_model_mutation_marker()`.
- Required fallback: Redis miss/down/stale -> Postgres/Palimpsest direct read.

## 12. Redpanda / Kafka / Actions

- Use Redpanda for ordered action events, not truth.
- New mutating actions should go through `_start_action()` or existing action queue patterns.
- Include action type, lane, idempotency key, lock scope, retries, and dead-letter behavior.
- Never start a second consumer in group `suite-action-consumer`.
- Destructive actions like Gmail cleanup stay held until explicitly approved.

## 13. Annotation / Cleanup

- Annotation output must carry source fact ID, father ID, child ID, annotation ID, label, prompt/model version, and output version.
- Cleanup actions need read-only preview first.
- Cleanup state should live in the child table or a cleanup/action table, not only in Redis.
- For Gmail: local tagging/cleanup can be built after message rows are visible and previewable.

## 14. Verification Gates

Run syntax and backend tests:

```bash
/Users/p/Desktop/suite/runtime/venv/bin/python -m py_compile /Users/p/Desktop/suite/backend/mother/schema.py /Users/p/Desktop/suite/backend/sync/manager.py /Users/p/Desktop/suite/backend/api/read_api.py /Users/p/Desktop/suite/backend/api/runtime_optional.py /Users/p/Desktop/suite/backend/sync/action_queue.py /Users/p/Desktop/suite/backend/sync/action_events.py /Users/p/Desktop/suite/backend/sync/action_consumer.py
for t in /Users/p/Desktop/suite/backend/tests/test_*.py; do /Users/p/Desktop/suite/runtime/venv/bin/python "$t"; done
SUITE_CONFIDENCE_API=http://127.0.0.1:8790 /Users/p/Desktop/suite/runtime/venv/bin/python /Users/p/Desktop/suite/backend/tools/suite_confidence_gate.py --json
```

Probe live endpoints:

```bash
curl -fsS http://127.0.0.1:8790/api/health
curl -fsS http://127.0.0.1:8790/api/registry
curl -fsS 'http://127.0.0.1:8790/api/data/table?table=<child>&limit=3'
curl -fsS 'http://127.0.0.1:8790/api/palimpsest/tool/<child>'
curl -fsS http://127.0.0.1:8790/api/palimpsest/activity-index
```

For UI/product changes, screenshot `http://127.0.0.1:8788` and store proof under `agent-ops/proof/<date-slug>/`.

## 15. Current Google Example

- `google`: 11 rows, source-detail inventory lane.
- `gmail`: 6,469 message metadata rows visible now; 47,848 Gmail IDs were pulled but not all message metadata is synced yet.
- `youtube`: 8 rows now; full watch history still depends on Google Takeout.
- Google Takeout is still the only full-source route for many Google products.
- Gmail and YouTube deserve separate child tables because they can become active pull/cleanup/knowledge lanes.
- Everything else Google can start in `google` until the data proves it deserves its own child table.
