# Suite v1 Data Transfer Truth Matrix

Generated: 2026-06-01 IST

## Contract

- Worktree: `/Users/p/Desktop/suite-v1-build`
- Branch: `suite-v1`
- Remote: `Pratikreddy/suite`
- Scope: local-only transfer truth for Agent Ops v1, Palimpsest v1, and Switchboard v2.
- `.47`, SSH, remote servers, old GitHub account routing, raw credentials, and raw media pulls are not touched.
- Old brics are obsolete evidence unless a new Suite v1 bridge accepts them. They are not active truth.
- If a lane is broken, policy-blocked, or needs new importer code, document it here instead of pretending the data is migrated.

## Executive Truth

Backend brics are built and registered. That does not mean all old data is transferred.

Actual transfer into Suite v1 is metadata/ref-heavy, not raw-payload transfer:

- Palimpsest: all 8 local meeting manifests are represented as Suite source records/raw refs/count evidence.
- Palimpsest adjacent lanes now have local metadata imports for X counts, RAG/AI Chat provider refs, Timeline/Project Tree refs, and provisional Lineage/Privacy/Data Health counts.
- Switchboard: current Suite v1 backend bric registry is transferred as new truth; Project Trees, Hooks, and Pull Bundles have redacted metadata/dry-run imports. Old Switchboard bric rows are not active truth.
- Agent Ops: typed work/completion/approval mechanics are transferred; manager files, canonical/editor, agent, Chrome, and timestamp lanes have source-ref/count imports. Old manager rows are not bulk-promoted.

Everything else is either smoke-tested, inventoried-only, blocked, or obsolete/do-not-transfer.

The safe ref-index layer is now present in
`sysdocs/documentation/2026-06-01-suite-v1-local-source-ref-index.json`.
It records 23 local old-data refs as paths, hashes, counts, privacy/status, and next brics:

- Palimpsest: 8 refs
- Switchboard: 9 refs
- Agent Ops: 6 refs
- Safe ref-indexed: 16
- Obsolete ref-indexed: 6
- Blocked ref-indexed: 1

This is not raw payload import. It is the new Suite v1 map for what can be imported next.

The Pratik-name-first feature map for UI planning lives in
`sysdocs/documentation/2026-06-01-suite-v1-feature-tree-readiness.md`.

## Palimpsest v1

| Lane | Old local data | New Suite v1 state | Status | What is left |
| --- | --- | --- | --- | --- |
| Meeting Transcriber / full meeting library | 8 local meeting manifests across current and legacy completed meeting runs | `meeting_metadata.py`, tests, registry row, local backfill evidence, full-sweep JSON with 8 records and 0 rejects | GO_WITH_HOLDS / metadata transferred | Reviewed summaries only; raw media/transcripts/screenshots/frames/breakdowns stay local |
| Meeting runtime/artifacts | extractor scripts/docs/state/library, 1,391 library files | Suite stores refs/counts, not runtime | smoke-tested | Package runner only if Palimpsest runtime is promoted |
| Raw archive ledgers | 4 archived videos; 4 archive rows; 4 deletion-ledger rows | raw refs for all 8 meeting manifests where present | inventoried-only | archive-ledger source-ref importer |
| Source registry bridge | 18 source rows; source-map has 14 local repos, 8 primary sources, 17 reservoir files, 16 outputs | bridge and reconciliation modules exist | smoke-tested | redacted source-map projection with accepts/rejects |
| X/Twit reservoir | 1,239 personal rows; 7,574 X archive rows | counts+refs import: 1,239 threads/posts, 5,878 comments, hashes/coverage only | GO_WITH_HOLDS / metadata transferred | raw rows, handles, URLs, screenshots, prompt/RAG use |
| RAG/retrieval | 12-source RAG manifest; private retrieval output refs | 12-source manifest ref, 22,688 private retrieval rows ref-only | GO_WITH_HOLDS / ref-only transferred | raw chunks, embeddings, vectors, private text |
| AI conversations | GPT/OpenAI and Claude provider manifests | 2 provider refs, 22,688 ingested records ref-only, 5,227 files discovered | GO_WITH_HOLDS / provider counts transferred | raw chats/messages/session payloads and `.47` exports |
| Notes/raw words | 1 manual Notes row; notes export file | raw-preservation/policy gates exist | smoke-tested | reviewed Notes summary/source-ref registry |
| Timeline/private records | 23 timeline files; 5 timeline rows | metadata import: 5 row count, source-state/status refs, hashes | GO_WITH_HOLDS / metadata transferred | live promoted records/contracts and private row text |
| Static timeline UI | 1 static page | no backend destination | obsolete/do-not-transfer | UI freeze remains |
| Catalog/inbox/labels/media | catalog 22, inbox 12, labels 11, summaries 4 | provisional lineage/privacy/data-health counts; 45 catalog/label/inbox files, 1,304 media candidates counted | GO_WITH_HOLDS / provisional metadata transferred | final taxonomy, media display, old-label promotion |
| Old Palimpsest brics | old registry 62 brics plus 6 candidates | current Suite registry only | obsolete/do-not-transfer | old rows may be lineage refs only |
| Tool configs | Gemini/Qwen/opencode configs | ignored `.local-runtime` only | transferred-local-only | human review before any tracked note |
| External/future lanes | Gmail, Drive, finance, `.47` rows | blocked by policy | blocked | human-gated export/import plan |

Palimpsest bottom line: metadata/ref/count views are ready under `GO_WITH_HOLDS`; raw content and promoted live records remain held.

## Switchboard v2

| Lane | Old local data | New Suite v1 state | Status | What is left |
| --- | --- | --- | --- | --- |
| Pull-bundle/Git Gateway sync | old API has pull/git endpoints; old history has 0 bundles; dry-run evidence has 2 blocked runs | sync transaction, `no_downstream_write=true`, dry-run metadata refs | GO_WITH_HOLDS / lane metadata transferred | real bundle history remains HOLD because old history has 0 real bundles |
| Account routing | scattered old evidence; old dashboard remotes differ | account contract and validation | smoke-tested | live preflight record before writes |
| Commit/push/PR lane | old direct action endpoints | validation-only commit lane and human gates | smoke-tested | future release transaction runner |
| Current bric registry | old registry 254 brics plus 2 candidates | new registry has 32 rows, 31 code-backed brics, 1 branch event, 0 stale, 0 candidates; Brickboard active items are Suite v1 `brick-registry.json.bricks` only | transferred | none for current backend registry |
| Obsolete old bric rows | old registry rows, old markdown bric-style rows | no active truth destination | obsolete/do-not-transfer | lineage/reject only by lane |
| Task ledger rows | old task markdown 3,543 lines; 96 headings; 210 parseable rows | bridge exists | smoke-tested | approval-backfill policy/import |
| Route ownership | old API 70 endpoints; old node API 23 routes | 7 route ownership keys | smoke-tested | thin runtime API shim/UI compatibility |
| Agent-control state | old hooks 7 files / 2,588 lines | evidence-only state, `execution_enabled=false` | smoke-tested | read-only display endpoint only |
| Context packet/hooks | old hooks registry and runtime | safe hook/context metadata import: counts, names, booleans, source refs only | GO_WITH_HOLDS / safe metadata transferred | raw prompts/session payloads/live ingest remain HOLD |
| Runtime config | old config/manifests: services 18, servers 4, envs 9, projects 14, workspaces 4 | compressed Project Trees summary manifest with section digests and gate counts | GO_WITH_HOLDS / redacted local metadata transferred | `.47`, live remote proof, env/host/user/command bodies |
| Remote/node actions | old sysdocs/deploy/restart/inspect endpoints; old server manifest includes `.47`, `.114`, `.253` | no active transfer | blocked | human-gated `.47` proof |
| Backend/UI compatibility | old backend/UI coupling | backend compatibility tests only | smoke-tested | UI planner/build after sign-off |
| Evidence cache | 12 old JSON files | counts/gates only | inventoried-only | evidence importer brics per lane |

Switchboard bottom line: v2 backend contracts are real, and redacted metadata views can be planned. Old runtime/data is not bulk migrated; `.47` remains later and human-gated.

## Agent Ops v1

| Lane | Old local data | New Suite v1 state | Status | What is left |
| --- | --- | --- | --- | --- |
| Current intake rows | 815 lines; 314 rows: 174 active, 137 done, 2 blocked, 1 superseded | source refs, hashes, status counts only | GO_WITH_HOLDS / metadata transferred | row bodies/raw Pratik words remain HOLD |
| Historical archive/stale rows | 13,196-line archive; 138 stale mirror rows | source refs only | obsolete/do-not-transfer | archive ref index only |
| Canonical edit log | 24 JSONL rows | canonical editor/backend path exists; 24 rows and 42 targets counted | GO_WITH_HOLDS / metadata transferred | JSONL payload promotion remains HOLD |
| Tasks completed/projections | old completed/task evidence; 181 parsed entries in prior bridge | projection and bridge modules | blocked | approval-backfill policy |
| Approval/completion mechanics | old status text, no uniform independent approval | typed approval/completion contracts | transferred | old-data backfill still separate |
| MISTAKES/guardrails | 100 lines, 13 sections | complaint-pattern module exists; 13 mistake entries counted | GO_WITH_HOLDS / metadata transferred | cleaned pattern promotion and body duplication remain HOLD |
| Raw Pratik words | 80 `source-*` files; 30 plan-source md; 27 note-source html | raw-source-ref policy exists | smoke-tested | source-language ref index |
| Prior chat/session refs | archive/read-and-ingest/session refs | AI/source registry modules; agent/chrome source refs and counts only | GO_WITH_HOLDS / source refs transferred | raw session text, Chrome/GPT proof, agent round-trip proof |
| Old registry mirrors | old Agent Ops registry 365 stale brics; 97 manager mirror rows | new Switchboard registry only | obsolete/do-not-transfer | lineage refs only |
| Manager tasks/active lanes | suite 96, switchboard 70, agent_ops 66, website 38, palimpsest 26 | no bulk active truth | inventoried-only | lane classifier keep/simplify/defer/archive |
| Agent instructions/routing docs | 7 instruction docs | source records/guardrail extraction only; start.md pointer counted | GO_WITH_HOLDS / source refs transferred | stale tool-specific rule promotion |
| `.47` deployment evidence | only policy/gates, no allowed proof | later package/deploy proof | blocked | human-provided proof |

Agent Ops bottom line: new v1 mechanics are transferred, and source-ref/count UI lanes can be planned. Old Agent Ops records remain old-manager evidence until classified and bridged.

## UI Planner Readiness

The UI planner may use the backend contracts and current registry, but must not assume old data is fully migrated.

UI plans should expose status per lane:

- `transferred`
- `smoke-tested`
- `inventoried-only`
- `blocked`
- `obsolete/do-not-transfer`

Do not build UI screens that imply all old Agent Ops, Palimpsest, or Switchboard caches are already active Suite v1 truth.

## Required Next Transfer Brics

1. `suite-v1-p3-b10-palimpsest-source-map-projection`
2. `suite-v1-p3-b11-x-twit-redacted-manifest-import`
3. `suite-v1-p3-b12-rag-retrieval-manifest-import`
4. `suite-v1-p3-b13-ai-conversation-local-export-import`
5. `suite-v1-p3-b14-notes-and-raw-source-ref-index`
6. `suite-v1-p3-b15-timeline-record-adapter`
7. `suite-v1-p4-b09-switchboard-approval-backfill-policy`
8. `suite-v1-p4-b10-switchboard-runtime-manifest-redaction`
9. `suite-v1-p4-b11-switchboard-ui-api-compatibility-shim`
10. `suite-v1-p1-b02-agentops-intake-row-bridge`
11. `suite-v1-p1-b03-agentops-canonical-log-import`
12. `suite-v1-p1-b04-agentops-mistakes-pattern-import`
13. `suite-v1-p1-b05-agentops-session-ref-import`
14. `suite-v1-p1-b06-agentops-lane-classifier`

These are transfer/import brics, not old bric resurrection.
