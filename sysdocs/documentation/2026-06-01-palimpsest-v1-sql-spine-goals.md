# Palimpsest v1 SQL Spine Goals

Date: 2026-06-01
Status: BACKFILL RUNNER BUILT + ALL FIVE CURRENT LOCAL DATA GATES GO

## Non-Negotiables

- [ ] Do not claim implementation is complete from this document.
- [ ] Do not commit raw chats, notes, tweets, transcripts, media, envs, keys, or `.47` material.
- [ ] Store source refs, hashes, counts, statuses, timestamps, IDs, and safe metadata in Git.
- [ ] Keep raw/private payloads local or private-only until an explicit reviewed export path exists.
- [ ] Every row must carry Lineage / Privacy / Data Health fields.
- [ ] Shared brics must be suite-grade: deterministic, typed, reusable by Palimpsest, Switchboard, and Agent Ops later.
- [ ] Agents do not create factual IDs, timestamps, lineage, privacy, data-health, LOC, or bric counts; software does.
- [ ] Build order is Palimpsest first, then Switchboard, then Agent Ops, then UI.

## Product Goal

Palimpsest v1 is the SQL spine for the suite.

- [ ] Timeline main backbone: one chronological spine for events, records, imports, brics, Git activity, meetings, X/Twitter rows, AI Chat rows, Project Tree rows, and system sync rows.
- [ ] Git backbone: commit/branch/repo/package events become timeline rows with common IDs, source refs, LOC counters, and bric counters.
- [ ] SQL rows: each source emits normalized rows before UI work.
- [ ] Subsubs: preserve project -> feature -> subfeature -> subsub hierarchy as queryable fields, not loose markdown.
- [ ] LOC counters: track code LOC by project, package, bric, file, and import run.
- [ ] Bric counters: track bric count, bric status, bric version, bric source, and bric lineage by project.
- [ ] Meetings: one row per meeting plus rows for recording time, extraction time, compression, transcript, frames, screenshots, summary, and archive state.
- [ ] Twitter/X: one row per tweet, comment, thread, scrape run, scrape time, source export, and freshness state.
- [ ] AI Chat: searchable common IDs across GPT/OpenAI, Claude web, Claude local, Codex/local sessions, and future app exports.
- [ ] `.47` CLI export later: hold now; accept only Pratik-run/manual export files copied back through a safe reviewed path.
- [ ] Project Tree sync from Switchboard and Agent Ops: ingest project roots, service trees, manager records, task rows, and source refs as safe metadata rows.
- [ ] RAG around timeline spine: retrieval starts from timeline rows, then expands to scoped source refs.
- [ ] Project-scoped retrieval: queries can be limited to one project, repo, bric, source type, provider, date range, privacy class, or data health state.

## First Backend Layer Implemented In This Pass

- [x] `timeline_spine.py`: deterministic SQL row contract, SQLite DDL strings, stable `timeline_id`, timezone-aware `event_at`, `captured_at`, `ingested_at`, required Lineage / Privacy / Data Health, raw payload rejection.
- [x] `timeline_records.py`: metadata-only row builders for Meetings, X tweets, X comments, AI Chat, and Project Tree sync.
- [x] `timeline_query.py`: project-scoped retrieval filter and deterministic LOC/bric counters shaped as suite item -> sub -> subsub -> bric.
- [x] Tests prove IDs/timestamps are software-generated, raw payload fields are rejected, and project-scoped retrieval does not search the whole corpus by default.
- [x] `timeline_sqlite.py`: explicit SQLite migration/load runner. Tests use memory DB only; no `.db` file is committed.

## 2026-06-01 Local Backfill Gate Results

These are local metadata rows only. Raw chats, raw tweets/comments, handles, URLs, meeting media, transcripts, frames, screenshots, `.47`, envs, keys, and credentials remain excluded from Git.

| Gate | Status | Source truth | Rows loaded into SQLite smoke | Notes |
| --- | --- | --- | ---: | --- |
| Existing meeting manifests converted into timeline rows | GO | `sysdocs/documentation/2026-06-01-suite-v1-meeting-library-full-sweep.json` | 8 | 8 source records, 0 rejects, safe manifest/source/artifact metadata retained. |
| Existing X corpus converted into per-tweet/comment timeline rows | GO | `/Users/p/Desktop/main/twit/runtime/db/twit.db` plus current export manifest | 7,271 | 1,258 tweet rows and 6,013 comment rows. 99 comment rows are `partial` because direct comment time is missing and safe fallback timing is used. |
| Existing AI chat metadata converted into timeline rows | GO | private provider manifests under `/Users/p/.agent-ops/private/palimpsest-rag/manifests/assistant-brics/` | 22,688 | GPT/OpenAI 17,739; Claude 4,949; private paths hashed; no messages/content/titles stored. |
| Switchboard/Agent Ops project trees synced into timeline rows | GO | detailed Switchboard manifests plus Agent Ops canonical edit JSONL | 226 | 3 summary rows, 223 item rows. Switchboard item rows cover 199 local tree items; Agent Ops canonical edit rows cover 24 safe structured rows. |
| Actual SQLite DB/migration runner | GO | `timeline_spine_ddl_statements()` and normalized row insert path | 30,193 | Full in-memory load smoke inserted all current rows with JSON columns and uniqueness enforced. |

Verification:

- `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=archive/2026-06-04-root-cleanup/agent-ops:switchboard:palimpsest pytest -q -p no:cacheprovider archive/2026-06-04-root-cleanup/agent-ops/suite/tests palimpsest/suite/tests switchboard/suite/tests` -> `225 passed`.
- Combined SQLite smoke inserted `30,193` rows with counts: `ai_chat=22688`, `meeting=8`, `project_tree_sync=226`, `x_comment=6013`, `x_tweet=1258`.
- Bloat guard: every new module and test is under 250 LOC.
- Fresh X collection sidecar updated the local X export from 1,239 to 1,258 posts and latest post time from `2026-05-29T11:26:20Z` to `2026-05-31T22:42:13Z`; one page timed out in that runtime collection, but the DB/export reconciled to 6,013 comment rows.

## Build Order

### 1. Palimpsest First

- [ ] Define the SQL spine schema.
- [ ] Define common row IDs and source IDs.
- [ ] Define Lineage / Privacy / Data Health columns on every table.
- [ ] Define timeline rows before building feature-specific UI.
- [ ] Define import contracts for Meetings, Twitter/X, AI Chat, Git, Project Tree, Switchboard, and Agent Ops.
- [ ] Write backend tests proving safe metadata import works without raw payloads.

### 2. Switchboard Second

- [ ] Feed Switchboard bric registry, Git backbone, Project Tree, and task ledger state into Palimpsest rows.
- [ ] Keep Switchboard as the canonical bric registry.
- [ ] Do not make Palimpsest the bric registry.
- [ ] Add counters only after Switchboard-generated evidence is read and normalized.

### 3. Agent Ops Third

- [ ] Feed Agent Ops manager records, task records, mistakes, research refs, and source refs into Palimpsest rows.
- [ ] Preserve raw Pratik language outside Git unless explicitly approved.
- [ ] Keep Agent Ops as manager record, not product implementation surface.

### 4. UI Last

- [ ] Build UI only after backend rows and gates pass.
- [ ] UI may show GO rows as real data.
- [ ] UI may show HOLD rows only as held metadata, counts, refs, and blockers.
- [ ] UI must not expose raw/private content by accident.

## Row Contract

- [ ] `row_id`
- [ ] `common_id`
- [ ] `project_id`
- [ ] `feature_id`
- [ ] `subfeature_id`
- [ ] `subsub_id`
- [ ] `source_type`
- [ ] `source_ref`
- [ ] `source_hash`
- [ ] `event_at`
- [ ] `recorded_at`
- [ ] `provider`
- [ ] `lineage_status`
- [ ] `privacy_class`
- [ ] `data_health_status`
- [ ] `go_hold_status`
- [ ] `bric_id`
- [ ] `bric_counter`
- [ ] `loc_counter`
- [ ] `raw_payload_present`
- [ ] `raw_payload_git_safe`

## GO / HOLD

### GO

- [ ] SQL schema for safe metadata rows.
- [ ] Timeline main backbone.
- [ ] Git backbone as metadata rows.
- [ ] LOC counters from repo/file evidence.
- [ ] Bric counters from Switchboard-generated evidence.
- [ ] Meeting metadata rows: recording time, extraction time, manifest refs, counts, hashes, archive state.
- [ ] Twitter/X metadata rows: tweet/comment/thread/scrape counts, scrape time, export refs, hashes.
- [ ] AI Chat provider/source metadata rows with common IDs across GPT/OpenAI/Claude web/local.
- [ ] Project Tree metadata sync from Switchboard and Agent Ops.
- [ ] Lineage / Privacy / Data Health on every row.
- [ ] RAG index metadata around timeline spine and project-scoped retrieval.

### HOLD

- [ ] Raw chats and messages.
- [ ] Raw notes.
- [ ] Raw tweets, comments, handles, URLs, screenshots, and browser captures.
- [ ] Raw meeting transcripts, media, frames, screenshots, and audio.
- [ ] Raw `.47` data or remote pulls.
- [ ] Credentials, envs, cookies, and private credential files.
- [ ] UI claims that rows are live before backend acceptance checks pass.

## Backend Acceptance Checks

- [ ] Migration creates the SQL spine tables with Lineage / Privacy / Data Health columns on every row table.
- [ ] Import dry run reports counts by source type without writing raw payloads.
- [ ] Meeting importer proves recording time and extraction time are represented as queryable rows.
- [ ] Twitter/X importer proves tweet, comment, thread, scrape run, and scrape time rows are queryable.
- [ ] AI Chat importer proves common IDs link GPT/OpenAI, Claude web, Claude local, and local session refs without storing message bodies in Git.
- [ ] Git importer proves repo, branch, commit, package, LOC, and bric-counter rows can join to the Timeline main backbone.
- [ ] Project Tree sync proves Switchboard and Agent Ops refs join to project/sub/subsub rows.
- [ ] RAG query starts from timeline spine rows and filters by project scope.
- [ ] HOLD sources stay blocked and visible as blockers, not silently dropped.
- [ ] Test fixtures contain no raw chats, notes, tweets, transcripts, media, envs, keys, or `.47` payloads.
- [ ] A single backend status command prints GO/HOLD counts by project, source type, privacy class, and data health state.

## Done Means Later

- [ ] Backend rows are implemented and tested.
- [ ] GO/HOLD output is deterministic.
- [ ] Raw/private payload exclusion is proven by tests.
- [ ] UI has not started until Palimpsest, Switchboard, and Agent Ops backend contracts are stable.
