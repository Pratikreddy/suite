# Suite Current Data System - 2026-06-21

This is the current active data-system truth for Suite v1.5 after the registry,
typed-child-table, universal sync, and Annotation canonical-row work. Older
dated files under `documentation/` and `agent-ops/reports/` are historical
evidence unless they are explicitly linked from this file as current.

## 2026-06-28 Annotation And Data-System Update

| Area | Current truth |
|---|---|
| Child tables | 13, because `finances` is now part of the typed child set |
| Annotation contract | one canonical logical item per model call |
| Annotation live monitor | backend-rendered HTML at `/annotation/live?run_id=<run_id>` |
| Annotation review | backend-rendered HTML at `/annotation/review?type=<lane>&run_id=<run_id>&limit=200` |
| Model output | OpenRouter JSON object mode plus backend JSON repair/salvage |
| Current stopped X run | `ann-x-mqwyvll0-6d593a`: 140 written, 22 failed, stopped by operator |
| Old Annotation notes | mock/dead-image/capped-viewer/pre-canonical notes are historical only |
| Data-lane agent guide | `documentation/2026-06-28-data-lane-stories-and-agent-guide.md` |

## Product Read Contract

Normal product UI must read and proclaim Palimpsest father rows as the outward
data surface: `source: palimpsest father`.

Child tables are internal ingest/source-detail/admin surfaces only. If a UI or
API reads a child table directly, it must label that read as
`source: child table/internal` and keep the reason visible. Current intentional
exceptions are:

| Surface | Classification | Reason |
|---|---|---|
| `/api/data/table` | admin/source-detail exception | generic live table inspector for shape, source detail, and debugging |
| `/api/palimpsest/tool/<tool>` | tool/source-detail exception | operator tool pages need lane-specific child detail and controls |
| `/api/palimpsest/aichat/*` | child detail exception | message/tool/token rows live in the `aichats` child mirror |
| `/api/palimpsest/meeting/*` | child detail exception | transcript, media, and validation artifacts live behind the meeting father row |

The mother table, `suite_data_registry`, controls row types, source lanes,
consumption lanes, IDs, privacy, and cardinality. Child and father rows must use
registry-derived identity; do not add a new durable ID level to solve a UI
problem.

Many child facts can become one canonical Palimpsest father row for product and
annotation consumption. Duplication between the canonical father row and child
detail rows is acceptable. Outward consumption should prefer the father row.

The current read API exposes this as `/api/read-contract` and also embeds the
contract in `/api/status`, `/api/data/table`, `/api/search/newspaper`, and
`/api/annotation/rows`.

## Snappy UI / Slow Surface Contract

The data contract includes perceived-performance proof. A product endpoint or
page can be slow, but it must expose enough facts to debug why.

| Rule | Current contract |
|---|---|
| Timing metadata | Product endpoints should expose route/build/query timing where available, row counts, `total_available`, `has_more`, data source, and freshness |
| Immediate UI response | Clicks update selected state immediately, then show loading state, then fill data |
| Big-list handling | Use snippets, lazy loading/load more/windowing, and truthful shown-of-total counts |
| Child/admin cost | Expensive child-table/admin reads are labeled and do not block Palimpsest father product views |
| Overview latency | Suite Overview must include slow endpoints/actions plus recent latency/failure summaries from real logs, action ledgers, DB/catalog facts, or explicit unavailable labels |
| Redis boundary | Redis is optional derived cache/status acceleration only after measurement; it is not a universal slowness fix |
| ClickHouse boundary | ClickHouse is an optional analytical mirror for append-heavy events/logs/costs/latency/dashboard scans; it is not durable row truth |
| Kafka/Redpanda boundary | Kafka-compatible broker / local Redpanda candidate is for ordered action orchestration, not UI rendering speed by itself |

## Cache Contract

The runtime may add Redis as a derived read-model cache, but only behind the
Postgres/Palimpsest truth layer.

```text
canonical path: source/action -> Postgres/Palimpsest -> API -> UI
fast path:      source/action -> Postgres/Palimpsest -> Redis cache -> API -> UI
fallback path:  Redis miss/down/stale -> Postgres/Palimpsest -> API -> UI
```

This means:

- A cache miss can make a view slower, but it must not make it incorrect.
- A stale cache must be detectable by version/freshness metadata and bypassed.
- UI cards/lists should be cacheable as read models only after their underlying
  Palimpsest father or child-source exception is clear.
- Redis is acceptable for recent activity, status snapshots, endpoint summaries,
  route latency windows, expensive count summaries, and UI-ready card payloads.
- Redis is not acceptable as the only home for annotation results, action
  outcomes, source rows, IDs, meeting artifacts, finance rows, or cost events.
- Cache rebuilding must be possible from Postgres/Palimpsest without any private
  data loss.

## Analytical Mirror Contract

ClickHouse can become a first-hit analytical layer for heavy read questions, but
only as a mirror populated from Palimpsest/Postgres events, logs, or approved
sync/outbox rows.

```text
fast analytics:
  API -> ClickHouse mirror -> UI

fallback analytics:
  ClickHouse stale/down/missing -> Postgres/Palimpsest -> UI
```

Good ClickHouse surfaces are cost analytics, model latency, API route
percentiles, UI interaction telemetry, annotation run history, newspaper/source
rollups, and agent/tool behavior timelines.

Bad ClickHouse surfaces are canonical writes, identity minting, current
`annotation_json`, finance truth, meeting artifact truth, source ingestion
truth, and anything that must be correct even if the analytical mirror is down.

Every ClickHouse-backed response must expose freshness and fallback metadata:
`source=clickhouse_mirror`, high-water mark, generated_at, and fallback status.

## 2026-06-28 UX/Data-Contract Pass

| Area | Current behavior |
|---|---|
| Annotation review | in-app review keeps table view, defaults to a useful minimal column set, supports column toggles, optional card mode, and per-cell Read more/Collapse for long text/arrays/objects |
| Review row count | in-app review requests up to 2,000 rows from `/api/annotation/rows`; old 20/50-row panel screenshots are not the current cap |
| Suite overview | shows total rows, latest timestamp, and last-24h counts when a timestamp column exists; if exact last-pull state is unavailable, it does not fake a pull delta |
| Sidebar recency | last visited page/tool is stored in localStorage and surfaced near the top of the nav |
| Newspaper | existing newspaper data source now renders into fixed visual sections and rotates stories in stable slots |
| Source labels | product projections say `source: palimpsest father`; child/admin detail reads say `source: child table/internal` |

## Data Lane Contract

| Rule | Current truth |
|---|---|
| Mother | `suite_data_registry` defines table, row type, source lane, consumption lane, ID, privacy, and cardinality contracts |
| Father | `palimpsest` stores one canonical parent/timeline row per logical item |
| Child | each typed child table stores the domain row or bounded evidence rows and must link to the father `palimpsest_id` |
| Annotation | writes current `annotation_json` on the father row and preserves retries under `versions[]` |
| Metadata | `metadata_json` stores source context, packet context, telemetry, and structured lane details; it is not the annotation column |
| Board columns | Metadata checked means the lane can run pending rows; Annotated means completed rows are available to review, including partial coverage |
| New data | source lane -> mother/control registration -> father row -> child row -> metadata checked -> annotated -> relationships later |

## Current Runtime

| Surface | Current truth |
|---|---|
| Branch | `main` |
| Read API and Status | `http://127.0.0.1:8790` |
| Switchboard | `http://127.0.0.1:8790/switchboard` |
| Palimpsest UI | `http://127.0.0.1:8788` |
| Live storage engine | Postgres |
| Engine switch | `runtime/suite-db.json` |
| SQLite role | rollback/local fallback only |
| Source/control gate | `suite-data-gate.json` |

## Product Tables

| Layer | Table(s) | Rows | Role |
|---|---|---:|---|
| Mother/control map | `suite_data_registry` | 235 | table, row type, source lane, consumption lane, ID, index, privacy, cardinality rules |
| Father timeline spine | `palimpsest` | 21,221 | shared parent timeline/index/search spine |
| AI Chat child | `aichats` | 351,780 | detailed one-to-many typed source mirror |
| X child | `x` | 15,237 | post plus bounded evidence/provenance rows |
| Finance child | `finances` | 11,502 | transaction rows and user/manual tag context |
| Other child tables | `meetings`, `switchboard`, `agentops`, `maps`, `charts`, `articles`, `youtube`, `notes`, `media`, `communications` | 760 total | typed-ready domain children |

Live product shape:

| Metric | Value |
|---|---:|
| Public product tables | 15 |
| Registry rows | 235 |
| Child tables | 13 |
| Child tables with primary IDs | 13 |
| Child tables with `palimpsest_id` parent link | 13 |
| Child tables with `row_type` | 13 |
| Child tables with `source_lane_id` | 13 |
| Child orphan rows | 0 |
| Duplicate child primary-key groups | 0 |

## Spine Diagram

```mermaid
flowchart TD
    registry["suite_data_registry<br/>mother/control map<br/>235 rows"]
    pal["palimpsest<br/>father timeline spine<br/>21,221 rows"]

    sources["Source lanes<br/>Codex local, Claude local, ChatGPT web, Claude web,<br/>X scraper, meeting bric, task ledger, Matrix, public data"]
    consumers["Consumption lanes<br/>Status, Switchboard, data browser, newspaper,<br/>Palimpsest UI, observability, dashboards"]

    registry -->|"defines contracts"| pal
    registry -->|"registers source lanes"| sources
    registry -->|"registers consumption lanes"| consumers

    pal -->|"palimpsest_id"| aichats["aichats<br/>351,780 rows<br/>chat/message/token/tool/model"]
    pal -->|"palimpsest_id"| x["x<br/>15,237 rows<br/>post/evidence"]
    pal -->|"palimpsest_id"| meetings["meetings<br/>14 rows<br/>meeting"]
    pal -->|"palimpsest_id"| switchboard["switchboard<br/>121 rows<br/>task"]
    pal -->|"palimpsest_id"| agentops["agentops<br/>172 rows<br/>note"]
    pal -->|"palimpsest_id"| maps["maps<br/>169 rows<br/>map"]
    pal -->|"palimpsest_id"| charts["charts<br/>147 rows<br/>chart"]
    pal -->|"palimpsest_id"| articles["articles<br/>44 rows<br/>article"]
    pal -->|"palimpsest_id"| youtube["youtube<br/>8 rows<br/>video"]
    pal -->|"palimpsest_id"| notes["notes<br/>0 rows<br/>typed-ready"]
    pal -->|"palimpsest_id"| media["media<br/>59 rows<br/>media"]
    pal -->|"palimpsest_id"| communications["communications<br/>22 rows<br/>message"]
    pal -->|"palimpsest_id"| finances["finances<br/>11,502 rows<br/>transaction"]

    sources -->|"source_lane_id + source_record_id"| aichats
    sources -->|"source_lane_id + source_record_id"| x
    sources -->|"source_lane_id + source_record_id"| meetings
    sources -->|"source_lane_id + source_record_id"| switchboard
    sources -->|"source_lane_id + source_record_id"| agentops
    sources -->|"source_lane_id + source_record_id"| maps
    sources -->|"source_lane_id + source_record_id"| charts
    sources -->|"source_lane_id + source_record_id"| articles
    sources -->|"source_lane_id + source_record_id"| youtube
    sources -->|"source_lane_id + source_record_id"| notes
    sources -->|"source_lane_id + source_record_id"| media
    sources -->|"source_lane_id + source_record_id"| communications
    sources -->|"source_lane_id + source_record_id"| finances

    aichats --> consumers
    x --> consumers
    meetings --> consumers
    switchboard --> consumers
    agentops --> consumers
    maps --> consumers
    charts --> consumers
    articles --> consumers
    youtube --> consumers
    notes --> consumers
    media --> consumers
    communications --> consumers
    finances --> consumers
```

## Child Table Contracts

| Child table | Present row types | Registered source lanes | Registered consumption lanes | Current state |
|---|---|---|---|---|
| `aichats` | `message`, `tool_call`, `token_receipt`, `model_usage`, `chat` | `chatgpt_web`, `claude_local`, `claude_web`, `codex_local` | usage, browser, heatmap, tool/model/token views | detailed synced |
| `x` | `post` | `x_scraper`, `twit_db`, `screenshot_store` | timeline, browser, media, newspaper, search | typed-ready |
| `meetings` | `meeting` | `meeting_bric`, `screen_recordings`, `transcripts` | library, transcript, status, search | typed-ready |
| `switchboard` | `task` | `switchboard_task_ledger`, `git`, `actions` | task ledger, status, branch view | typed-ready |
| `agentops` | `note` | `canonical_editor`, `plans`, `reports` | manager, audit, evidence | typed-ready |
| `maps` | `map` | `pratikr_public_data`, `map_assets` | map browser, search | typed-ready |
| `charts` | `chart` | `pratikr_public_data`, `chart_assets` | chart browser, search | typed-ready |
| `articles` | `article` | `pratikr_public_data`, `articles_ts` | article browser, search | typed-ready |
| `youtube` | `video` | `youtube`, `public_data` | video browser, search | typed-ready |
| `notes` | none yet | `notes_ocr`, `image_scan` | note browser, OCR search | typed-ready, 0 rows |
| `media` | `media` | `media_library`, `media_compressor` | media browser, file view | typed-ready |
| `communications` | `message` | `matrix_element`, `media_refs` | conversation browser, search | typed-ready, degraded/partial |
| `finances` | `transaction`, tag/context rows | finance import/manual tagging lanes | ledger, charts, annotation, search | typed-ready; manual/user tags must persist on row/context |

## Read Surfaces

| Endpoint | Purpose |
|---|---|
| `/api/health` | live engine, node, privacy, freshness |
| `/api/status` | full status JSON |
| `/api/data/tables` | product table list |
| `/api/data/table?table=<table>&limit=5` | read-only product table rows |
| `/api/switchboard/task-ledger` | Switchboard task rows |
| `/api/search/newspaper?limit=8` | read-only newspaper/search projection |
| `/api/palimpsest/observability` | source-lane health and observability |
| `/switchboard` | Switchboard page served by read API |
| `:8788` | Palimpsest HTML UI |

## Hygiene Notes

Tracked-file scan found no tracked `__pycache__`, `.pyc`, SQLite database,
Postgres dump, runtime observability output, runtime log, runtime backup, raw
private export, or runtime-generated JSONL file.

Tracked JSONL files are intentional small source/control artifacts:

- `agent-ops/canonical-edits/suite-edit-log.jsonl`
- `agent-ops/generated/agent-timestamps.jsonl`
- `agent-ops/proof/talk-to-agent.jsonl`
- `agent-ops/proof/talk-to-chrome.jsonl`
- `palimpsest/tools/twitter/backend/tests/fixtures/legacy/*.jsonl`

The tracked deployment archive
`documentation/deploy/suite-v1-dot47-20260604.tar.gz` is a historical deploy
artifact, not runtime junk. It should only be removed in a separate deploy-docs
cleanup if `.47` packaging is replaced.

Ignored runtime/private folders still contain local generated files, caches,
virtualenvs, DB files, private Palimpsest artifacts, and observability JSONL.
They are intentionally not part of the commit.

## Current Guardrails

- No raw private chat/source exports should be committed.
- Read routes must stay read-only and must not trigger sync/materialization.
- `aichats` sync is manual and must not run on startup.
- Non-AI child table syncs must be explicit, table-scoped tasks.
- Column trimming is not approved in this pass; sparse typed-readiness columns
  remain `monitor` / `trim_later`.
