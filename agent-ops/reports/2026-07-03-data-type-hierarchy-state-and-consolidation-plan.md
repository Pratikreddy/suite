# Data-Type Hierarchy State And Consolidation Plan

Date: 2026-07-03
Scope: Suite data architecture, product read models, annotation, Redis cache, Kafka/Redpanda action orchestration.

## Executive Decision

Suite needs one lane-owned product contract per data type.

The current code has good lane folders under `backend/children/<lane>/`, but the behavior that makes the product update is split across schema config, sync manager defaults, read API route/cache/action logic, annotation config, and frontend rendering. That split is why a new meeting can update the dashboard, tools page, and annotation page through different paths that are hard to reason about.

The target state is:

```text
source/action
  -> lane contract
  -> child source-detail rows
  -> suite_data_registry mother identity
  -> palimpsest father product row
  -> Redis derived read models
  -> API
  -> UI
  -> annotation/enrichment
  -> Kafka/Redpanda ordered action/event history
```

Postgres/Palimpsest stays durable truth. Redis is required product infrastructure for fast read models, but it must remain rebuildable from Postgres. Kafka/Redpanda is required product infrastructure for ordered orchestration and replay, but not the durable data store.

## Today's Live State

Live API was reachable on `127.0.0.1:8790`. Postgres is the active engine. Redis and Kafka/Redpanda were reported unavailable by `/api/infra/status`, with Postgres/Palimpsest fallback still working.

Current table counts from `/api/status?counts=1` and direct DB checks:

| Table | Rows | Father rows | Live row types | Missing mother metadata |
| --- | ---: | ---: | --- | ---: |
| aichats | 472124 | 6862 | message, tool_call, token_receipt, chat, model_usage | 10310 |
| x | 17153 | 1545 | comment, media_ref, post, thread_context, metric, image, page_snapshot, external_page, video, repo_snapshot, github_repo, screenshot | 0 |
| meetings | 17 | 17 | meeting | 0 |
| communications | 24 | 24 | message | 0 |
| media | 280 | 280 | desktop_screenshot, media | 0 |
| switchboard | 195 | 195 | task | 0 |
| agentops | 249 | 179 | canonical_log, note, agent_ops_proof_metadata, agent_ops_file_metadata, agent_timestamp_ref | 0 |
| maps | 169 | 169 | map | 0 |
| charts | 147 | 147 | chart | 0 |
| articles | 44 | 44 | article | 0 |
| youtube | 8 | 8 | video | 0 |
| notes | 0 | 0 | none | 0 |
| finances | 11502 | 11502 | transaction | 0 |

Annotation state:

| Lane | Annotated | Total | Current product impact |
| --- | ---: | ---: | --- |
| x | 1497 | 1545 | Dense annotation mostly live |
| maps | 169 | 169 | Complete |
| charts | 89 | 147 | Partial |
| meetings | 15 | 17 | Product pilot candidate |
| aichats | 0 | 6862 | Large product gap |
| finances | 0 | 11502 | Large product gap |
| media | 0 | 280 | Product gap |
| communications | 0 | 24 | Product gap |

## Current Split-Brain Code Paths

### 1. Lane Specs Exist, But They Are Not The Whole Contract

Example: meetings has a lane spec in `backend/children/meetings/lanes.py`.

It declares:

- parent table: `palimpsest`
- parent kind: `meeting`
- child id column: `meeting_id`
- default row type: `meeting`
- source lanes: `meeting_bric`, `screen_recordings`, `transcripts`
- consumption lanes: `meeting_library`, `transcript_viewer`, `palimpsest_timeline`

But this spec does not own all product behavior. It does not own cache freshness, action invalidation, annotation prompt fields, route payload construction, or frontend rendering.

### 2. Sync Defaults Are Repeated In Manager Constants

`backend/sync/manager.py` repeats the lane identity in:

- `CHILD_TABLES`
- `PARENT_KIND`
- `DEFAULT_ROW_TYPE`
- `DEFAULT_SOURCE_LANE`
- `DEFAULT_CONSUMPTION_LANE`

This should be derived from the lane contract, not retyped.

### 3. Schema Is Central But Not Lane-Owned

`backend/mother/schema.py` owns:

- `PALIMPSEST_KIND_CONFIG`
- `CHILD_TABLE_NAMES`
- child ID columns
- child table extra columns
- child typed columns

This is currently the closest thing to a schema source of truth, but it is not grouped with the lane's sync, API, cache, action, annotation, and UI contract.

### 4. Redis Cache Is Route-Centric, Not Data-Type-Centric

`backend/api/read_api.py` owns:

- `_action_mutates_read_models`
- `_cache_freshness_paths`
- `REDIS_UI_READ_CACHE_SPECS`

This makes cache invalidation route-shaped instead of lane-shaped. For example, meeting changes are recognized by string prefix in `_action_mutates_read_models`, and freshness paths are appended manually in `_cache_freshness_paths`.

The product contract should instead say:

```text
meetings changed
  -> invalidate/rebuild streams
  -> invalidate/rebuild status counts
  -> invalidate/rebuild tool page
  -> invalidate/rebuild annotation overview
  -> invalidate/rebuild meeting detail
```

### 5. Kafka/Redpanda Is Action Infrastructure, Not Lane Contract

The action stack exists:

- `backend/sync/action_events.py`: canonical action/event/outbox tables
- `backend/sync/action_queue.py`: legacy local queue plus optional Kafka producer
- `backend/sync/action_consumer.py`: broker delivery/locking proof only

The missing product layer is lane ownership:

```text
meeting_scan_inbox
  lane: meetings
  writes: child meetings + father palimpsest + mother registry
  emits: action events
  invalidates: meetings read models
  exposes: tools page + annotation page + dashboard streams
```

### 6. Annotation Is Centralized Separately

`backend/children/_shared/annotation.py` owns prompts, lane fields, label vocab, packet build rules, run logic, and paid enrichment gates.

This is useful, but it is still another source of truth. Annotation profile data needs to be part of the lane contract, even if the worker implementation remains shared.

### 7. Frontend Is Dynamic In Some Places But Still Hardcoded By Tool

`frontend/suite.html` loads:

- `/api/palimpsest/streams` for sidebar/data stream counts
- `/api/tools` for tool registry
- `/api/palimpsest/tool/<tool>` for tool pages
- `/api/annotation/overview` for enrichment lanes

But tool rendering still dispatches manually:

```js
if(st.tool==="meeting") return renderToolMeeting();
if(st.tool==="x") return renderToolX();
if(st.tool==="communications") return renderToolCommunications();
...
```

The target state is that the UI can render most lane surfaces from the lane manifest, with custom components only for true source-detail tools.

## Product Bugs / Risks Found

### P0: Aichats Mother Metadata Integrity Failure

`backend.sync.palimpsest_projection --json` and `backend/sync/manager.py verify-mother --json` fail because `aichats` has 10310 rows missing mother registry metadata.

Breakdown observed:

- `tool_call codex_local`: 4181
- `message codex_local`: 1897
- `message claude_local`: 1315
- `token_receipt codex_local`: 1090
- `tool_call claude_local`: 940
- `token_receipt claude_local`: 827
- smaller chat/model_usage cases

Repair completed after this audit:

- command: `python backend/sync/manager.py backfill-mother --table aichats --json`
- rows updated: 10310
- full mother verification: `status: ok`, 13 tables checked, zero missing mother metadata
- Palimpsest projection verification: `status: ok`, zero missing mother metadata, zero orphan rows

### P0: No Lane-Owned Product Update Contract

There is no single file that says:

- this lane's source inputs
- this lane's child table
- this lane's father kind
- this lane's mother registry row types
- this lane's cache keys
- this lane's action types
- this lane's annotation profile
- this lane's UI surfaces
- this lane's product/count/sidebar impact

That is the core issue the user is hitting.

### P1: Declared Row Types Drift From Live Reality

Several lanes declare future row types that are not currently used.

Examples:

- meetings declares 8 row types, but live rows are only `meeting`.
- finances declares 8 row types, but live rows are only `transaction`.
- communications declares 8 row types, but live rows are only `message`.
- switchboard declares 8 row types, but live rows are only `task`.

Future row types are fine, but live registry must distinguish:

- `active_row_types`
- `planned_row_types`
- `deprecated_row_types`

### P1: Route Cache Freshness Is Too Broad And Manual

Many product routes include the same file freshness paths. This is defensible as a fallback, but it is not modular.

The lane contract should declare:

- source freshness files
- affected product routes
- Redis namespaces
- warm/rebuild function
- stale detection rule

### P1: Source Labels Drift

The meeting tool route is labeled as a child/source-detail exception while individual meeting rows report `source_scope: palimpsest father`. That is not fatal, but it shows the product/source-detail distinction is being decided in route code rather than declared per lane/surface.

## Required Target Structure

Add a lane contract layer. Recommended shape:

```text
backend/children/<lane>/
  contract.py       # one product contract for this data type
  lanes.py          # compatibility wrapper during migration
  tools.py
  latency.py
  ...

backend/children/contracts.py
  load_contract(lane)
  all_contracts()
  validate_contracts()
```

Each `contract.py` should expose one `LaneContract` dict/dataclass:

```python
CONTRACT = {
    "table": "meetings",
    "label": "Meetings",
    "father": {
        "table": "palimpsest",
        "kind": "meeting",
        "product_projection": "one_father_per_meeting",
    },
    "mother": {
        "registry_table": "suite_data_registry",
        "active_row_types": ["meeting"],
        "planned_row_types": ["transcript_segment", "speaker", "media_artifact", "summary", "action_item"],
        "default_row_type": "meeting",
        "source_lanes": [...],
        "consumption_lanes": [...],
    },
    "child": {
        "table": "meetings",
        "id_column": "meeting_id",
        "typed_columns": [...],
        "source_detail_exception": True,
    },
    "actions": {
        "types": ["meeting-start", "meeting-scan-inbox"],
        "lock_scope": "meetings",
        "idempotency": "source_path_or_manifest_id",
        "kafka_topic": "suite.actions.events",
    },
    "read_models": {
        "product_routes": [
            "/api/status",
            "/api/palimpsest/streams",
            "/api/palimpsest/fast-home",
            "/api/tools",
            "/api/palimpsest/tool/meeting",
            "/api/annotation/overview",
        ],
        "source_freshness_paths": [
            "data/children/meetings/state/meetings_index.json",
        ],
        "redis_namespaces": [...],
    },
    "annotation": {
        "enabled": True,
        "kind": "meeting",
        "model": "...",
        "fields": [...],
        "label_vocab": [...],
    },
    "ui": {
        "sidebar_stream": "meeting",
        "tool_page": "meeting",
        "annotation_lane": "meetings",
        "cards": [...],
    },
}
```

## Consolidation Plan

### Phase 0: Stabilize Truth Before Refactor

1. Snapshot current verification output.
2. Repair `aichats` missing mother metadata through the existing manager backfill path.
3. Re-run:
   - `backend/sync/manager.py verify-mother --json`
   - `backend.sync.palimpsest_projection --json`
   - `/api/status?counts=1`
   - `/api/annotation/overview`

Exit criteria:

- all child tables have zero missing mother metadata
- projection verifier passes
- API still serves product rows

Status: completed on 2026-07-03.

### Phase 1: Add Contract Loader Without Changing Behavior

Create:

- `backend/children/contracts.py`
- `backend/children/<lane>/contract.py` for meetings first

The loader should validate that the contract matches current behavior. At this phase it should not replace existing constants yet.

Exit criteria:

- `python -m backend.children.contracts --validate --lane meetings` passes
- generated contract summary matches `/api/registry?detail=1&table=meetings`

Status: completed for meetings on 2026-07-03.

Implemented files:

- `backend/children/contracts.py`
- `backend/children/meetings/contract.py`
- `backend/children/meetings/lanes.py` now derives `SPEC` from the contract
- `backend/children/meetings/tools.py` now derives `TOOLS` from the contract

### Phase 2: Meetings Pilot

Move meetings-owned declarations into `backend/children/meetings/contract.py`:

- parent kind
- child id column
- active/planned row types
- source lanes
- consumption lanes
- tools/actions
- Redis freshness inputs
- affected routes
- annotation profile reference
- UI surfaces

Then make existing code derive meetings behavior from the contract:

- `backend/children/meetings/lanes.py`
- `backend/sync/manager.py`
- `backend/api/read_api.py` cache/action route metadata
- annotation lane profile lookup
- `/api/registry`

Exit criteria:

- meeting scan/extract still works
- 17 father rows still visible
- `/api/palimpsest/tool/meeting` still returns same records
- `/api/annotation/overview` still shows meetings 15/17 annotated
- Redis cache status reports the meeting route coverage from contract metadata
- Kafka/action status reports meeting action lane/type from contract metadata

### Phase 3: Make Product Read Models Lane-Aware

Replace hardcoded route freshness decisions with lane read-model declarations.

Required behavior:

```text
lane mutation -> read-model mutation marker -> Redis stale/bypass -> rebuild from Postgres/Palimpsest -> UI updates
```

This must cover:

- dashboard/fast home
- sidebar streams
- status counts
- tools registry
- tool payload
- annotation overview/rows
- data table/admin views

Status: started for meetings on 2026-07-03.

Implemented first bridge:

- `backend/api/read_api.py` imports lane contracts.
- meeting action prefixes can be checked through the meetings contract.
- meeting read-model freshness paths can be loaded from the meetings contract.
- live checks confirmed `/api/status?counts=1`, `/api/annotation/overview`, and `/api/palimpsest/tool/meeting` still serve correctly.

### Phase 4: Move Annotation Profiles Under Lane Ownership

Keep the shared worker in `_shared/annotation.py`, but make lane-specific config come from contracts:

- prompt
- fields
- label vocab
- model
- image/media requirements
- packet evidence requirements

Exit criteria:

- `/api/annotation/overview` has no separate lane truth
- packet preview still works
- paid run gates still work

### Phase 5: Kafka/Redpanda Productization

Make every lane action declare:

- action types
- idempotency key shape
- lock scope
- retry/dead-letter policy
- topic
- affected read models
- truth mutation boundaries

Kafka/Redpanda should sequence and replay action events. It should not become the durable data store.

Exit criteria:

- `/api/infra/status` shows action event/outbox healthy
- Redpanda consumer heartbeat is healthy when infra is running
- action events point back to lane contracts
- direct process launch paths are reduced or explicitly wrapped by lane action runners

### Phase 6: UI Renderer Consolidation

After backend contracts are stable, make `frontend/suite.html` consume lane manifest data for standard surfaces:

- tool list
- source labels
- row counts
- annotation lane cards
- status/count cards
- sidebar stream mapping

Keep custom renderers only for lanes that need true source-detail views, such as AI chat thread detail, finance previews, meeting transcript detail, and media asset preview.

## Implementation Order

1. Repair `aichats` mother metadata.
2. Add contract loader and meetings contract.
3. Wire meetings contract into registry/read model metadata without changing payloads.
4. Move Redis cache freshness and action invalidation for meetings into the contract.
5. Move meetings annotation profile into the contract.
6. Prove meeting scan/extract -> mother/father/child -> Redis/API/UI/annotation.
7. Migrate aichats next, because it has the largest row count and current integrity failure.
8. Migrate x, finances, media, communications.
9. Migrate smaller static lanes.

## Verification Checklist

Backend:

- `python -m backend.children.contracts --validate`
- `python backend/sync/manager.py verify-mother --json`
- `python -m backend.sync.palimpsest_projection --json`
- `curl -s http://127.0.0.1:8790/api/status?counts=1`
- `curl -s http://127.0.0.1:8790/api/registry?detail=1`
- `curl -s http://127.0.0.1:8790/api/infra/status`
- `curl -s http://127.0.0.1:8790/api/annotation/overview`

Product surfaces:

- dashboard/sidebar count changes after a lane mutation
- tools page count/action state changes after a lane mutation
- annotation page pending/enhanced counts change after annotation
- source labels correctly distinguish father product rows from child/source-detail exceptions

Redis:

- every cached UI route declares source lane impact
- stale cache bypasses to Postgres
- cache keys include freshness/source metadata
- cache can be rebuilt from Postgres/Palimpsest

Kafka/Redpanda:

- every action event has lane, tool_id, action_type, idempotency key, lock scope
- consumer delivery proof is visible when infra is running
- dead-letter and duplicate suppression are explicit
- no action event claims durable truth without Postgres/Palimpsest mutation proof

## Immediate Next Task

Start the meetings contract pilot.

The aichats mother metadata repair has already been executed as a narrow write with before/after verification.
