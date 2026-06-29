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
| Redis | Optional derived cache or time-series acceleration only |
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

## Redis/Kafka Safe Architecture

Redis and Kafka are optional accelerators. They do not replace Postgres or the
Palimpsest father spine as the source of truth.

## 2026-06-29 Parallel Action Incident

| Action | Result | Root cause | Immediate fix |
|---|---|---|---|
| AI chat local pull | Failed before fix, passed after fix | Runtime child sync ran `ALTER TABLE ... DROP CONSTRAINT IF EXISTS` in the normal pull path, taking a Postgres `AccessExclusiveLock` and deadlocking with another writer | `backend/children/aichats/sync.py` now checks `pg_constraint` first and returns without DDL when the legacy constraint is absent |
| Meeting Scan Desktop | Failed before fix | Meeting bric resolved the processor to missing `backend/children/scripts/process_meeting.py` while the real processor is `backend/children/meetings/process_meeting.py` | `backend/children/meetings/meeting_bric.py` now separates code root from data root and points at the real processor |
| X collect fresh | Completed | Did not hit the AI-chat schema guard or meeting processor path | No incident fix needed |

This incident is the clearest current example of why Suite needs explicit
action orchestration before encouraging multiple heavy writers in parallel.
Postgres remains the durable Palimpsest ledger. Kafka-style orchestration should
sequence or coordinate write jobs. Redis can accelerate read/status projections,
recent-activity ordering, and time-series-style dashboards, but it is not the
source of truth and would not by itself fix a Postgres DDL lock.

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
- Lightweight counters or time-series-style recent activity snapshots.
- Last-used/recent-activity ordering for Tools if local storage is not enough.

Bad fits:

- Primary storage for Palimpsest, child rows, annotation results, or registry
  identity.
- Silent write path that can diverge from Postgres.
- Required dependency for normal local Suite boot unless explicitly accepted.

Redis cache entries must be rebuildable from Postgres, files, logs, or another
approved source of truth. Cache misses must degrade to the canonical read path.

### Kafka

Use Kafka only after sequencing needs exceed the current direct-write model.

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

Kafka events must carry stable IDs: source lane, source record/event ID,
registry/mother/type IDs, father `palimpsest_id` when known, child ID when
known, idempotency key, event version, and timestamp.

### Source-Of-Truth Rule

| Component | Source-of-truth status |
|---|---|
| Postgres/Palimpsest | Source of truth |
| Typed child tables | Source/detail truth under registry contract |
| Files/logs/proof artifacts | Evidence inputs where explicitly referenced |
| Redis | Rebuildable cache/acceleration only |
| Kafka | Rebuildable/replayable event orchestration only |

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
| 11 | Treat screenshots consistently | `lane=screenshots`, `type=desktop_screenshot` unless schema says otherwise |
| 12 | Keep Redis/Kafka as optional plan | No install, restart, broker dependency, or source-of-truth change without approval |
| 13 | Verify with live read surfaces where allowed | Screenshots, endpoint responses, row counts, or generated report |
| 14 | Document risks and follow-ups | Concise report with exact next tasks |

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

## Open Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| Child table reads leak into product UI | Users see source-detail row spam instead of canonical logical items | Enforce visible source labels and father-first API reads |
| Annotation looks idle while running | Operators may rerun or misjudge progress/spend | Show running state and partial completed review cards |
| Dynamic Tools ordering misroutes clicks | A user may open the wrong tool after ordering changes | Route by stable tool IDs and test reorder/click behavior |
| Observability becomes too large | A heavy stack can distract from local Suite truth | Start with existing read API, logs, DB catalog, and process snapshots |
| Redis/Kafka become accidental truth | Caches/brokers can drift from Palimpsest/Postgres | Make them rebuildable and optional, with explicit source-of-truth docs |
| Screenshot taxonomy fragments | Media becomes hard to search and annotate | Default manual desktop screenshots to `screenshots/desktop_screenshot` |
