# Suite Finances Child + Tool Insert Plan

Date: 2026-06-24
Artifact type: LiteParse-only insertion plan
Target Suite repo: `/Users/p/Desktop/suite`
Finance provider repo: `/Users/p/Desktop/main/statements/unionbank_service`

## Read Back

Bring the Union Bank finance project into Suite as a first-class `finances` child and Tools extractor. Active extraction is LiteParse-only. Do not register an OpenAI scraping lane for this insert. Historical GPT-derived rows may remain source evidence inside the provider DB, but new Suite tool registration must point at LiteParse lanes only.

Mother owns all IDs: finance rows enter through child registration, receive deterministic `finance_id` and `palimpsest_id`, then become searchable father rows in `palimpsest`. All transactions are retained. Priority/confidence may affect default display later, but must never delete source rows.

## Current Evidence

Verified provider:

- repo: `/Users/p/Desktop/main/statements/unionbank_service`
- DB: `/Users/p/Desktop/main/statements/unionbank_service/data/app.db`
- parser/tooling: `backend/extraction/unionbank_liteparse.py`, `tools/validate_unionbank_liteparse.py`, `tools/import_unionbank_liteparse.py`
- source tables: `statements`, `pages`, `transactions`, `alerts`, `transaction_groups`, `transaction_group_members`

Verified source counts:

| Slice | Statements | Transactions |
| --- | ---: | ---: |
| Union Bank historical corpus | 57 | 7113 |
| Union Bank LiteParse v2 | 1 | 145 |
| PhonePe LiteParse v2 | 5 | 4244 |
| Total stored | 63 | 11502 |

Other source rows:

- pages: 782
- alerts: 101
- manual groups: 3
- distinct transaction keys: 10729
- Union Bank ledger distinct keys: 7021
- PhonePe distinct keys: 4235

Verified source tests:

- `.venv311/bin/python -m unittest tests.test_unionbank_liteparse_validation -q`: 4 passed
- `.venv311/bin/python -m unittest tests.test_e2e -q`: 14 passed
- `.venv311/bin/python -m compileall -q ui backend tools tests`: clean

LiteParse validation signal:

- 49 Union Bank PDFs validated against the trusted historical corpus
- 48/49 validated PDFs had matching row counts
- trusted rows: 7050
- LiteParse rows: 7051
- strict core mismatch rate: about 2.06%
- validation is a quality signal, not an import blocker

## Insert Packet

Backend folder to register now:

```text
backend/children/finances/
  lanes.py
  tools.py
  latency.py
```

Registry edit:

```text
backend/children/__init__.py
  CHILD_ORDER += ("finances",)
```

No schema migration, sync adapter, or UI rewrite is included in this first registration packet unless explicitly approved as the next step.

## Three Backend Files

`lanes.py`:

- table: `finances`
- parent table: `palimpsest`
- parent kind: `finance`
- child id column: `finance_id`
- default row type: `transaction`
- row types: `source`, `sync_run`, `validation_run`, `statement`, `transaction`, `page`, `quality_alert`, `manual_group`
- source lanes:
  - `unionbank_liteparse`
  - `phonepe_liteparse`
- consumption lanes:
  - `finance_tool`
  - `ledger_browser`
  - `extraction_quality`
  - `palimpsest_search`

`tools.py`:

- `finance_sync`: sync stored LiteParse finance rows into Suite once schema/adapter are added
- `finance_liteparse_validate`: run LiteParse validation and emit compact counts
- `finance_extract`: run-scoped LiteParse extraction
- status payload must report `active_extractor="liteparse_v2"`
- status payload must report `openai_extraction_enabled=false`
- passwords must be run-only and never stored in Suite rows, father text, logs, or artifacts

`latency.py`:

- register trackers for `unionbank_liteparse` and `phonepe_liteparse`
- track source scan, parse, validation, sync, rows seen, inserted, updated, skipped

## Data Contract

Required columns when the full child table is added:

| Group | Columns |
| --- | --- |
| Mother/father IDs | `finance_id`, `palimpsest_id`, `statement_id`, `txn_key`, `source_record_id`, `source_event_id` |
| Ledger display | `finance_date`, `description_text`, `amount_signed_paise`, `balance_after_paise`, `currency`, `bank_ref` |
| Provenance | `source_kind`, `extraction_tool`, `source_lane_id`, `source_artifact_path`, `quality_state`, `canonical_priority`, `metadata_json` |

Do not mirror every provider SQLite column into Suite. Keep visible finance columns compact and push detailed extraction evidence into `metadata_json`.

## ID Rules

Source record IDs:

```text
statement:      finance:statement:<statement_id>
transaction:    finance:transaction:<statement_id>:<txn_id>
page:           finance:page:<statement_id>:<page_no-or-page_id>
quality_alert:  finance:alert:<statement_id>:<alert_id>
manual_group:   finance:manual_group:<group_id>
validation_run: finance:validation:<run_id-or-generated_at>
sync_run:       finance:sync:<run_id-or-generated_at>
```

Child/father IDs:

- `finance_id = stable_item_id("finances", source_record_id)`
- `palimpsest_id = stable_item_id("palimpsest", "finance", source_record_id)`
- mother registry rows must record source lane, row type, source record id, child id, father id, and sync run

## Full Build Order After Registration

1. Add `finances` schema fields through the mother schema path.
2. Add `backend/children/finances/source_adapter.py` as a read-only adapter over the provider DB.
3. Wire `backend/sync/manager.py` for `finances` dry-run and sync.
4. Add compact read endpoints for summary, statements, transactions, statement detail, pages, and validation.
5. Transfer only the useful Finance UI into Suite Tools: compact ledger, source filters, statement/page evidence, validation summary, run controls.
6. Add action wrappers for LiteParse validation and extraction.
7. Run dry-run, sync, registry, tools, status, endpoint, and UI render checks before calling the tool inserted.

## UI Contract

Keep the Tools UI smaller than the old project UI.

Required UI pieces:

- one Finance tool entry
- compact summary counters
- statement list
- transaction ledger
- source filter: all, Union Bank LiteParse, PhonePe LiteParse
- extraction quality/validation drawer
- statement/page evidence drawer
- actions: sync, validate LiteParse, extract PDF

Do not add broad dashboard bloat, nested cards, giant table-column sets, raw private JSON by default, or the old Streamlit app as an iframe.

## Pre-Checklist

Before registration:

- Suite repo path confirmed.
- Provider repo path confirmed.
- Provider DB exists.
- Existing child registry inspected.
- No existing `backend/children/finances` folder assumed.
- Dirty unrelated files are left untouched.
- Source LiteParse tests are known green.

## Post-Checklist For This Packet

Run from `/Users/p/Desktop/suite`:

```bash
runtime/venv/bin/python -m py_compile \
  backend/children/__init__.py \
  backend/children/finances/lanes.py \
  backend/children/finances/tools.py \
  backend/children/finances/latency.py

runtime/venv/bin/python backend/children/finances/tools.py status --json

runtime/venv/bin/python - <<'PY'
from backend.children.shared import child_spec
spec = child_spec("finances")
print(spec["table"], spec["source_lane_count"], spec["tool_count"])
print([lane["lane_id"] for lane in spec["source_lanes"]])
print([tool["tool_id"] for tool in spec["tools"]])
PY

runtime/venv/bin/python - <<'PY'
from backend.mother.registry import registry_payload, tools_payload
registry = registry_payload(table="finances")
tools = tools_payload()
print(len(registry["children"]), registry["violations"])
print([t["tool_id"] for t in registry["tools"]])
print([c for c in tools["children"] if c["table"] == "finances"])
PY
```

Expected:

- compile succeeds
- provider root and DB exist
- active extractor is `liteparse_v2`
- OpenAI extraction is disabled
- source lanes are `unionbank_liteparse`, `phonepe_liteparse`
- tools are `finance_sync`, `finance_liteparse_validate`, `finance_extract`
- registry reports no finance-specific lane/tool violations

## Final Done Definition

This first packet is done when the backend child registry can import `finances`, the three backend files are present, registry/tools payloads include the child, and status proves LiteParse-only active extraction. The full Finance tool is done only after the schema, adapter, sync, read endpoints, and compact Tools UI are added and verified with live input/output checks.
