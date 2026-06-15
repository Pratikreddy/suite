# Suite Palimpsest Single-Table Build Plan

Date: 2026-06-15

This supersedes the earlier modular item-spine plan. The locked UI still reads the same API routes, but the persisted Palimpsest product model is one master collector table.

## Data Model

Persist one product table:

- `palimpsest`

Use direct columns for human-readable inspection:

- `palimpsest_id`
- `kind`
- `category`
- `subcategory`
- `feature_key`
- `tool_key`
- `title`
- `summary`
- `status`
- `source_system`
- `source_table`
- `source_record_id`
- `source_path`
- `happened_at`
- `captured_at`
- `privacy_level`
- `body_text`
- `body_preview`
- `search_text`
- `text_policy`
- `word_count`
- `content_hash`

Use JSON columns for attached facts:

- `links_json`
- `tags_json`
- `connections_json`
- `events_json`
- `exports_json`
- `checks_json`
- `metadata_json`

Keep compatibility projections connection-local in the read API only. They must
not be persisted in `sqlite_master`, and they must not appear as DBeaver schema
objects.

## Runtime Contract

- The schema is controlled by `runtime/services/suite_palimpsest_schema.py`.
- `runtime/services/suite_read_api.py` rebuilds the SQLite path resolved from `suite-data-gate.json` `storage.path_template`.
- With `suite_version: 1.5`, that path is `runtime/suite-v1.5.sqlite3`.
- Visible product tables in that file are exactly `palimpsest`, `x`, `meetings`, `switchboard`, `agentops`, `maps`, `charts`, `aichats`, `articles`, and `youtube`.
- Every child table has `palimpsest_id` as a foreign key to `palimpsest.palimpsest_id`.
- Switchboard UI is Task Ledger-only; Palimpsest UI keeps reading existing `8790` routes.
- `8790` remains the read/status API.
- `timeline_activities`, `search_documents`, `searchability_audit`, and `switchboard_task_ledger` are temporary rebuild inputs, not persisted product tables.

## Current Verified Counts

Data lines:

- `palimpsest` rows: 5,881
- embedded tag rows: 93,075
- embedded link rows: 10,802
- embedded event rows: 41,389
- embedded export rows: 11,762
- embedded check rows: 11,704
- embedded fact rows total: 168,732

Code lines shown by `8790`:

- backend lines: 17,492
- UI lines: 1,040
- test lines: 2,778
- operations lines: 319
- manager lines: 498
- total code lines: 22,127

## Verification Commands

```bash
PYTHONPATH=runtime/services python3 - <<'PY'
import suite_read_api
suite_read_api.DB_FRESHNESS_CACHE['checked_at'] = 0.0
suite_read_api.ensure_database()
PY
sqlite3 runtime/suite-v1.5.sqlite3 "SELECT kind, COUNT(*) FROM palimpsest GROUP BY kind ORDER BY COUNT(*) DESC;"
sqlite3 runtime/suite-v1.5.sqlite3 "SELECT type, name FROM sqlite_master WHERE name LIKE 'palimpsest%' ORDER BY type, name;"
curl -s http://127.0.0.1:8790/api/status
curl -s http://127.0.0.1:8790/api/data-lines
```

## Acceptance

- DBeaver shows one persisted Palimpsest product table.
- Compatibility names are views, not tables.
- `/api/status` reports backend, UI, test, operations, manager, and data-line counts dynamically.
- `/api/data-lines` groups data rows and embedded fact rows by tool.
- Palimpsest UI remains on the existing `8790` routes; Switchboard UI is restricted to Task Ledger rows.
