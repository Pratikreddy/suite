# Suite QoL, Observability, Redis/Kafka Plan - 2026-06-29

This is a documentation-only planning note. It does not approve code changes,
service restarts, paid annotation, new infrastructure installs, or schema
changes. Treat older notes as historical when they conflict with the rules
below.

## Scope

| Area | Rule |
|---|---|
| Product UI reads | Normal product UI reads Palimpsest father projections only |
| Child tables | Child tables are ingest, admin, source-detail, or operator exceptions and must be labeled as such |
| Identity | No father or child row exists without registry, mother, type, and source IDs |
| Annotation UI | Movement, running state, review state, and completed-row viewing must be visible and bounded |
| Observability | Restore useful local Suite status without inventing a large monitoring stack first |
| Redis/Kafka | Research and plan only until explicitly approved |
| Media ingestion | Manual desktop screenshots are `lane=screenshots`, `type=desktop_screenshot` unless schema docs say otherwise |
| Bots | Placeholder page only |

## SQL -> Cache -> UI Principle

Redis should be treated as a speed layer in front of SQL, not as a second truth.
The product rule is:

```text
source/action/import
  -> Postgres + Palimpsest durable truth
  -> derived Redis read-model cache, if configured
  -> API
  -> UI
```

The fallback rule is equally important:

```text
Redis miss / Redis down / stale cache version
  -> bypass cache
  -> read Postgres + Palimpsest directly
  -> rebuild or refresh cache asynchronously when safe
```

Hard rules:

- Postgres/Palimpsest remains the canonical store for every durable row, event,
  annotation, cost, meeting artifact, source fact, finance row, and identity.
- Redis may cache UI-ready projections, status snapshots, recent activity,
  shown-of-total counts, slow endpoint summaries, and card/list payloads.
- Redis must not be required for correctness. A cold cache should make the UI
  slower, not wrong.
- Cache payloads need freshness metadata: source table/lane, version or
  high-water mark, generated_at, TTL policy, and fallback reason when bypassed.
- Every cacheable API response should still expose source labels:
  `source: palimpsest father` or `source: child table/internal`.
- Cache invalidation must be event/version based where possible, not a hidden
  timer that can silently serve old data.
- Do not cache fake balances, fake row counts, fake newspaper totals, or any
  value that is not traceable back to Postgres/Palimpsest.

Decision:

| Layer | Role | Can be source of truth? |
|---|---|---:|
| Postgres | durable runtime database | yes |
| Palimpsest father rows | product/search/timeline/annotation truth | yes |
| Typed child tables | ingest/source-detail truth linked to father | yes, internally |
| Redis | derived read cache/status/time-series/card payloads | no |
| ClickHouse | analytical serving mirror for events/logs/costs/large dashboard scans | no |
| UI localStorage | preference/selection only | no |
| Kafka/Redpanda | ordered action/event transport if approved | no |

## ClickHouse Analytical Mirror

ClickHouse makes sense for Palimpsest-style analytical reads when the question
is "scan/slice/aggregate a lot of events quickly." It should not be treated as
the row owner. The product shape should be:

```text
canonical write:
  source/action/import -> Postgres + Palimpsest

analytical mirror:
  Postgres/Palimpsest event outbox or CDC/sync -> ClickHouse

fast analytical read:
  API -> ClickHouse mirror -> UI

fallback read:
  ClickHouse unavailable/stale/missing -> API -> Postgres/Palimpsest -> UI
```

Use ClickHouse for:

| Good ClickHouse fit | Why |
|---|---|
| AI request cost and latency events | append-heavy, time-windowed, grouped by model/feature/user/workflow |
| UI interaction telemetry | many small append events queried by page/session/action |
| API route latency logs | percentile and time-series dashboards |
| Annotation telemetry | per-run/per-row cost, tokens, failures, quality flags |
| Newspaper/source aggregation | fast grouped slices across many Palimpsest father rows |
| Suite status history | table sizes, row growth, slow endpoints, action success/failure over time |
| Agent behavior events | actor/session/tool/action timelines and rollups |

Do not use ClickHouse for:

| Bad ClickHouse fit | Reason |
|---|---|
| source-of-truth writes | Postgres/Palimpsest owns durable row truth |
| row ID minting | IDs come from mother/registry/father/child contracts |
| annotation_json current value | father row remains current product truth |
| finance transaction truth | SQL remains auditable durable ledger |
| meeting artifact truth | artifact paths/validation remain canonical in SQL/source storage |
| arbitrary UI state | use URL/localStorage/API state, not analytical mirror truth |

Minimum mirror contract:

- Every ClickHouse row must have `palimpsest_id` when tied to a product item.
- Every event row must have `event_id`, `event_type`, `occurred_at`,
  `actor_type`, `actor_id`, `surface`, `workflow_id`, and `schema_version`.
- Every mirrored batch must record a high-water mark so the API can say
  `clickhouse_fresh=true|false`.
- If ClickHouse is stale or unreachable, the API must bypass it and use SQL.
- The UI must expose source/fallback metadata for analytical cards:
  `source=clickhouse_mirror`, `fallback=postgres`, or `source=palimpsest`.

Redis vs ClickHouse:

| Layer | Best for | Not for |
|---|---|---|
| Redis | hot key/value read models, current status snapshots, recent activity, short TTL card payloads | analytical scans, durable truth |
| ClickHouse | event/log/telemetry/time-series aggregation and fast dashboard scans | OLTP writes, canonical row ownership |
| Postgres/Palimpsest | durable truth, identity, current product rows, fallback reads | pretending every dashboard scan must be instant without a mirror |

## Priority Task List

Status words are literal. Done rows are struck through only when current repo
files or pushed commit state prove the work exists.

| Priority | Status | Task | Required proof / next check |
|---:|---|---|---|
| P0 | ~~done~~ | ~~AI chat hot-path DDL deadlock fix is pushed in commit `07cd9b6` on `origin/main`.~~ | Verified by `git log`: `07cd9b6 (HEAD -> main, origin/main) fix(suite): harden parallel action pulls`. |
| P0 | ~~done~~ | ~~Meeting scanner processor path fix is pushed in commit `07cd9b6` on `origin/main`.~~ | Verified by `git log`: same pushed commit. |
| P0 | ~~done~~ | ~~Fresh AI chat action `aichat-local-pull-14be7afeb3` finished `ok`.~~ | Recorded in this doc and `agent-ops/research.md`; re-check action API before using as live-current proof. |
| P0 | ~~done~~ | ~~Meeting doctor reports `ready` and `process_meeting_exists=true`.~~ | Recorded in this doc and `agent-ops/research.md`; re-run doctor before a new real meeting run. |
| P0 | pending | Add action writer orchestrator/queue policy so heavy writers are serialized or coordinated before concurrent use. | Define idempotency keys, lock scope, retry/dead-letter behavior, and event packet shape before code. |
| P0 | pending | Audit all action paths for runtime DDL and move schema repair into explicit operator/migration commands. | Produce path list plus pass/fail result; no hidden DDL in normal pull/annotation/meeting actions. |
| P0 | pending | Enforce product read contract: normal UI reads Palimpsest father projections; direct child reads are admin/debug/source-detail only. | Add or run a route/read-surface audit and label every exception. |
| P0 | pending | Add Snappy UI / Slow Surface contract to product endpoints and views. | Endpoints expose timing/row-count metadata; UI selected state updates immediately, then loading state, then data fill. |
| P0 | pending | Build annotation review operator surface that always shows snippets, read-more, column picker, fixed bounded box, and all matching completed rows. | Verify against `/api/annotation/rows` and browser/review page for a real lane. |
| P0 | pending | Fix dynamic packet panel so it follows the current packet/row, not the first stale packet. | Verify with a moving run or packet sequence and exact row/run id in the panel. |
| P1 | pending | Show annotation lane/card running state and preserve partial-review behavior while a lane still has pending rows. | Verify card movement/status while a run is active and completed rows are reviewable. |
| P1 | pending | Add Tools dynamic ordering by recent activity without click misrouting. | Route by stable tool id, not display index; verify reordered clicks and deep links. |
| P1 | pending | Keep Newspaper fixed sections with rotating Palimpsest-backed stories; no hardcoded `36` as truth. | Verify section totals/count metadata from Palimpsest/read API. |
| P1 | pending | Add meeting screenshot browser alongside video/transcript. | Browse ordered screenshots in the same meeting context with transcript/video identity. |
| P1 | pending | Restore Suite overview live observability: CPU, memory, ports, DB sizes, code lines, action health, feature guard table, deltas. | Source every metric from read API/logs/process/catalog facts or label unavailable. |
| P2 | pending | Keep Bots as a placeholder page only. | Page must not imply bot orchestration/autonomy/scheduled execution exists. |
| P2 | pending | Design Redis derived cache/status/recent-activity/time-series surfaces after measuring slow surfaces. | Architecture note only; cache must be rebuildable and never durable truth. |
| P2 | pending | Design Kafka-compatible action orchestration using local Redpanda as the candidate if installation is later approved. | Architecture note only; topics/events must replay into Postgres/Palimpsest truth. |
| P2 | pending | Add structured content block/document storage plan for rich documents. | Store native blocks/metadata, not one giant plain-text blob. |
| P2 | pending | Add cost/performance event ledger contract for every AI/API/tool/memory request. | Events flow into Palimpsest event ledger with human/agent actor metadata. |

## Requirements

### Product UI Read Rule

Normal product surfaces must read and label Palimpsest father projections as the
outward product data:

```text
source: palimpsest father
```

Child-table reads are exceptions. They are allowed for ingest, admin,
source-detail, operator debugging, and table inspectors, but they must be visibly
labeled:

```text
source: child table/internal
```

If a UI mixes father and child reads, the page must say which rows are product
projections and which are child/source details. Do not let a child table become
the unlabeled product read surface because it is easier to query.

### Mother/Father/Child Identity

The identity spine remains:

| Layer | Responsibility |
|---|---|
| Mother/control | Registry contract: table, row type, source lane, consumption lane, IDs, privacy, cardinality |
| Father | One canonical `palimpsest` row per logical item for product, search, newspaper, annotation, and outside readers |
| Child | Typed source/detail rows, bounded evidence, assets, or provenance linked back to the father |

Hard rules:

- No father row without registry-derived mother/type/source identity.
- No child row without registry-derived mother/type/source identity.
- No child row without a father `palimpsest_id` unless a schema contract
  explicitly marks the row as pre-father staging.
- Child rows collapse to one father row for outside readers.
- Duplicating useful summary fields from child detail into the father projection
  is allowed when it makes product reads stable and fast.
- Do not add a new durable ID layer to solve a UI routing or table-shape problem.

### Annotation UI Contract

The Annotation page must make progress legible to a human operator and to future
agents.

| Requirement | Contract |
|---|---|
| No overflow | Cards and lanes must not overflow their containers; long strings need clamping, scroll, or read-more controls |
| Running state | When annotation starts, the lane/card must visibly move or show running state under Annotated/review progress |
| Partial completion | A lane can remain runnable while completed rows are already reviewable |
| Completed rows | Completed rows must appear in a scrollable viewer with snippets, read-more, and column controls |
| Reusable viewer | The same table/card viewer pattern should serve X, charts, maps, meetings, media, articles, and future lanes |
| Operator truth | Backend status/review/failure surfaces remain the source of truth for run state, cost, failures, and row counts |

Do not let a lane look idle while a paid or long-running annotation job is
active. Do not hide completed rows behind old low caps such as 20, 36, or 50
rows.

### Snappy UI / Slow Surfaces

Do not hide slow surfaces behind vague language. Redis is not a universal
slowness fix. Do not make performance claims without measurement from the
current endpoint, browser proof, logs, or catalog facts.

Contract:

- Every product endpoint should expose enough timing and row-count metadata to
  debug perceived slowness: route time, query/build time where available,
  rows scanned/returned, `total_available`, `has_more`, cache status if any,
  data source, and freshness timestamp.
- UI must update selected state immediately on click, show a loading state for
  the selected surface, then fill data when the endpoint returns.
- Big lists must use snippets, lazy loading/load more/windowing, and truthful
  shown-of-total counts.
- Expensive child-table/admin reads must be labeled as
  `source: child table/internal` and should not block Palimpsest father product
  views.
- Suite Overview must include slow endpoints/actions and recent latency/failure
  summaries from real read API logs, action ledgers, DB/catalog facts, or
  explicitly labeled unavailable sources.
- Redis is optional derived cache/status acceleration only after measurement.
- Kafka-compatible broker / local Redpanda is for ordered action
  orchestration; it does not make UI rendering fast by itself.

### Newspaper

The newspaper product should keep fixed Daily Prophet-style sections while the
stories inside those sections rotate dynamically from Palimpsest-backed father
rows.

Rules:

- Fixed sections are a layout contract, not fixed content.
- Story slots rotate from live Palimpsest-backed counts and eligibility.
- Do not hardcode `36` items as a product truth.
- Counts shown in the newspaper should come from Palimpsest/read surfaces, not
  from mocked card arrays.
- Child/source detail can support story explanation, but the article slot itself
  should be a father projection.

### Bots Page

The Bots page is placeholder-only for now.

Do not imply that bot orchestration, bot autonomy, scheduled bot work, or
production bot execution exists unless a future implementation proves it.

### Meetings Viewer

The meetings viewer must support a screenshot browser alongside the video and
transcript. A user needs to browse all 26 screenshots from a meeting without
leaving the meeting context.

Expected behavior:

- Video, transcript, and screenshot browser share the same meeting identity.
- Screenshots are browseable in order with file/time metadata where available.
- Transcript snippets and screenshots should cross-reference when that mapping
  exists.
- Raw video should not be required for annotation packets when transcript and
  artifacts are sufficient.

### Tools Submenu

The main sidebar must not regain a generic Recent tab. Recency belongs inside
Tools.

Inside Tools:

- Order tools dynamically by last used time or recent activity.
- Keep stable labels and icons so dynamic ordering does not cause click
  misrouting.
- Route clicks by stable tool IDs, not by display index.
- Record enough recent-activity metadata to explain why a tool moved.
- Keep direct URLs/deep links stable even when ordering changes.

The click-misrouting risk is real: dynamic ordering must not bind old click
handlers to new visual positions.

### Suite Overview And Status

Restore practical observability on Suite overview/status. Start from existing
read API, logs, local process state, and database catalog facts before adding a
large monitoring system.

The overview/status surface should show:

| Area | Examples |
|---|---|
| Host health | CPU, memory, disk pressure when available |
| Services | Ports, service names, listener state, process age, last health check |
| Codebase | Code line counts, repo size, important generated/runtime size buckets |
| Storage | DB size, table sizes, row counts, biggest tables, recent growth |
| API | Latency summaries, slow routes, error counts, source of latency data |
| Features | Feature table, guarded features, hardguarded feature permissions |
| Data quality | Missing timestamps, unlabeled sources, orphan checks, child/father count anomalies |

Do not fake precision. If a metric is unavailable, label it unavailable and show
the source that would be needed.

## Data-Source Rules

| Data source | Product use |
|---|---|
| `palimpsest` father row | Normal outward product read and annotation target |
| Typed child table | Source detail, admin/ingest, bounded evidence, operator drilldown |
| `suite_data_registry` | Mother/control contract for row types, IDs, source lanes, and consumption lanes |
| Runtime/log/catalog metrics | Observability inputs |
| Redis | Optional derived hot cache/status/recent-activity acceleration only |
| ClickHouse | Optional analytical mirror for append-heavy events, logs, cost, latency, and dashboard scans |
| Kafka | Optional event sequencing/orchestration only |

GET/read routes must not perform durable ingest writes. If a read surface needs
fresh data, it should report freshness and trigger or link to an explicit sync
path rather than mutating storage invisibly.

## Screenshot And Media Naming Guidance

Manual desktop screenshots should be ingested as:

```text
lane=screenshots
type=desktop_screenshot
```

Use this by default when the source is a user or agent-captured desktop screen,
browser screen, application window, or local visual proof image.

Ask for a new lane/type only when the screenshot is not just a screenshot but a
new product category with distinct product behavior, identity rules, and
annotation expectations.

Examples:

| Input | Default classification |
|---|---|
| Desktop screenshot of Suite UI | `lane=screenshots`, `type=desktop_screenshot` |
| Browser screenshot of a chart page | `lane=screenshots`, `type=desktop_screenshot`, with chart evidence metadata if useful |
| Exported map image intended as a map product item | Existing `maps` lane if schema says it is a map item |
| Meeting still from a meeting recording | Meeting child artifact or screenshot evidence linked to the meeting father row |

Do not create a new lane/type just because a file name is novel. Naming changes
should follow schema documentation and registry contracts.

## Redis/ClickHouse/Kafka Safe Architecture

Redis, ClickHouse, and Kafka-compatible brokers are optional supporting layers.
They do not replace Postgres or the Palimpsest father spine as the source of
truth.

## 2026-06-29 Parallel Action Incident

| Action | Result | Root cause | Immediate fix |
|---|---|---|---|
| AI chat local pull | Failed before fix, passed after fix | Runtime child sync ran `ALTER TABLE ... DROP CONSTRAINT IF EXISTS` in the normal pull path, taking a Postgres `AccessExclusiveLock` and deadlocking with another writer | `backend/children/aichats/sync.py` now checks `pg_constraint` first and returns without DDL when the legacy constraint is absent |
| Meeting Scan Desktop | Failed before fix | Meeting bric resolved the processor to missing `backend/children/scripts/process_meeting.py` while the real processor is `backend/children/meetings/process_meeting.py` | `backend/children/meetings/meeting_bric.py` now separates code root from data root and points at the real processor |
| X collect fresh | Completed | Did not hit the AI-chat schema guard or meeting processor path | No incident fix needed |

This incident is the clearest current example of why Suite needs explicit
action orchestration before encouraging multiple heavy writers in parallel.
Postgres remains the durable Palimpsest ledger. Kafka-compatible orchestration
should sequence or coordinate write jobs. A local Redpanda broker is the
candidate for development only if an infrastructure install is later approved.
Redis can accelerate measured read/status projections and recent-activity
ordering. ClickHouse can serve append-heavy analytical dashboards over events,
costs, latency, and logs. Neither is the source of truth, and neither would by
itself fix a Postgres DDL lock.

Verification:

- Fresh UI/API action proof: `aichat-local-pull-14be7afeb3` finished `ok`.
- AI pull after fix: 52.194s total, 44.63s child sync, 300 inserted, 2 updated.
- Meeting doctor after fix: `status=ready`, `process_meeting_exists=true`.
- Proof screenshot: `agent-ops/proof/2026-06-29-suite-parallel-action-fixes-proof.png`.
- Manual Desktop screenshots ingested under `lane=screenshots`, `type=desktop_screenshot`.

### Redis

Use Redis only after a narrow design is approved.

Good fits:

- Read-through cache for expensive status/read projections.
- Short-lived route/result cache with explicit TTLs.
- Lightweight counters and recent activity snapshots.
- Last-used/recent-activity ordering for Tools if local storage is not enough.

Bad fits:

- Primary storage for Palimpsest, child rows, annotation results, or registry
  identity.
- Silent write path that can diverge from Postgres.
- Required dependency for normal local Suite boot unless explicitly accepted.

Redis cache entries must be rebuildable from Postgres, files, logs, or another
approved source of truth. Cache misses must degrade to the canonical read path.

### ClickHouse

Use ClickHouse only after a narrow analytical mirror design is approved.

Good fits:

- AI request cost/latency history across model, feature, workflow, actor, and
  page.
- API route latency percentiles and error rates over time.
- UI interaction events and session/page/action analytics.
- Annotation run telemetry and row quality flags.
- Newspaper/source rollups across many Palimpsest father rows.
- Agent behavior and tool-call event history.

Bad fits:

- Primary source for Palimpsest father rows, child rows, or registry identity.
- Current annotation value or current finance transaction value.
- Write path for source ingestion.
- Required dependency for normal Suite boot before fallback reads are proven.

ClickHouse mirror rows must be replayable or rebuildable from Postgres,
Palimpsest events, read API logs, action ledgers, and approved source files.
Every API surface using ClickHouse must expose freshness/high-water metadata and
must fall back to SQL when the mirror is stale or unavailable.

### Kafka-Compatible Broker

Use a Kafka-compatible broker only after sequencing needs exceed the current
direct-write model. Local Redpanda is the candidate for local development if
installation is later approved; do not install it as part of documentation work.

Good fits:

- Event orchestration where multiple workers need ordered, replayable events.
- Safe multi-process sequencing for ingest, annotation, derived projections, and
  observability snapshots.
- Explicit event logs that can be replayed into Postgres-backed truth.

Bad fits:

- Replacing direct writes blindly.
- Adding a broker before event names, idempotency keys, retry rules, and
  dead-letter handling are documented.
- Making UI reads depend on a live broker.
- Treating the broker as a UI rendering speed fix by itself.

Kafka topics to reserve:

| Topic | Event role |
|---|---|
| `suite.actions.requested` | accepted operator/API action requests with actor, feature, scope, and idempotency key |
| `suite.actions.started` | worker-start acknowledgement with process/worker and input packet id |
| `suite.actions.progress` | bounded progress updates for UI/status and recent activity |
| `suite.actions.completed` | successful completion with output packet id, affected row ids, counts, and duration |
| `suite.actions.failed` | failed/cancelled/dead-letter result with failure reason and retry state |
| `suite.metrics.events` | cost, latency, token, route, tool, memory, and storage measurements |
| `suite.ui.events` | UI navigation/click/activity telemetry needed for recent ordering and misrouting diagnosis |

Events must carry stable IDs: source lane, source record/event ID,
registry/mother/type IDs, father `palimpsest_id` when known, child ID when
known, idempotency key, event version, run/action id, packet id, actor metadata,
and timestamp.

### Source-Of-Truth Rule

| Component | Source-of-truth status |
|---|---|
| Postgres/Palimpsest | Source of truth |
| Typed child tables | Source/detail truth under registry contract |
| Files/logs/proof artifacts | Evidence inputs where explicitly referenced |
| Redis | Rebuildable cache/acceleration only |
| Kafka-compatible broker / local Redpanda candidate | Rebuildable/replayable event orchestration only |

## Suite Data Contract

| Layer | Role | Required IDs / fields |
|---|---|---|
| Mother/control registry | `suite_data_registry` defines table, row type, source lane, consumption lane, privacy, ID rules, cardinality, and product/admin classification. | `mother_registry_id`, `row_type_registry_id` or equivalent type id, `source_lane_id`, table/lane/consumption contracts |
| Father/Palimpsest canonical product row | One canonical product/search/timeline/annotation row per logical item. Normal product UI reads this by default. | `suite_data_id` or equivalent canonical id, `palimpsest_id` / `father_id`, `mother_registry_id`, `row_type`, `source_lane_id`, `source_record_id`, `source_uri`, `metadata_json`, `annotation_json`, event/telemetry refs |
| Child typed/detail/provenance row | Typed source detail, bounded child evidence, assets, or provenance under a father row. Child reads are exceptions, not the default product surface. | child primary `data_id`, `palimpsest_id` / `father_id`, `mother_registry_id`, `row_type_registry_id`, `source_lane_id`, `source_record_id`, `source_uri`, `parent_id` and `sequence` for bounded nested children |

Hard rules:

- No father row without registry-derived IDs.
- No child row without registry-derived IDs.
- No child row without a father `palimpsest_id` unless an explicit pre-father
  staging contract says so.
- Normal product UI reads Palimpsest father projections only.
- Child-table reads must be labeled `source: child table/internal` and the
  reason must be one of `admin`, `debug`, `ingest`, `source-detail`, or
  `operator drilldown`.
- Expensive child/admin reads must not block father product views; load them as
  explicit detail panes, admin pages, or drilldowns with timing/row-count
  metadata.

## Adding Or Extending Data

### New Source Lane

1. Prove the source exists and name its owner: file, DB, API, export, ledger,
   media store, or manual action.
2. Add/confirm a mother registry contract for `source_lane_id`, privacy,
   source URI shape, allowed row types, and consumption lanes.
3. Define stable `source_record_id` and, when needed, `source_event_id`.
4. Define the father mapping: `suite_data_id` or equivalent,
   `palimpsest_id`/`father_id`, `mother_registry_id`, `row_type_registry_id`,
   `source_lane_id`, `source_record_id`, and `source_uri`.
5. Define the child/detail mapping only if bounded evidence or typed detail is
   needed: child `data_id`, father id, row type id, `parent_id`/`sequence` for
   bounded children.
6. Add read-only preflight, duplicate/orphan checks, and expected endpoint
   timing/row-count metadata before any write task.

### New Child Table / Data Type

1. Write the product story: one logical item, default product view, and
   admin/source-detail exceptions.
2. Register table, row types, source lanes, consumption lanes, privacy, ID
   rules, and cardinality in the mother/control registry.
3. Mint deterministic IDs: `suite_data_id` or equivalent,
   `palimpsest_id`/`father_id`, child `data_id`, `mother_registry_id`,
   `row_type_registry_id`, `source_lane_id`, `source_record_id`, `source_uri`.
4. Upsert the father Palimpsest projection first, then child detail rows linked
   to the father.
5. Keep children bounded. If many raw source rows exist, store them as
   provenance refs or raw staging, not product rows.
6. Add proof checks: duplicate father IDs, duplicate child IDs, missing required
   IDs, child orphans, row counts, source rows seen, and slow-surface metadata.

### New `row_type` Inside Existing Table

1. Confirm the row type is bounded support/provenance, not a new primary
   product item disguised as detail.
2. Add/confirm `row_type_registry_id` or equivalent type id in the registry.
3. Require `mother_registry_id`, `palimpsest_id`/`father_id`,
   `source_lane_id`, `source_record_id`, `data_id`, and `source_uri`.
4. Use `parent_id` and `sequence` for bounded nested children such as comments,
   screenshots, steps, table rows, or transcript segments.
5. Update packet/read construction only if the product or model needs the new
   evidence.
6. Add diagnostics for child rows per father and excessive child counts.

### New Annotation Profile / Version

1. Name the profile/version, lane, model/provider route, packet builder, output
   schema, quality gates, retry policy, and spend cap.
2. Run packet preview against exact row IDs before any paid run.
3. Do not overwrite old annotations blindly.
4. Write versioned rows/results: current `annotation_json` plus preserved prior
   versions in `annotation_json.versions[]` or an equivalent version table.
5. Review UI/API must show version, cost, latency, tokens/model, failure reason,
   packet id, run id, row id, and retry/version lineage.
6. Bulk drag/drop annotates pending unannotated rows. Retrying v0 to v1 must use
   exact row IDs and explicit version preservation.

### New Media / Screenshot Subtype

1. Default manual desktop/browser/app screenshots to `lane=screenshots`,
   `type=desktop_screenshot`.
2. Create a new subtype only when the media has distinct product behavior,
   identity rules, or annotation expectations.
3. Link media to a father row with `palimpsest_id`/`father_id`,
   `mother_registry_id`, `source_lane_id`, `source_record_id`, `source_uri`,
   media `data_id`, and, when ordered, `parent_id`/`sequence`.
4. Store dimensions, hash, file path/URI, OCR/layout refs, and capture context
   in structured metadata.
5. Product pages consume the father projection; media/source browsers may read
   child details if labeled as source-detail/admin.

## Annotation Versioning Contract

- Never overwrite an old annotation blindly.
- Every annotation result must carry `annotation_version`, profile id,
  model/provider/route, packet id, run id, row id, status, and timestamps.
- Review surfaces must show version, cost, latency, input/output/cached/
  reasoning/tool tokens, model, provider, failure reason, packet id, and run id.
- Failed rows are first-class review rows with reason, raw model status when
  safe, retry eligibility, and packet reference.
- Version comparisons must be possible without reading private raw payloads into
  Git-facing docs.

## Structured Content Storage Plan

Store rich content as native structured blocks in `metadata_json` or dedicated
structured-block fields. Do not collapse documents into one giant plain-text
blob except as a derived search preview.

| Block type | Required structure |
|---|---|
| document | document id, source URI, title, language, source timestamps, block order |
| heading | level, text, anchor/id, parent section |
| paragraph | text, inline marks/entities, source offsets when available |
| list | ordered/unordered, item blocks, nesting level |
| quote | text/blocks, attribution/source ref when known |
| code block | language, code text, file/path ref, fenced/raw form |
| table | schema/columns, rows/cells, caption, units, source range |
| chart | chart type, series, axes, units, data table ref, image/media ref |
| image | media id, alt/OCR/layout text, dimensions, source ref |
| diagram | diagram type, nodes/edges or native representation, image/media ref |

Existing library candidates to research later: ProseMirror/Tiptap document JSON,
Portable Text, Pandoc AST, Unstructured/LlamaParse/Docling-style extraction,
Apache Arrow/DuckDB for tabular blocks, and OCR/layout blocks. Selection is a
future research task; this contract only says Suite should preserve structured
blocks and derived plain text separately.

## Cost And Performance Tracking Contract

Every AI request, API route, tool call, memory operation, generated asset, and
workflow action must emit a Palimpsest event-ledger-compatible event using the
same event schema and actor metadata.

Required dimensions:

- actor: `human`, `agent`, service/worker id, user/session/workspace when safe.
- feature/page/workflow/conversation/document/generated asset/API endpoint.
- model/provider/route and tool calls.
- total cost plus currency and estimate/provider-billing classification.
- input, output, cached, reasoning, tool, and total tokens. Provider
  `total_tokens` remains the reported total; token details are components and
  are not added on top.
- latency breakdown: queue, prompt/build, provider, tool, DB, render, total.
- retries, failures, success status, failure reason, and retry/dead-letter id.
- memory reads/writes with source refs/counts, not raw private payload dumps.
- packet id, run id, action id, idempotency key, parent workflow id, and
  Palimpsest father id when applicable.

Events flow into the Palimpsest event ledger first. Redis may cache derived
recent/status/time-series views from those events. A Kafka-compatible broker may
sequence or replay those events later, but Postgres/Palimpsest remains durable
truth.

## Implementation Checklist

Use this as a future-agent checklist before code work starts.

| Step | Task | Required proof |
|---:|---|---|
| 1 | Re-read current docs and local code paths for the target feature | File paths and exact read surfaces identified |
| 2 | Confirm write scope and whether UI/backend/schema/service changes are approved | Explicit approval or stop |
| 3 | Preserve product read rule | Father reads labeled; child exceptions labeled |
| 4 | Preserve identity | Registry/mother/type/source/father/child IDs verified |
| 5 | Fix annotation movement and review visibility | Running state, partial completion, scrollable completed viewer |
| 6 | Update newspaper from Palimpsest counts | No hardcoded item count masquerading as truth |
| 7 | Keep Bots placeholder-only | Placeholder language only |
| 8 | Add meeting screenshot browser | 26 screenshots browseable with video/transcript context |
| 9 | Move recency into Tools | Stable IDs prevent click misrouting |
| 10 | Restore observability | CPU/memory/ports/code lines/repo sizes/API latency/row counts/guarded features |
| 11 | Preserve Snappy UI / Slow Surface contract | selected state first, loading state second, data fill third; timing and shown-of-total metadata present |
| 12 | Treat screenshots consistently | `lane=screenshots`, `type=desktop_screenshot` unless schema says otherwise |
| 13 | Keep Redis/Kafka as optional plan | No install, restart, broker dependency, or source-of-truth change without approval |
| 14 | Verify with live read surfaces where allowed | Screenshots, endpoint responses, row counts, or generated report |
| 15 | Document risks and follow-ups | Concise report with exact next tasks |

## Dos And Don'ts

### Do

- Read the local code and current docs before changing any implementation.
- Keep product surfaces father-first.
- Label child/admin/source-detail exceptions.
- Keep completed annotation rows visible and scrollable.
- Reuse the same robust table/card viewer across lanes.
- Treat observability as a narrow local status/read problem first.
- Keep Redis/Kafka behind approved architecture and rebuildable data rules.
- Use explicit source labels for every count and status metric.

### Don't

- Do not run paid annotation without explicit approval.
- Do not restart services as part of documentation/planning work.
- Do not install Redis, Kafka, Metabase, Docker images, or other new runtime
  infrastructure for this plan.
- Do not edit frontend/backend code unless a future task explicitly approves it.
- Do not write durable rows from read routes.
- Do not expose raw private chats in GitHub-facing docs.
- Do not hardcode newspaper counts or pretend placeholder Bots features exist.
- Do not add a new lane/type for ordinary screenshots without schema need.

## Future-Agent Guide

When picking up this work:

1. Start from `documentation/2026-06-21-suite-current-data-system.md`,
   `documentation/2026-06-28-data-lane-stories-and-agent-guide.md`, and this
   file.
2. Inspect the target local code/read surfaces before proposing changes.
3. State whether the task is documentation-only, backend-only, UI-approved, or
   infrastructure-approved.
4. If working on observability, extend existing small Suite read/log/catalog
   surfaces first. Do not begin with a broker, dashboard stack, or database
   migration.
5. If working on Annotation UI, prove that a started run visibly changes state
   and completed rows are reviewable in a bounded scrollable viewer.
6. If working on media ingestion, use the existing registry and media/screenshot
   naming contract before inventing categories.
7. If working on Redis/Kafka, produce an architecture note with source-of-truth,
   failure mode, replay/rebuild, idempotency, and rollback rules before any
   install or service dependency.
8. Report exact files changed, exact risks, and exact follow-up tasks. Do not
   commit or push unless explicitly requested.

## 2026-06-29 Implementation Closeout

| Item | Status | Evidence |
|---|---|---|
| Compact default AI usage route | done | `/api/palimpsest/ai-usage` about `72 ms` after live reload |
| Compact default token stats route | done | `/api/palimpsest/token-stats` about `41 ms` after live reload |
| Compact default activity index route | done | `/api/palimpsest/activity-index` about `330 ms` after live reload |
| Compact status data model | done | `/api/status` avoids full detail scans by default; about `953 ms` after live reload |
| Annotation review bounded first load | done | `/api/annotation/rows?type=x&limit=2000` capped to 200 rows with `has_more=true` |
| Annotation review QoL | done | Cards/table modes, snippets, read-more, column picker, paging, media, cost/latency/token fields |
| Running annotation card movement | done | Active run buckets into Annotated lane immediately while progress is live |
| Media tool row preview | done | Tool renders live media table rows and ingest form |
| Meeting screenshot browser | done | Meeting detail has Screenshots tab using screenshot index rows |
| Bots placeholder | done | Bots page exists with no execution wired |
| Newspaper fixed sections | done | Daily Prophet fixed sections rotate cards and disclose shown-of-total counts |
| Proof screenshots | done | `agent-ops/proof/2026-06-29-before-snappy-ui/` and `agent-ops/proof/2026-06-29-after-snappy-ui/` |
| Proof screenshots in media | done | 13 screenshots submitted to media ingest; 12 new media index rows, 1 duplicate reused |
| Redis runtime dependency | not done | Intentionally not installed; remains design/approval item |
| Kafka/Redpanda runtime dependency | not done | Intentionally not installed; remains design/approval item |

### Remaining High-Priority Follow-Ups

| Priority | Task | Reason |
|---:|---|---|
| 1 | Real action orchestrator design | Parallel heavy writers still need durable queue/locking; Kafka-compatible/Redpanda is a candidate, not installed yet |
| 2 | `/api/status` under 500 ms | Compact route is usable but still spends time in health/lane/data model probes |
| 3 | Media repair audit | Some old media rows still point at missing files; UI now hides broken images but data should be repaired/marked |
| 4 | Child-read linter | Palimpsest father-first product rule should be enforced automatically, not only documented |
| 5 | Redis derived cache design | Only for rebuildable status/read/time-series acceleration; not durable truth |
| 6 | Full detail endpoint strategy | Heavy `?detail=1` routes should remain explicit and never block first paint |

## Open Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| Child table reads leak into product UI | Users see source-detail row spam instead of canonical logical items | Enforce visible source labels and father-first API reads |
| Annotation looks idle while running | Operators may rerun or misjudge progress/spend | Show running state and partial completed review cards |
| Dynamic Tools ordering misroutes clicks | A user may open the wrong tool after ordering changes | Route by stable tool IDs and test reorder/click behavior |
| Observability becomes too large | A heavy stack can distract from local Suite truth | Start with existing read API, logs, DB catalog, and process snapshots |
| Redis/Kafka become accidental truth | Caches/brokers can drift from Palimpsest/Postgres | Make them rebuildable and optional, with explicit source-of-truth docs |
| Screenshot taxonomy fragments | Media becomes hard to search and annotate | Default manual desktop screenshots to `screenshots/desktop_screenshot` |

## 2026-06-29 Dynamic Data UI Proof Closeout

| Item | Status | Evidence |
|---|---|---|
| Newspaper false low count | fixed | `/api/search/newspaper?limit=200` reports `181 shown of 2540`, compact section cap `50` |
| Media 36-row cap | fixed | `/api/data/table?table=media&limit=120` reports `113` rows and shows all `113` |
| AI-chat breakdown unavailable | fixed | `/api/palimpsest/tool/aichat` reports `6484` conversations, `178302` responses, `4` sources, `14` model rows |
| OpenRouter balance | verified dynamic | `/api/openrouter/wallet` returns provider balance `17.804575`; not a hardcoded UI value |
| `.47` local LLM fallback readiness | added status-only probe | `/api/local-llm/status` reaches Ollama on `.47`, lists `7` installed models, and runs no generation |
| Proof screenshots | captured | `agent-ops/proof/2026-06-29-dynamic-ui-pass-before/` and `agent-ops/proof/2026-06-29-dynamic-ui-pass-after/` |
| Proof screenshots in Media | done | `11` before/after screenshots submitted through `/api/palimpsest/actions/media/ingest` |

### Current Guardrail

Redis, Kafka/Redpanda, and ClickHouse are still design items only. This pass proved the immediate failures were mostly API/UI discipline problems: bounded dynamic reads, truthful shown-of-total counts, explicit child-table exception labels, and Postgres-safe aggregation. Do not install a broker/cache/analytical mirror until the source-of-truth, rebuild, fallback, and failure-mode plan is approved.

## 2026-06-29 Annotation Wallet Spend Controls

| Item | Status | Evidence |
|---|---|---|
| OpenRouter wallet balance | live provider data | `/api/openrouter/wallet` returned balance `17.804575`, usage `2.195425039`, total credits `20.0` |
| Hardcoded wallet balance | no | UI label now says provider-live response from OpenRouter and does not store the balance |
| Local annotation cap | configurable | `/api/annotation/spend-config` and `/api/annotation/cap` write `runtime/annotation/config.json` |
| Spend history | visible inside wallet dropdown | `/api/annotation/spend?limit=3` returned total `0.998571`, cap `1.0`, remaining `0.001429`, `721` ledger rows |
| UI placement | corrected | OpenRouter wallet dropdown contains provider balance plus local cap/history; no separate spend-history block is rendered in the Annotation header |
| Proof screenshot | captured and ingested | `agent-ops/proof/2026-06-29-annotation-wallet-spend/annotation-wallet-dropdown-final.png`, media id `b22f9de4c2751af1` |
| Paid annotation during fix | no | only read endpoints and same-cap config save were tested |

### Operating Rule

The OpenRouter wallet is provider truth. The local annotation cap is Suite run protection. Do not raise it automatically from code or chat text; the operator must type the desired cap inside the OpenRouter wallet dropdown and save it before paid annotation can continue past the current guard.

## 2026-06-29 Infra Runtime, UI QoL, Cleanup, And Failure Closeout

This section supersedes earlier same-day notes that said Redis, Kafka/Redpanda,
and ClickHouse were design-only. The runtimes now exist locally. Cache jobs,
brokered action queues, and ClickHouse mirror jobs are still future work.

| Area | Status | Evidence |
|---|---|---|
| Redis runtime | done | `./start.sh infra-status` shows `redis` alive/listening on `127.0.0.1:6379`; `redis-cli ping` returned `PONG` |
| Kafka-compatible broker | done | Redpanda runs locally and exposes Kafka API on `127.0.0.1:9092`; `rpk cluster info` resolved broker `127.0.0.1:9092` |
| ClickHouse runtime | done | `curl http://127.0.0.1:8123/ping` returned `Ok.` |
| Suite launcher | done | `./start.sh infra-start`, `infra-stop`, `infra-reload`, `infra-status`, and `infra-logs` are wired |
| Suite API infra truth | done | `/api/infra/status` reports all three reachable and states Postgres/Palimpsest remains durable truth |
| Suite overview infra strip | done | `agent-ops/proof/2026-06-29-suite-infra-ui-qol/01-suite-overview-infra.png` |
| Annotation review QoL | done | Review surface shows `120 shown of 526`, page size, next/prev, card/table toggle, column picker, snippets, and read-more |
| Tools routing/card clamp | done | Media/AI chat/Bots routes are guarded against stale async renders; cards clamp long text |
| Newspaper dynamic truth | done | Newspaper shows Palimpsest-backed sections, shown-of-total counts, and API section cap metadata instead of a fake static count |
| Bots page | done | Placeholder page exists and labels itself as no backend/bot execution wired |
| Proof screenshots in media | done | 8 proof screenshots compressed into `data/children/media/runtime/*.webp`; media sync proof has duplicate/missing/orphan counts `0` |
| Safe cleanup archive | done | `/Users/p/Desktop/suite-backups/suite-local-clutter-20260629T165223Z.tar.zst` archives 665 MiB of untracked/cache/log clutter into 235 MiB |
| Metabase reload blocker | mitigated | Missing `runtime/metabase/metabase/metabase.jar` no longer blocks Suite reload; status truthfully shows Metabase down |
| Redis read-model integration | not done | Runtime exists; API/UI cache read-through jobs are not built yet |
| Redpanda action queue integration | not done | Broker exists; action writers do not yet produce/consume topics |
| ClickHouse analytical mirror jobs | not done | Runtime exists; no Palimpsest/cost/telemetry mirror tables or sync jobs are built yet |

Runtime contract:

```text
Postgres + Palimpsest = durable truth
Redis = optional derived read-through cache
Redpanda = optional Kafka-compatible event orchestration layer
ClickHouse = optional analytical/time-series mirror
UI = projections from API, with source labels and fallback metadata
```

Parallel-action failure diagnosis:

| Failure | Cause | Current status |
|---|---|---|
| AI chat local pull failed at 35% on 2026-06-29 08:19/08:37 IST | Postgres deadlock while routine AI pull attempted schema DDL (`ALTER TABLE media DROP CONSTRAINT`) while another writer touched `suite_data_registry` | `07cd9b6` added lock-timeout mitigation; this pass changed routine `run_sync()` to `ensure_aichat_schema(repair=False)` so normal pulls validate schema instead of running DDL |
| Meeting scan/extractor failed around 08:19 IST | Wrong process path/root: tried `backend/children/scripts/process_meeting.py`; real path is `backend/children/meetings/process_meeting.py` | Later state shows correct path and successful run; keep meeting doctor before bulk meeting runs |
| X scraper worked while others failed | X collector completed with saved posts/replies and sync rows | No X-specific repair needed in this closeout |

Remaining hardening:

| Priority | Task | Reason |
|---:|---|---|
| P0 | Remove all remaining schema DDL from normal writer/pull paths | Prevent deadlocks during parallel action runs |
| P0 | Add a single-writer/advisory-lock or Redpanda-backed DB-write queue for heavy action finalization | Parallel collection is fine; DB writes touching registry/father/children should be serialized |
| P0 | Fix action result correctness so subprocess stderr/return-code failures cannot display as `ok` | Meeting scan status can mislead when no eligible files exist |
| P1 | Build Redis read-through cache only after measuring slow endpoints | Cache must be rebuildable and never source of truth |
| P1 | Build ClickHouse mirror tables/jobs for cost, latency, API calls, UI events, and annotation telemetry | Runtime is up, but no analytical mirror exists yet |

Footprint audit after safe cleanup:

| Path / area | Size / result |
|---|---:|
| Suite total before cleanup | about `10G` |
| Suite total after cleanup | about `9.7G` |
| Agent Ops before cleanup | `774M` |
| Agent Ops after cleanup | `159M` |
| Cleanup archive | `235M` `.tar.zst` |
| Archived source size | `665M` |
| Largest product data area | `data/children/meetings` at `2.4G` |
| X child data | `790M` |
| Runtime venv | `467M` |
| Git objects | about `4.8G` total, `4.4G` packed |

Proof paths:

| Proof | Path |
|---|---|
| Suite overview infra | `agent-ops/proof/2026-06-29-suite-infra-ui-qol/01-suite-overview-infra.png` |
| Annotation board QoL | `agent-ops/proof/2026-06-29-suite-infra-ui-qol/02-annotation-board-qol.png` |
| Annotation review container | `agent-ops/proof/2026-06-29-suite-infra-ui-qol/03b-annotation-review-container.png` |
| Bots placeholder | `agent-ops/proof/2026-06-29-suite-infra-ui-qol/04-tools-bots-placeholder.png` |
| AI chat card clamp | `agent-ops/proof/2026-06-29-suite-infra-ui-qol/05-tools-aichat-card-clamp.png` |
| Newspaper dynamic sections | `agent-ops/proof/2026-06-29-suite-infra-ui-qol/06-newspaper-dynamic-sections.png` |
| Browser console proof | `agent-ops/proof/2026-06-29-suite-infra-ui-qol/console.json` |
| Media ingest result | `agent-ops/proof/2026-06-29-suite-infra-ui-qol/media-ingest-results.json` |

## 2026-06-29 Final Runtime Integration Closeout

This section supersedes the earlier same-day follow-up rows for Redis read-through,
Redpanda event production, ClickHouse API telemetry, meeting false-success status,
and heavy DB finalization serialization.

| Area | Status | Evidence |
|---|---|---|
| Redis read-through cache | done for Newspaper | `/api/search/newspaper?limit=1&proof=runtime-cache-final` returned `miss` then `hit`; live log showed about `1089ms` miss then `1ms` hit. Redis remains a rebuildable cache only. |
| Redpanda/Kafka sync events | done for sync/action progress events | `backend/sync/manager.py smoke-serialization --json` produced to topic `suite.sync.events` with `producer=docker-compose-rpk` and `status=producer_acknowledged`; JSONL fallback still writes every event. |
| Kafka topic bootstrap | done | Manager creates `suite.sync.events` through Docker `rpk` when no host producer is installed; `TOPIC_ALREADY_EXISTS` is treated as healthy. |
| Heavy DB finalization serialization | done for sync manager writes | `sync_table`, `backfill_mother_metadata`, and `refresh_aichat_costs` run under Postgres advisory lock `suite.sync.heavy_db_finalization.v1`; SQLite fallback uses `runtime/locks/sync-finalization.lock`. |
| ClickHouse API telemetry | done for read API requests | `runtime_optional.record_api_request` creates/inserts into `suite.suite_api_request_events`; live count reached `10` rows after reload/proof traffic. |
| ClickHouse local HTTP user | done | `infra/clickhouse/initdb.d/01-suite-http-user.sql` defines local `suite` database/user for fresh infra starts; current running container was repaired with the same user. |
| Meeting false-success status | fixed | `_action_status()` reads terminal stdout/stderr tails even in list mode; `meeting-scan-desktop-f5948f235b` now reports `failed` with `no Desktop video files found under /Users/p/Desktop`. |
| Proof screenshots in Media | done | Three final screenshots were indexed as `desktop_screenshot` rows under source lane `desktop_screenshots`; `adapter_media` now preserves source lane/type from `media-index.jsonl`. |

Final proof paths:

| Proof | Path |
|---|---|
| Suite after reload | `agent-ops/proof/2026-06-29-runtime-cache-telemetry-final/suite-after-runtime-reload.png` |
| Infra status | `agent-ops/proof/2026-06-29-runtime-cache-telemetry-final/infra-status-redis-redpanda-clickhouse.png` |
| Newspaper Redis cache hit | `agent-ops/proof/2026-06-29-runtime-cache-telemetry-final/newspaper-redis-cache-hit.png` |

Remaining boundaries:

| Boundary | Status |
|---|---|
| Full Redpanda consumer queue for actions | still future work; events are produced, but action execution is not yet consumed from Kafka. |
| Full ClickHouse mirror for Palimpsest/cost/UI/annotation history | still future work; API request telemetry table exists now, broader mirror tables/jobs do not. |
| Redis caches for every slow endpoint | not blanket-enabled; Newspaper is the first proven cache. Add more only after measuring slow endpoints. |
| Metabase | still down because the local jar is missing; not part of this runtime integration. |
