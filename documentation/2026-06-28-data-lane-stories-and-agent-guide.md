# Data Lane Stories And Agent Guide - 2026-06-28

This is the current product contract for adding, syncing, annotating, and
reviewing Suite data. Older lane notes are historical unless they agree with
this file.

## Annotation Board Columns

| Column | Meaning | What a card means |
|---|---|---|
| Inserted | raw/source data exists but the annotation contract is not ready | do not annotate yet |
| Metadata checked | the lane has a packet builder, prompt, model, and lane-owned output fields | drag this card to annotate pending rows |
| Annotated | at least one logical item in the lane has `annotation_json` | review what is finished now, even if the lane is partial |
| Relationships later | relationship building is intentionally after annotation coverage | locked until annotation is good enough |

The 526 X rows are not stored in the Metadata column. They are written on the
father `palimpsest` rows as `annotation_json` plus telemetry in
`metadata_json.annotation_telemetry`. The old UI only moved the whole X card to
Annotated at 100 percent coverage, which made partial progress look invisible.
The board now shows a review card in Annotated as soon as a lane has completed
rows while keeping the run card in Metadata for remaining pending rows.

## Snappy UI / Slow Surface Contract

Every product surface must make slowness diagnosable instead of hiding it.
Redis does not fix all slowness, and Kafka-compatible brokers such as a future
local Redpanda candidate do not make UI rendering fast by themselves.

| Surface rule | Contract |
|---|---|
| Endpoint timing | Product endpoints should expose route/build/query timing where available, source label, freshness, rows returned, `total_available`, and `has_more` |
| Click response | UI updates selected state immediately on click, shows a loading state for that selection, then fills data when the endpoint returns |
| Big lists | Use snippets, lazy loading/load more/windowing, and truthful shown-of-total counts |
| Child/admin reads | Expensive child-table/admin reads are labeled `source: child table/internal` and must not block Palimpsest father product views |
| Overview | Suite Overview shows slow endpoints/actions and recent latency/failure summaries from read API logs, action ledgers, DB/catalog facts, or an explicit unavailable label |
| Redis | Optional derived cache/status/recent-activity acceleration only after measurement |
| ClickHouse | Optional analytical mirror for events/logs/costs/latency/rollups after SQL truth is proven |
| Kafka/Redpanda | Kafka-compatible broker / local Redpanda is for ordered action orchestration, not UI rendering speed by itself |

## Cache Use For Future Agents

When a lane or card becomes slow, do not jump straight to a new source of truth.
The logical order is:

```text
write path: source/action -> mother registry -> father palimpsest -> child detail
read path:  palimpsest father or labeled child exception -> optional Redis cache -> UI
fallback:   Redis miss/down/stale -> same SQL read path -> UI
```

Agent rules:

- Add the SQL/Palimpsest query first and prove it is correct.
- Add timing, row count, `total_available`, `has_more`, source label, and
  freshness metadata before adding cache.
- Only then add Redis as a derived read-model cache for the specific slow shape.
- Use ClickHouse only when the slow shape is analytical: event history, logs,
  costs, latency, rollups, or dashboard scans across many rows.
- Cache keys must include lane/table/version/freshness. UI should expose
  `cache=hit|miss|bypass|stale` when useful.
- If Redis is unavailable, the UI must still work from SQL. It can be slower,
  but it cannot show fake counts, old balances, or stale card rows as truth.
- Do not use Redis for annotation writes, source ingestion, finance truth,
  meeting artifacts, durable IDs, or cost events.
- If ClickHouse is unavailable or stale, the API must fall back to
  Postgres/Palimpsest and expose the fallback in response metadata.

## Logical Progression For New Data

| Step | Layer | Required result |
|---:|---|---|
| 1 | Source lane | A real source exists: file, DB, API, export, ledger, media store, or manual action |
| 2 | Mother/control | `suite_data_registry` has the table, row type, source lane, consumption lane, privacy, ID, and cardinality contract |
| 3 | Father spine | `palimpsest` has one canonical parent row per logical item with a deterministic `palimpsest_id` |
| 4 | Child table | the typed child row has its own deterministic child id and links back to the father row |
| 5 | Metadata checked | packet builder, prompt, output fields, model, and preflight checks are ready |
| 6 | Annotated | `annotation_json` is written on the father row, with version history and telemetry |
| 7 | Review | backend review pages and UI cards show all completed rows, costs, latency, failures, and versions |
| 8 | Relationships | relationship extraction runs only after annotation quality is acceptable |

No row should sit in `palimpsest` or a child table without passing through the
mother/control contract first. The mother table does not replace the father or
child IDs; it defines how they are minted and validated.

## Identity Contract

| ID / field | Owner | Purpose |
|---|---|---|
| `child_table` | `suite_data_registry` | says which typed table owns the domain row |
| `row_type` | registry + child row | says what kind of row this is inside the table |
| `row_type_registry_id` | registry-derived metadata | stable row-type contract id |
| `mother_registry_id` / `mother_row_type_registry_id` | registry-derived metadata | proves the row came through the mother/control contract |
| `palimpsest_id` | father spine | canonical timeline/search parent id |
| child primary id, for example `x_id` / `aichat_id` / `finance_id` | child table | deterministic domain-row id |
| `source_lane_id` | registry + child row | source lane that produced the row |
| `source_record_id` | source adapter | stable source-local id |
| `source_event_id` | source adapter when available | event-level id for messages, runs, tool calls, or receipts |
| `data_id` | annotation packet | type-local logical item id sent to the model |
| `content_hash` | source adapter | change detection and idempotency |
| `metadata_json` | father + child | structured source metadata, packet context, telemetry, and lane-specific details |
| `annotation_json` | father row | current annotation envelope plus preserved `versions[]` when retried |
| `events_json` | father row | machine-readable activity and annotation events |

## Data Stories

| Data type | Product story | Canonical item | Supporting rows/assets | Annotation story |
|---|---|---|---|---|
| X | saved/public posts and threads worth researching | one post/thread entity | bounded comments, media refs, links, repo/page snapshots, metrics as nested evidence or provenance | dense visual + text extraction, repos/domains/claims, evidence summary |
| AI chats | conversations with agents, tools, costs, and decisions | one chat/conversation/session unit | messages, token receipts, tool calls, model usage, telemetry | summarize decisions, action items, tool usage, files, open questions, costs |
| Meetings | screen-recorded or transcript-backed meetings | one meeting unit | transcript, screenshots, compressed proxy refs, artifacts | annotate transcript/artifacts, not raw video |
| Communications | Matrix/user-agent messages and threads | one message/thread unit | attachments, media refs, participants, delivery metadata | topics, response needs, artifacts, links, follow-ups |
| Finances | transaction ledger and manual/user tags | one transaction or bounded finance fact | user tags and account/counterparty metadata | category, merchant, recurring signals, follow-up, user tag preservation |
| Media | reusable media objects and screenshots | one media item | compressed/stored file, OCR, dimensions, source refs | detailed visual description, OCR, provenance, safety |
| Charts | chart images and chart-like screenshots | one chart/figure | image refs, OCR, source page metadata | chart type, axes, units, visible data, trend, uncertainty |
| Maps | map images and map-like visualizations | one map/geo visual | image refs, OCR, source page metadata | map form, regions, legend, symbols, place/entity extraction |
| Articles | public article/feed items | one article/content item | source URL, excerpt, topic metadata | claims, entities, usefulness, domains, tags |
| YouTube | public video records | one video item | URL, channel, thumbnail/transcript refs if available | topic, entities, claims, usefulness, next actions |
| Switchboard | operational tasks and closeouts | one task/brick/closeout item | ledger refs, dependencies, proof paths | decisions, blockers, owner, next action, evidence |
| Agent Ops | manager notes, research, proof, canonical edits | one operational note/evidence item | canonical edit refs, proof paths, source doc refs | decisions, broken edges, follow-ups, verification |
| Notes | OCR/imported notes once a real source exists | one note/document/page unit | OCR chunks/images only when source exists | blocked until real OCR/source rows exist |

## Adding A New Data Type

Use this checklist before writing code:

| Step | Required action |
|---:|---|
| 1 | Write the product story: what is one logical item, who uses it, and what should the UI show |
| 2 | Choose the source of truth and prove it exists locally or through an explicit connector |
| 3 | Register the table/source/row type/consumption lane in `suite_data_registry` through the existing registry path |
| 4 | Define deterministic ids: source id, type-local data id, father `palimpsest_id`, child primary id, row type registry id |
| 5 | Add or extend the explicit sync adapter; it must be idempotent and must not run from GET/read routes |
| 6 | Upsert the father row first, then the child row with the father id and mother/row-type metadata |
| 7 | Add structural proof: duplicate ids, missing required ids, orphan child rows, source rows seen, rows inserted/updated |
| 8 | Add a packet builder or extend the generic packet builder; one model call must receive one canonical logical item |
| 9 | Add lane-owned output fields and a prompt version; never rely on generic gist/tags alone |
| 10 | Add review/failure/telemetry read surfaces before any bulk run, including timing and shown-of-total metadata for slow-surface diagnosis |
| 11 | Update documentation, Agent Ops, and Switchboard with evidence and broken edges |
| 12 | Run read-only previews and syntax checks, then only run paid annotation with a small exact-row sample or a clear cap |

## Adding A Row Type To An Existing Data Type

| Step | Required action |
|---:|---|
| 1 | Confirm the row type is a bounded supporting fact, not a disguised new primary product item |
| 2 | Add the row type registry entry and stable `row_type_registry_id` metadata |
| 3 | Decide whether it should be product-visible, nested in `metadata_json`, or raw provenance only |
| 4 | Update the sync adapter to emit the row type idempotently |
| 5 | Update packet construction only if the model genuinely needs that evidence |
| 6 | Keep row counts sane: usually 0-6 supporting rows per logical item unless there is a hard reason |
| 7 | Add diagnostics for child rows per father and excessive child count |

## Annotation Versions

| Version behavior | Rule |
|---|---|
| First pass | writes current `annotation_json` with `annotation_version` and telemetry |
| Retry | must use exact row ids and `save_as_version=true` when the row is already annotated |
| Preservation | older annotation moves into `annotation_json.versions[]`; it is not deleted |
| Current view | review pages show the current annotation plus telemetry and version metadata |
| Bulk drag/drop | annotates pending unannotated rows; it is not the correct path for v0-to-v1 retry |

## Agent-Friendly Annotation UI

| Requirement | Current contract |
|---|---|
| Machine-readable progress | `/api/annotation/run-status?run_id=<id>` |
| Human review | `/annotation/review?type=<lane>&run_id=<id>&limit=<n>` |
| Failure review | `/annotation/failures?run_id=<id>` |
| Telemetry | `/api/annotation/telemetry?type=<lane>&limit=<n>` |
| Packet preview | `/api/annotation/packet-preview?type=<lane>` |
| Backend HTML fallback | review/failure/live pages are backend-rendered and do not depend on the SPA panel |
| UI board | Metadata card means run pending rows; Annotated card means review completed rows |

Agents should use the backend endpoints for truth and the browser UI for
operator ergonomics. The UI must not be the only place where progress, cost,
latency, failures, or packets are visible.
