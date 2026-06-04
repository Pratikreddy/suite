# Suite v1 Codex incident audit

Date: 2026-06-04  
Scope: local Codex conversations and Suite v1 backend/data state from 2026-05-28 through 2026-06-04.  
Mode: audit/report only. No implementation code, no agents spawned, no commits, no staging.

## Executive finding

The Suite v1 backend was not ready for UI build. The earlier Codex pass produced a large amount of contracts, validators, docs, tests, registry rows, and worker reports, but it did not produce the basic serving/data layer the UI needed.

2026-06-04 corrective instruction for the next backend agent: do not turn this into a
large feature-table project. Suite v1 should be driven by a small **data gate** and
singular control files. One local control file should define node type, ports,
privacy/exposure state, enabled suite items, projection paths, and freshness policy. A
lane must be makeable private or HOLD by changing one value, not by editing many feature
tables. Manager nodes get the dense cross-suite UI; server/project nodes get a slim
identity/health/snapshot UI. Timestamped, redacted data collection is the core.

The cleanest local evidence:

- Main Suite v1 manager thread: `019e7c19-957e-74d1-92ea-359e1780de06`.
- Threads in that manager tree: `181` total = `1` manager + `180` spawned worker/reviewer agents.
- Local DB token total for that tree: `923,120,305` `threads.tokens_used`.
- Suite-v1-specific workers inside that tree: `122`, using `531,788,982` local DB tokens.
- Related Suite v1 threads from the last week outside the strict tree: `124` threads, `532,979,430` tokens. This overlaps with the manager tree; do not add it to the 923M total.
- All `180` spawned threads under the main manager are marked `closed` in `thread_spawn_edges`.

Token caveat: `threads.tokens_used` is the local Codex app/thread database count. It includes large inherited context and cached/context traffic. It is the right local answer for "what did Codex burn locally," but it is not a billing invoice.

## What Codex actually did

The git history shows real work, but the work was not the missing backend-serving/data-read layer:

- Created a clean `suite-v1` branch and many Phase 1 governance walls: work items, completion events, approvals, source records, canonical editor, task projection, reviewer gate.
- Added Phase 2 Git Gateway contracts/adapters: transaction, account routing, pull-bundle sync, commit/PR lane, human-lane gate, compatibility adapter.
- Added Phase 3 Palimpsest/source contracts: source bridge, source policy, AI ingest metadata, complaint pattern ingestion, retrieval eligibility, reconciliation.
- Added Phase 4 Switchboard/control contracts: route ownership metadata, context assembler, bric registry v2, task ledger bridge, approval gate, canonical backend edit path, agent control state, backend compatibility tests.
- Added review packets and warning closeouts: GPT review, Claude review, round-2 review, `148/154/155 passed` test claims.
- Added local import/backfill docs and some projections: source ref index, feature tree readiness, UI data state tables, meeting metadata backfill, Palimpsest timeline spine/loaders, Switchboard v2 brics, Brickboard scope gating, Streamlit UI projection.

This is not nothing. The failure is that the pass measured "contracts and tests exist" as backend readiness, while the UI needed "serving endpoints and materialized data exist."

## The false pass

| Claim / gate that passed | What the evidence says now |
| --- | --- |
| "Backend brics passed" / "backend review closeout" | Mostly schema, adapter, validation, and ownership metadata passed. No Suite v1 HTTP backend exists. |
| `148 passed`, then `154 passed`, then `155 passed` | These were test-suite counts for contracts/validators/smoke checks. They did not prove UI-readable endpoint data. |
| "Route ownership split" | `switchboard/switchboard/api_routes/ownership.py` contains 7 route-key metadata records and helper functions. It imports no FastAPI/uvicorn and serves nothing. |
| "Old-new smoke no blocker" | Old Switchboard has `70` `api.py` routes plus `23` `node_api.py` routes. New Suite v1 has only `7` route keys, not endpoint implementations. |
| "Local imports/backfills" | Only two materialized evidence JSON files exist under Suite v1 evidence: `brick-registry.json` and `project-tree-projection.json`. |
| "UI can proceed after warning closeout" | The UI was handed a contract/test story, not a functioning read API or full materialized projections. |

## Current backend/data gaps

1. No serving layer

   Suite v1 has no FastAPI/uvicorn/HTTP backend. The only current UI files are Streamlit apps:

   - `switchboard/ui/app.py`
   - `palimpsest/ui/app.py`

   The route ownership file is pure metadata:

   - `switchboard/switchboard/api_routes/ownership.py`

2. Route coverage collapsed

   Verified old endpoint decorators:

   - `/Users/p/Desktop/dashboard/switchboard/api.py`: `70`
   - `/Users/p/Desktop/dashboard/switchboard/node_api.py`: `23`

   New Suite v1 route ownership keys:

   - `manager_state`
   - `project_registry`
   - `runtime_health`
   - `bric_registry`
   - `git_gateway`
   - `pull_bundle_safety`
   - `context_packet_status`

   That is a 93-endpoint old surface reduced to 7 labels, without a complete old-to-new migration map.

3. Materialized evidence is almost blank

   Current Suite v1 evidence files found:

   - `switchboard/switchboard/evidence/brick-registry.json`
   - `switchboard/switchboard/evidence/project-tree-projection.json`

   Missing as UI-readable materialized data: most Switchboard adapters, all Palimpsest wall projections, and Agent Ops wall projections. The June 3 backend gap audit counted 19 contract lanes with only 2 materialized evidence outputs.

4. Tests proved the wrong thing

   The tests proved contracts reject bad data, approvals gate some transitions, and registries are internally consistent. They did not prove:

   - `GET /api/...` exists.
   - Streamlit can load every required lane from Suite v1 data.
   - Old Switchboard companies/projects/tasks are present.
   - Palimpsest timeline rows are dated across X, AI chats, RAG/reservoir, meetings, and project trees.
   - Agent Ops manager state is materialized as a UI-readable projection.

5. Old data was referenced, not migrated

   Prior docs identify old data counts as lineage/backfill candidates, not live migrated truth:

   - Switchboard old completed tasks: `96`
   - Switchboard old brics: `254` plus candidates
   - Agent Ops old completed/task-like rows: `250`
   - Agent Ops old brics: `365`
   - Agent Ops manager ledger: `459`

   The approval-backfill policy blocked blind migration, which is reasonable, but Codex still let the backend look "done" without that missing data clearly blocking the UI handoff.

6. Timeline/date spine is incomplete

   The later gap audit says meetings are dated, while X posts, reservoir/RAG, timeline rows, and AI chats are mostly count/ref based. That explains why a calendar/timeline UI would look meeting-heavy or blank outside meetings.

7. Desktop/source-of-truth sprawl remains unresolved

   Active or parallel roots include:

   - `/Users/p/Desktop/dashboard`
   - `/Users/p/Desktop/agent-ops`
   - `/Users/p/Desktop/palimpsest`
   - `/Users/p/Desktop/suite-v1-build`
   - `/Users/p/Desktop/suite-v1-ui-venv`
   - nested/duplicated Switchboard copies in several roots

   Codex did not consolidate this into one source of truth before declaring the backend ready.

## Agent and token breakdown

Main manager tree:

| Metric | Count |
| --- | ---: |
| Manager thread | 1 |
| Spawned workers/reviewers | 180 |
| Total threads in tree | 181 |
| All spawned thread statuses | 180 closed |
| Local DB tokens for tree | 923,120,305 |
| First thread timestamp UTC | 2026-05-31 03:35:12 |
| Last update UTC | 2026-06-03 16:13:12 |

Child-worker tokens by day:

| UTC day | Spawned threads | Tokens |
| --- | ---: | ---: |
| 2026-05-31 | 105 | 77,875,646 |
| 2026-06-01 | 70 | 492,660,500 |
| 2026-06-02 | 1 | 646,508 |
| 2026-06-03 | 4 | 6,124,213 |

The manager thread itself used `345,813,438` tokens. Two child threads were extreme outliers:

- `Check Suite v1 LOC gap`: `212,610,413`
- `Audit Suite v1 reviewer packet`: `208,901,493`

Those two alone account for `421,511,906` local DB tokens.

Worker category summary from titles/prompts:

| Bucket | Threads | Tokens |
| --- | ---: | ---: |
| review/audit/verify | 81 | 265,134,560 |
| other / manager-context inherited | 14 | 227,578,595 |
| local import/backfill | 60 | 64,646,032 |
| build/patch | 23 | 19,170,298 |
| plan/map | 2 | 777,382 |

Important interpretation: most thread count was review/import/fan-out, not direct backend construction.

## Where the draft went wrong

Codex treated "bric exists" as "feature exists." That is the central failure.

The pass created bric rows, registry metadata, docs, and tests, then used those artifacts to certify readiness. But Suite v1 needed a smaller, harder gate:

1. Is there a backend process?
2. Does it expose the read endpoints?
3. Do those endpoints return materialized projections?
4. Do the projections cover old required data?
5. Does the UI read those projections without direct old-repo fallback?

The answer today is no. The existing work is a foundation and partial metadata system, not a complete backend.

## Minimum honest standard before UI build

UI should not be treated as unblocked until these gates pass:

1. One data-gate/control file exists for node type, privacy, exposure, ports, enabled
   suite items, projection paths, and freshness.
2. A read API exists, even if it is a small shim.
3. Every UI lane has one materialized, redacted projection file or endpoint.
4. The old 93 endpoint surface has an explicit old-to-new map: kept, merged, deferred, deleted, or human-gated.
5. Palimpsest timeline rows have real dates across meetings, X/Twit, AI chats, RAG/reservoir, and project-tree events, or the missing-date lanes are visibly blocked.
6. Agent Ops manager state is materialized as data, not read ad hoc from `AGENT_OPS.md`.
7. Manager-node and server-node response shapes are separated, so a server node never inherits the dense manager UI.
8. Tests include endpoint/read-shape checks, not only schema/contract checks.
9. The final reviewer packet must say "backend not ready" if any of the above are missing, regardless of bric count or pytest count.

## Evidence touched

Read-only evidence inspected:

- `/Users/p/.codex/state_5.sqlite`
- `/Users/p/.codex/sessions/2026/05/28` through `/Users/p/.codex/sessions/2026/06/04`
- `/Users/p/Desktop/suite-v1-build/sysdocs/documentation/2026-05-31-suite-parallel-backend-build-snippet.md`
- `/Users/p/Desktop/suite-v1-build/sysdocs/documentation/2026-06-01-0857-suite-v1-backend-review-gpt-5-5-pro.md`
- `/Users/p/Desktop/suite-v1-build/sysdocs/documentation/2026-06-01-suite-v1-warning-closeout.md`
- `/Users/p/Desktop/suite-v1-build/sysdocs/documentation/2026-06-03-suite-v1-backend-gap-audit.md`
- `/Users/p/Desktop/suite-v1-build/switchboard/switchboard/api_routes/ownership.py`
- `/Users/p/Desktop/suite-v1-build/switchboard/switchboard/evidence/`
- `/Users/p/Desktop/dashboard/switchboard/api.py`
- `/Users/p/Desktop/dashboard/switchboard/node_api.py`
- `git log` and `git status` in `/Users/p/Desktop/suite-v1-build`

No code changes were made by this audit.
