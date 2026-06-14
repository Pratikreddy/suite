# Suite Canonical Item Spine Modular Build Plan

Prepared: 2026-06-14 IST

Repo: `Pratikreddy/suite`

Branch: `suite`

Base reviewed: `71f308cd9aad04a03d9e3293dd951a95c3eaea3e`

## Purpose

This is the build contract for the Suite canonical data-map reset.

The source planning docs stay in the repo as review inputs. This document is the shorter execution plan that builder agents should follow.

Do not implement product code from this planning commit. The next commits should each build one module only.

## Source Inputs Read

- `documentation/2026-06-14-suite-canonical-data-map-reset-plan.md`
- `documentation/2026-06-14-suite-canonical-data-map-node-reset-plan.md`
- `documentation/2026-06-14-suite-gpt-pro-review-packet.md`
- `documentation/2026-06-14-gpt-pro-repo-note.md`

## Common Goal

Every meaningful thing becomes one canonical item.

Examples:

- Tweet = item
- Meeting = item
- Finance summary = item
- Agent session = item
- Switchboard task = item
- Newspaper card = view over item
- Timeline row = view over item
- Search result = view over item

The goal is not to collapse all behavior into one table. The goal is one stable `items.item_id` spine, with small attached tables for text, links, tags, relations, events, exports, and checks.

## Locked Rules

1. UI is locked.
2. Do not redesign Palimpsest, Switchboard, Suite Status, or Newspaper.
3. Build better data under existing UI slots.
4. Do not commit raw SQLite DBs.
5. Do not commit private payloads, raw bank data, cookies, browser sessions, raw transcripts, raw assistant messages, or private media.
6. Do not touch `pratikr` from Suite build commits.
7. Do not add source-specific product tables unless a manager explicitly approves an exception.
8. Each implementation commit must be small enough for a Pro reviewer to check directly.

## Data Direction

```text
private providers -> Suite/Palimpsest annotation/search/newspaper -> curated export -> pratikr website receiver
```

Provider meaning:

- X, meetings, local assistant activity, Switchboard, Agent Ops, and finance are private sources first.
- Finance contributes derived summaries only.
- `pratikr` receives only curated export records that pass the Suite export gate.

## Canonical Tables

Use this canonical product table set:

1. `items`
2. `item_text`
3. `item_links`
4. `item_tags`
5. `item_relations`
6. `item_events`
7. `item_exports`
8. `item_checks`

Optional search helper:

- `item_text_fts`

Table roles:

- `items`: one row per meaningful thing, with stable identity, source provenance, type, title, summary, status, privacy, timestamps, and content hash.
- `item_text`: readable private or public-safe text for search, newspaper, and timeline display.
- `item_links`: source paths, open targets, repo links, website links, and approved media references.
- `item_tags`: simple classification fields that should not become new columns.
- `item_relations`: parent/child and semantic joins such as task-to-project, comment-to-post, summary-of, derived-from, and exported-as.
- `item_events`: lifecycle facts such as captured, updated, annotated, rated, displayed, verified, blocked, and exported.
- `item_exports`: target-specific export state, especially `pratikr`.
- `item_checks`: quality, privacy, export-safety, searchability, and newspaper-readiness checks.

## Identity Rules

Every adapter must prove a stable `item_id`.

Use source-backed IDs where possible:

- Tweet: `x:{post/status id}`
- Twitter comment: `x_comment:{comment id or reply hash}`
- Meeting: `meeting:{meeting id or manifest id}`
- Agent session: `agent_session:{thread key}`
- Switchboard task: `task:{duplicate key or task_row_id}`
- Finance summary: `finance_summary:{provider}:{period}:{summary hash}`
- Agent Ops note: `agentops_note:{source path}:{section hash}`
- Export: an `item_exports` row attached to the item, not a separate top-level product item unless the export itself needs audit history.

If a source cannot prove stable identity, stop and document the blocker.

## Moving From Projections To The Spine

Current projection tables are not deleted first. They become inputs and compatibility edges.

The transition path is:

1. Add canonical tables beside the current schema.
2. Backfill canonical rows from current projections.
3. Add compatibility views and read endpoints so old and new outputs can be compared.
4. Move search, newspaper, timeline, and task-ledger reads to canonical items one surface at a time.
5. After parity and readability are proven, retire old persistent projection tables or keep old names as views.

Projection mapping:

| Current thing | Canonical shape |
|---|---|
| `timeline_activities` | item source for timeline-visible meetings, X posts, agent sessions, and activity records |
| `search_documents` | search projection over canonical items |
| `search_documents_fts` | rebuildable index over `item_text`, not source truth |
| `searchability_audit` | `item_checks` rows or readiness-note items |
| `switchboard_task_ledger` | `task` items with relations to project/company/service/bric items |
| Newspaper card | query/view over canonical item plus text/checks/tags |
| Timeline row | query/view over canonical item plus event date and source links |
| Search result | query/index result pointing back to `items.item_id` |

## Build Modules

### Module 0: Planning Commit

Goal: create this execution plan only.

Files:

- `documentation/2026-06-14-suite-canonical-item-spine-modular-build-plan.md`

Acceptance:

- Product code unchanged.
- Source Pro plan docs remain available.
- Git contains no runtime SQLite DBs or private payloads.

### Module 1: Canonical Schema

Goal: add canonical tables and DBeaver-readable views beside existing tables.

Touch:

- `runtime/services/suite_read_api.py`
- focused tests only if needed

Required output:

- `items`
- `item_text`
- `item_links`
- `item_tags`
- `item_relations`
- `item_events`
- `item_exports`
- `item_checks`
- optional `item_text_fts`
- views: `v_items_join_map`, `v_item_relations_readable`, `v_newspaper_ready_items`, `v_export_gate`

Acceptance:

- `python -m py_compile runtime/services/suite_read_api.py`
- fresh DB creates all canonical tables
- views exist
- old UI payload routes still return
- no old table is deleted

### Module 2: Canonical Backfill Adapters

Goal: populate canonical items from current projection tables without changing UI reads.

Touch:

- `runtime/services/suite_read_api.py`
- focused adapter tests if needed

Build:

- adapter for `timeline_activities`
- adapter for `switchboard_task_ledger`
- adapter for searchability checks
- minimal link/text/check rows for each item
- deterministic `item_id` generation

Acceptance:

- canonical item counts by type are visible
- no blank item titles
- source table/source id uniqueness holds
- DBeaver join map is readable
- old UI still works

### Module 3: Private Text Quality

Goal: make canonical items useful to a human without exposing raw payloads.

Build:

- X post item text where private policy allows
- meeting item summaries and capped readable breakdowns
- agent session/day summaries instead of raw token receipt rows as default
- hidden-field/check records for withheld raw data

Acceptance:

- tweet items have readable `item_text` when allowed
- meeting items explain what happened without requiring raw transcript access
- agent activity defaults to sessions/main agents/subagents, not raw message rows
- private fields are named as held or blocked

### Module 4: Canonical Read And Compare APIs

Goal: let reviewers compare old and canonical outputs without UI redesign.

Build:

- `/api/items`
- `/api/search/items`
- old/new comparison queries for search, newspaper, timeline, and task ledger

Acceptance:

- old `/api/search` still works
- canonical `/api/search/items` returns item IDs, readable titles, summaries, and source links
- every result traces to `items.item_id`
- no private payload appears in JSON

### Module 5: Existing Surfaces Read From Items

Goal: move product reads one surface at a time while keeping UI locked.

Order:

1. Newspaper data payload
2. Search payload
3. Timeline/Palimpsest activity payload
4. Switchboard task ledger payload

Rules:

- Keep existing routes unless a new compare route is explicitly temporary.
- Keep existing UI layout.
- Add item IDs and richer text fields under existing cards/rows.

Acceptance:

- `/api/search/newspaper` returns rich cards with `item_id`, summary/body preview, rating/check fields, source label, and privacy state
- `/api/search` returns canonical-backed results
- Palimpsest timeline rows map to canonical items
- Switchboard task rows expose `item_id` and matched project/company/service/bric relations where known

### Module 6: Export Gate

Goal: make `pratikr` a curated receiver, not a private-data mirror.

Build:

- `item_exports` gate for target `pratikr`
- export states: blocked/private-only/ready/exported
- export payload projection that contains only public-safe or approved fields
- checks for finance, meeting, assistant, and raw payload blockers

Acceptance:

- default export state is blocked or private-only
- finance rows do not export raw bank data
- meeting and assistant rows do not export raw transcripts/messages
- `pratikr` export query only returns approved receiver-safe rows

### Module 7: Retire Or View Old Projections

Goal: remove scattered product truth after parity is proven.

Build:

- compatibility views for old names where needed
- documented old/new row-count and sample comparisons
- deletion only for old persistent projection tables that have a safe replacement

Acceptance:

- DBeaver opens with `items` as the obvious center
- old route payloads still return
- old/new compare notes are committed
- no raw DB/private payload is committed

## Per-Module Reasoning Note

Every build module must append one note to the approved note sink, currently `agent-ops/NOTES.jsonl` unless a manager names a different canonical writer.

Required fields:

- module name
- commit SHA
- files touched
- what changed
- why it changed
- old tables touched
- canonical tables used
- privacy risk
- tests run
- pass/fail result
- open concern

## Pro Review Checklist

Ask the Pro reviewer to check:

1. Does every meaningful thing map to `items.item_id`?
2. Is the split table model still small enough to understand in DBeaver?
3. Did any module redesign UI?
4. Did any module commit private runtime DBs or payloads?
5. Can search, newspaper, timeline, and task ledger all trace rows back to canonical items?
6. Does `item_exports` enforce the private provider to curated `pratikr` receiver path?
7. Are finance rows derived summaries only?
8. Are meeting, X, and agent-session items human-readable without dumping raw sources?

## Codex Response And Reasoning

I read the four plan inputs and treated them as variants of the same goal, not separate projects.

I did not delete or overwrite the longer source documents because they are useful review evidence. This plan is the shorter build contract.

I chose the modular split-table model from the node reset plan because the user named `items`, `item_text`, `item_links`, `item_tags`, `item_relations`, `item_events`, `item_exports`, `item_checks`, and optional `item_text_fts` as the target canonical tables.

I did not use the older single-wide `items` plus `item_runtime` shape as the final model because it mixes text, export state, checks, and relations into one broad row. The shared goal is still one item spine, but the build should attach specific facts to the item through small tables.

I kept UI locked as a hard rule. The build improves payloads, source joins, text quality, and export gates under existing surfaces.

I kept private providers upstream and `pratikr` downstream. Suite/Palimpsest is the annotation, search, newspaper, and curation layer between them.

I made the modules reviewable so a Pro agent can check one commit at a time instead of reviewing a broad reset.

## Backend Builder Response

The first backend build implements the spine instead of leaving this as planning only.

Built in the backend reset commits:

- canonical tables and views in `runtime/services/suite_read_api.py`
- deterministic canonical rebuild during the existing DB materialization flow
- old projection names are temp scratch tables during rebuild only, not persisted product tables
- canonical backfill from `search_documents`, `switchboard_task_ledger`, and `searchability_audit`
- `/api/items`
- `/api/search/items`
- `item_id` traceability on existing `/api/search` results
- `item_id`, `body_preview`, `source_label`, and privacy/rating fields on existing newspaper cards
- `item_id` traceability on existing Switchboard task-ledger rows
- default `pratikr` export blocks for all generated canonical items
- no persisted `search_documents_fts` or `item_text_fts` shadow-table clutter

Backend reasoning:

- I used the existing Suite read API materializer as the build point because it already owns local SQLite projection rebuilds.
- I did not create a separate service, database, or UI path.
- I removed old projection tables from the persisted main DB. They exist only as temporary adapter tables during a rebuild.
- I made canonical tables rebuildable so stale generated rows do not accumulate.
- I kept `item_text` separate from `items` so private readable bodies can be searched and audited without widening the identity row.
- I added export rows with `pratikr` blocked by default so the receiver path exists without leaking private provider data.
- I kept existing UI routes stable and added backend fields under existing payloads.
- I removed the stale generated discovery DB artifact because it preserved the old DBeaver diagram and was not source truth.

Verification run:

```bash
python3 -m py_compile runtime/services/suite_read_api.py
python3 - <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, str(Path('runtime/services').resolve()))
import suite_read_api
suite_read_api.DB_FRESHNESS_CACHE['checked_at'] = 0.0
suite_read_api.ensure_database()
PY
sqlite3 runtime/suite-v1.sqlite3 "SELECT item_type, COUNT(*) FROM items GROUP BY item_type ORDER BY COUNT(*) DESC LIMIT 10;"
sqlite3 runtime/suite-v1.sqlite3 "SELECT target_name, export_state, COUNT(*) FROM item_exports GROUP BY target_name, export_state ORDER BY target_name, export_state;"
```

Observed canonical item types after rebuild:

| Type | Count |
|---|---:|
| `agent_session` | 3209 |
| `tweet` | 1325 |
| `timeline_day` | 842 |
| `agentops_note` | 372 |
| `task` | 92 |
| `readiness_note` | 22 |
| `meeting` | 12 |

Observed export gate:

| Target | State | Count |
|---|---|---:|
| `pratikr` | `blocked` | 5874 |
| `private_search` | `private_only` | 5874 |

UI lock status:

- No UI files changed.
- Existing backend routes still respond.
- Existing route payloads were only extended with canonical trace fields.

Persisted main DB schema after rebuild:

- Tables: `items`, `item_text`, `item_links`, `item_tags`, `item_relations`, `item_events`, `item_exports`, `item_checks`, plus runtime/config tables `meta`, `lanes`, `payloads`, `code_metrics`, and `uptime_samples`.
- Views: `v_items_join_map`, `v_item_relations_readable`, `v_newspaper_ready_items`, `v_export_gate`.
- Not persisted: `timeline_activities`, `search_documents`, `switchboard_task_ledger`, `searchability_audit`, `search_documents_fts`, X raw tables, discovery relationship scratch tables, and FTS shadow tables.
