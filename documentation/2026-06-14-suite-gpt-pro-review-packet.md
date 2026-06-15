# Suite GPT Pro Review Packet

Prepared: 2026-06-14 IST

## Purpose

This packet is for a GPT Pro review of the current Suite state without dumping private
payload rows. It gives the reviewer enough structure to reason about the system:
the live surfaces, committed code, local SQLite tables, row counts, data flow, known
limits, and the exact review questions.

The goal is a human-readable private assistant layer first. The system can later
become more complex, but the immediate standard is simple: a person should be able
to open the local Suite, understand what data exists, where it came from, what is
searchable, what is useful, and what still needs annotation.

## Current Git Truth

- Repo: `/Users/p/Desktop/suite`
- Remote: `https://github.com/Pratikreddy/suite.git`
- Remote branch: `origin/suite`
- Review commit on remote: `71a5f646140483d6fe240cd502eeee953a377539`
- Commit title: `Separate local assistant subagents`
- Local branch note: the local worktree is clean, but local `HEAD` may still be a
  different equivalent local commit (`71cb61f...`) because the clean push was made
  from a temporary checkout based on `origin/suite`.

Latest committed code delta:

- `palimpsest/html/palimpsest_fast.html`
- `palimpsest/suite/walls/assistant_usage/adapters.py`
- `palimpsest/suite/walls/assistant_usage/index.py`
- `palimpsest/suite/walls/assistant_usage/records.py`
- `runtime/services/suite_read_api.py`

What the latest commit does:

- Shows local assistant activity as **Agents**, not chats.
- Tags Codex and Claude subagent threads separately from main agent threads.
- Carries `agent_kind`, `agent_nickname`, and `parent_thread_id` into the
  materialized timeline table.
- Removes the detailed Palimpsest AI Chat row viewer that showed token receipt
  rows and private-message metadata under the tool card.
- Keeps the UI change narrow: the main Palimpsest layout is not redesigned.

## Private Runtime Truth

The actual SQLite database files are local runtime state and are intentionally not
committed:

- `runtime/suite-v1.5.sqlite3`
- `runtime/suite-v1-discovery.sqlite3`
- `runtime/twitter/db/twit.db`

They are ignored by `.gitignore` through `runtime/*`. This is correct for safety:
the repo should carry code, schemas, docs, tests, and reproducible projections, not
raw private payload snapshots.

If a reviewer needs data truth, use the live local machine or a redacted export.
Do not force-add these SQLite files into Git unless there is a separate private
artifact repo with an explicit privacy decision.

## Live Services

- Read API and Suite Status: `http://127.0.0.1:8790`
- Switchboard UI: `http://127.0.0.1:8787`
- Palimpsest UI: `http://127.0.0.1:8788`

Current health shape:

- API node: `suite-v1.5-local-manager`
- Storage engine: SQLite
- Main DB path: `runtime/suite-v1.5.sqlite3`
- Privacy default: private

Useful live checks:

```bash
./start.sh status
curl -fsS http://127.0.0.1:8790/api/health
curl -fsS http://127.0.0.1:8790/api/status
curl -fsS 'http://127.0.0.1:8790/api/searchability'
curl -fsS 'http://127.0.0.1:8790/api/search?q=canonical%20editor&limit=10'
curl -fsS 'http://127.0.0.1:8790/api/palimpsest/calendar'
```

## Whole Suite V1 UI Surface

The reviewer must treat the UI as the whole Suite v1, not just one Palimpsest
card.

`8790` is the Suite Status and read API surface:

- UI code: `runtime/services/suite_read_api.py`, function `status_page_html`.
- Purpose: root-level status for Switchboard, Palimpsest, and Agent Ops.
- Data source: materialized SQLite plus `suite-data-gate.json`.
- Important API routes:
  - `/api/health`
  - `/api/status`
  - `/api/lanes`
  - `/api/search`
  - `/api/searchability`
  - `/api/search/newspaper`
  - `/api/switchboard/companies`
  - `/api/switchboard/bric-board`
  - `/api/switchboard/task-ledger`
  - `/api/palimpsest/streams`
  - `/api/palimpsest/fast-home`
  - `/api/palimpsest/source-refs`
  - `/api/palimpsest/activities`
  - `/api/palimpsest/calendar`
  - `/api/palimpsest/tool/{meeting|x|switchboard|agentops|aichat}`

`8787` is the Switchboard Streamlit UI:

- UI code: `switchboard/ui/app.py`.
- Purpose: companies, projects, Bric Board, task ledger, and Switchboard
  explanation surfaces.
- API dependencies:
  - `/api/switchboard/companies`
  - `/api/switchboard/bric-board`
  - `/api/switchboard/task-ledger`
- Review focus:
  - Task ledger rows should appear only where they belong: main page, company
    page, or project page.
  - Brickboard-specific ledger rows should not appear as unrelated company or
    project work.
  - The user-facing explanation should be plain English and file-backed.

`8788` is the Palimpsest fast HTML UI:

- UI code: `palimpsest/html/palimpsest_fast.html`.
- Server code: `runtime/services/suite_palimpsest_fast_server.py`.
- Purpose: On This Day, Tools, Sources, Newspaper, and Palimpsest activity.
- API dependencies:
  - `/api/palimpsest/fast-home`
  - `/api/palimpsest/streams`
  - `/api/palimpsest/activities`
  - `/api/palimpsest/source-refs`
  - `/api/palimpsest/actions`
  - `/api/palimpsest/tool/{meeting|x|switchboard|agentops|aichat}`
  - `/api/palimpsest/meeting/{id}`
  - `/api/search/newspaper`
- Action routes:
  - `/api/palimpsest/actions/meeting/scan-desktop`
  - `/api/palimpsest/actions/meeting/start`
  - `/api/palimpsest/actions/x/sync`
  - `/api/palimpsest/actions/aichat/local-pull`
  - `/api/palimpsest/actions/aichat/add-export-root`
- Review focus:
  - Newspaper must be dynamic, not hardcoded.
  - X newspaper items need actual tweet text when allowed by private policy.
  - Meeting newspaper items need actual meeting summaries, not just recording
    timestamps.
  - AI activity should display agents, main agents, and subagents clearly.

## Current Lane State

Agent Ops is fully live:

- `agent_timestamps`: live
- `agentops_md`: live
- `canonical_editor`: live
- `insultbench_md`: live
- `mistakes_md`: live
- `research_md`: live
- `start_md`: live
- `talk_to_agent`: live
- `talk_to_chrome`: live

Palimpsest is fully live:

- `ai_chat_ingest`: live
- `dated_timeline`: live
- `lineage_privacy_health`: live
- `meeting_transcriber`: live
- `newspaper`: live
- `project_tree`: live
- `rag_sources`: live
- `x_scraper`: live

Switchboard is mixed and intentionally last:

- `brickboard`: live
- `canonical_editor`: live
- `git_backbone`: live
- `project_trees`: live
- `hooks_ingest`: hold
- `hooks_record`: hold
- `pull_bundles`: hold

## Current Table Counts

Main Suite DB:

- `timeline_activities`: 40,922 rows
- `search_documents`: 42,144 rows
- `searchability_audit`: 17 rows
- `switchboard_task_ledger`: 101 rows

Timeline streams:

- `ai_chat`: 39,587 rows across 3,208 thread keys
- `x`: 1,324 rows
- `meeting`: 11 rows

X/Twitter DB:

- `posts`: 1,324 rows
- `comments`: 6,519 rows
- `runs`: 13 rows

Important interpretation:

- These counts prove data exists, but counts are not the product.
- The product needs better human interpretation: actual tweet text, meeting
  summaries, annotations, ratings, newspaper sections, and source trust labels.
- Metadata-only cards are not enough for the newspaper experience.

## Adjacent Repos And Coming Data Sources

These are not inside the Suite repo, but they matter for the near-term Palimpsest
and public/private search design.

`/Users/p/Desktop/main/pratikr`:

- Git repo: yes.
- Remote: `https://github.com/Pratikreddy/pratikr.git`.
- Status observed: clean, `main...origin/main`.
- Shape: `frontend/`, `backend/`, `docs/`.
- Relevant files include:
  - `frontend/package.json`
  - `backend/package.json`
  - `backend/server.mjs`
  - `docs/README.md`
  - `docs/palimpsest-public-safety-note.md`
  - `frontend/tests/public-data-safety.test.ts`
  - `frontend/tests/public-feed.test.ts`
- Review role: likely public/private receiver surface for curated Palimpsest
  exports and public search. It should receive cleared data, not raw private
  Suite payloads.

`/Users/p/Desktop/main/pratikreddy.com`:

- Git repo: yes.
- Remote: `https://github.com/Pratikreddy/pratikreddy.com.git`.
- Status observed: not clean; many files are renamed into `frontend/`, new
  `backend/` and docs are present, and old `src/` files are deleted.
- Shape: appears to be an older/current public site repo being reorganized into
  the same frontend/backend/docs layout.
- Review role: possible older public-site receiver or transition twin. Do not
  assume it is the current public target until its dirty worktree is reviewed.

`/Users/p/Desktop/main/statements/unionbank_service`:

- Git repo: yes.
- Remote:
  `https://github.com/Pratikreddy/personal-finance-dashbord-for-union-bacnk-users.git`.
- Status observed: dirty on branch `pro-review`; backend routes, UI components,
  Streamlit app, and `data/app.db` are modified; old Streamlit pages are being
  moved into `ui/archived_pages/` and `ui/views/`.
- Shape: private financial data app with API, Streamlit UI, import tools, tests,
  and local SQLite DB.
- Review role: financial data provider for Palimpsest after a privacy gate. It
  should provide derived summaries, categories, balances/trends, and source
  references, not raw bank payloads in the Suite repo.

Finance backup mirrors observed:

- `/Users/p/Desktop/work/github-backup/mirrors/Pratikreddy/finance.git`
- `/Users/p/Desktop/work/github-backup/mirrors/Pratikreddy/personal-finance-dashbord-for-union-bacnk-users.git`

These are backup mirrors, not active working trees for this Suite review.

## SQLite Shape Without Payload Dumps

`timeline_activities` is the main daily Palimpsest spine. Important columns:

- `event_date`, `event_at`: when the thing belongs on the timeline.
- `stream`: source family such as `ai_chat`, `x`, or `meeting`.
- `title`, `detail`, `status`: human-facing summary fields.
- `source_ref`, `source_path`, `source_record_id`: provenance.
- `open_target`, `external_url`: where the user can open the source.
- `token_count`, token component fields, `model`, `role`: assistant usage stats.
- `thread_key`: source conversation/thread id.
- `agent_kind`: `main` or `subagent`.
- `agent_nickname`: local subagent label when available.
- `parent_thread_id`: parent agent thread when available.

`search_documents` is the derived search layer. Important columns:

- `doc_id`: stable search result id.
- `root_key`, `lane_key`: Suite table identity.
- `kind`, `stream`, `event_date`, `event_at`: filter and grouping fields.
- `title`, `summary`, `status`: searchable display text.
- `source_ref`, `source_path`, `source_record_id`: provenance.
- `open_target`, `external_url`: target for opening the result.
- `media_refs_json`: allowed media references only.
- `searchable_fields_json`, `held_fields_json`: audit of what was indexed or held.
- `tags_json`, `metadata_json`: structured metadata.

`searchability_audit` is the per-lane searchability report. Important columns:

- `root_key`, `lane_key`, `label`, `state`, `exposure_state`
- `indexed_records`
- `searchable_fields_json`
- `held_fields_json`
- `media_refs`
- `calendar_fit`, `newspaper_fit`, `rag_fit`
- `freshness_json`
- `tests_status`
- `notes`

`switchboard_task_ledger` is the imported/derived task ledger surface. Important columns:

- `task_row_id`
- `source_path`, `source_index`
- `service_id`, `project_root`
- `timestamp`, `title`, `summary`, `version`
- `agent`, `tool`
- `tags_json`, `changed_paths_json`, `notes_json`
- `duplicate_key`, `legacy_task_id`
- `runtime_services_json`
- `dependencies_json`, `cross_dependencies_json`

X/Twitter local DB shape:

- `posts`: URL, status id, author handle/name, first seen time, latest post
  timestamp, latest version hash, tags, NSFW candidate flags.
- `comments`: parent post id, comment URL, reply hash, author handle/name,
  first seen time, latest timestamp, latest version hash, tags, NSFW flags.
- `runs`: scrape run id, kind, status, stage, started/finished time, totals,
  failure counts, current item, message, metadata, comments saved.

This packet does not include tweet bodies, meeting transcript text, chat message
bodies, cookies, tokens, session payloads, embeddings, or raw source dumps.

## Data Flow In Plain English

1. Source tools collect private local data.
2. The read API materializes safe projections into `runtime/suite-v1.5.sqlite3`.
3. Palimpsest reads the daily timeline from `timeline_activities`.
4. Search reads derived documents from `search_documents` and FTS5.
5. Searchability reads lane-level audit rows from `searchability_audit`.
6. The UI should display human-useful summaries and open targets, not raw DB rows.
7. The newspaper should be a dynamic view over annotated/rated source material,
   not a hardcoded page.

## Current Human-Readability Gaps

These are the high-value review targets:

- Newspaper needs sections such as finance, sports, global news, stats, tools,
  sources, and on-this-day.
- Newspaper cards need actual useful body text where the private policy allows it:
  tweet text for X rows and meeting summaries for meetings.
- The system needs annotation/rating fields so only cleared material appears as
  polished newspaper content.
- Search results should answer "what is this about?" without forcing the user to
  infer from collection timestamps or source ids.
- Pull stats should emphasize new useful data added by a pull, not raw metadata
  item counts.
- Agent activity should say agents, main agents, and subagents, not chats.
- Task ledger should be understandable in normal language and grouped by the
  company/project/service it belongs to.
- Searchability needs to expand from "can find metadata" to "can answer useful
  human questions" across Suite, Palimpsest, Agent Ops, finance, and the public
  pratikr receiver path.
- Public receiver repos must get only cleared exports. Private providers such as
  finance and local assistant data must stay private unless an explicit export
  policy approves a derived field.

## Mistakes And Corrections To Carry Into Review

These are the concrete mistakes from the recent Suite/Palimpsest/Agent Ops
thread. They are written as operational guardrails for the next reviewer and
builder agents.

- Do not report tests as passed unless the command was actually run and the
  result is known.
- Do not claim a feature is searchable just because metadata rows exist.
- Do not claim the Palimpsest newspaper is launch-ready until dynamic annotated
  content exists and is verified in the UI.
- Do not show metadata-only X cards when the user needs the actual tweet text
  for private reading.
- Do not show only recording timestamps for meetings when the user needs the
  actual meeting summary and what was discussed.
- Do not hardcode newspaper sections. Newspaper must be a dynamic projection over
  daily source data plus annotations/ratings.
- Do not redesign locked UI surfaces while fixing data sync or searchability.
- Do not show raw token receipt/private-message rows as the default AI activity
  card.
- Do not call local assistant sessions "chats" when the useful unit is agent,
  main agent, and subagent.
- Do not treat subagent threads as ordinary main conversations; tag them with
  parent thread and nickname when source metadata proves it.
- Do not dump private SQLite payloads into Git. Commit code, schemas, review
  packets, and reproducible commands instead.
- Do not ignore adjacent data providers/receivers: finance is a private provider
  candidate; `pratikr` is a receiver/export candidate.
- Do not assume dirty adjacent repos are ready. `pratikreddy.com` and
  `unionbank_service` need their own review before being treated as clean inputs.
- Do not make counts the product. Counts help prove data exists; the UI must show
  useful, readable, source-backed information.

## Review Questions For GPT Pro

Ask GPT Pro to review the current code and this packet for these exact questions:

1. Is the private data boundary correct: schemas and counts in Git, raw payloads
   out of Git?
2. Is the current SQLite projection enough for a Jarvis-style local assistant, or
   does it need a separate annotation table before the newspaper can be useful?
3. What exact fields should a `newspaper_items` or annotation projection contain
   so X posts, meetings, maps, tools, and sources become human-readable?
4. How should tweet text and meeting summaries be exposed privately without
   leaking cookies, tokens, full transcripts, or unrelated raw chat payloads?
5. What is the smallest next code brick to make Palimpsest Newspaper dynamic and
   useful without redesigning the locked UI?
6. What Switchboard task-ledger grouping should exist so main page, company page,
   and project page show only relevant ledger rows?
7. What tests should protect this from regressing into metadata-only cards?
8. How should finance-derived summaries enter Palimpsest without leaking raw bank
   data?
9. Should `pratikr` be the public receiver for curated Palimpsest/search exports,
   and what exact export contract should it consume?
10. What minimal schema change upgrades searchability from metadata search to
   annotated human-readable knowledge without making the UI more complex?

## Verification Already Run For The Latest Commit

- Python compile passed for the touched Python files.
- Focused unit tests passed: 40 tests.
- Live DB check for `2026-06-14` showed `2` main agents and `2` subagents.
- Browser check on Palimpsest confirmed:
  - `Agents` is visible.
  - `2 main agents, 2 subagents` is visible.
  - `Chats viewer` is absent.
  - `Pull stats above` is absent.
  - The old detailed token receipt/private message row section is absent.

## Non-Goals For This Packet

- Do not commit the SQLite databases.
- Do not dump private payload rows into documentation.
- Do not redesign the locked UI.
- Do not make Switchboard the first target; Palimpsest and Agent Ops are the
  current priority, with shared Switchboard plumbing handled only when necessary.
- Do not claim the newspaper is fully solved until dynamic annotated content is
  present and tested.
