# Suite Current Data System - 2026-06-21

This is the current active data-system truth for Suite v1.5 after the registry
and typed-child-table work. Older dated files under `documentation/` and
`agent-ops/reports/` are historical evidence unless they are explicitly linked
from this file as current.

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
| Mother/control map | `suite_data_registry` | 208 | table, row type, source lane, consumption lane, ID, index, privacy, cardinality rules |
| Father timeline spine | `palimpsest` | 6,271 | shared parent timeline/index/search spine |
| AI Chat child | `aichats` | 269,311 | first detailed one-to-many typed source mirror |
| Other child tables | `x`, `meetings`, `switchboard`, `agentops`, `maps`, `charts`, `articles`, `youtube`, `notes`, `media`, `communications` | 1,924 total | typed-ready domain children |

Live product shape:

| Metric | Value |
|---|---:|
| Public product tables | 14 |
| Product columns | 522 |
| Registry rows | 208 |
| Child tables | 12 |
| Child tables with primary IDs | 12 |
| Child tables with `palimpsest_id` parent link | 12 |
| Child tables with `row_type` | 12 |
| Child tables with `source_lane_id` | 12 |
| Child orphan rows | 0 |
| Duplicate child primary-key groups | 0 |

## Spine Diagram

```mermaid
flowchart TD
    registry["suite_data_registry<br/>mother/control map<br/>208 rows"]
    pal["palimpsest<br/>father timeline spine<br/>6,271 rows"]

    sources["Source lanes<br/>Codex local, Claude local, ChatGPT web, Claude web,<br/>X scraper, meeting bric, task ledger, Matrix, public data"]
    consumers["Consumption lanes<br/>Status, Switchboard, data browser, newspaper,<br/>Palimpsest UI, observability, dashboards"]

    registry -->|"defines contracts"| pal
    registry -->|"registers source lanes"| sources
    registry -->|"registers consumption lanes"| consumers

    pal -->|"palimpsest_id"| aichats["aichats<br/>269,311 rows<br/>chat/message/token/tool/model"]
    pal -->|"palimpsest_id"| x["x<br/>1,359 rows<br/>post"]
    pal -->|"palimpsest_id"| meetings["meetings<br/>13 rows<br/>meeting"]
    pal -->|"palimpsest_id"| switchboard["switchboard<br/>101 rows<br/>task"]
    pal -->|"palimpsest_id"| agentops["agentops<br/>70 rows<br/>note"]
    pal -->|"palimpsest_id"| maps["maps<br/>169 rows<br/>map"]
    pal -->|"palimpsest_id"| charts["charts<br/>147 rows<br/>chart"]
    pal -->|"palimpsest_id"| articles["articles<br/>44 rows<br/>article"]
    pal -->|"palimpsest_id"| youtube["youtube<br/>8 rows<br/>video"]
    pal -->|"palimpsest_id"| notes["notes<br/>0 rows<br/>typed-ready"]
    pal -->|"palimpsest_id"| media["media<br/>18 rows<br/>media"]
    pal -->|"palimpsest_id"| communications["communications<br/>2 rows<br/>message"]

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
