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

Actual transfer into Suite v1 is narrow:

- Palimpsest: all 8 local meeting manifests are represented as Suite source records/raw refs/count evidence.
- Switchboard: current Suite v1 backend bric registry is transferred as new truth; old Switchboard bric rows are not.
- Agent Ops: typed work/completion/approval mechanics are transferred; old manager rows are not bulk-promoted.

Everything else is either smoke-tested, inventoried-only, blocked, or obsolete/do-not-transfer.

The safe ref-index layer is now present in
`documentation/2026-06-01-suite-v1-local-source-ref-index.json`.
It records 23 local old-data refs as paths, hashes, counts, privacy/status, and next brics:

- Palimpsest: 8 refs
- Switchboard: 9 refs
- Agent Ops: 6 refs
- Safe ref-indexed: 16
- Obsolete ref-indexed: 6
- Blocked ref-indexed: 1

This is not raw payload import. It is the new Suite v1 map for what can be imported next.

The Pratik-name-first feature map for UI planning lives in
`documentation/2026-06-01-suite-v1-feature-tree-readiness.md`.

## Palimpsest v1

| Lane | Old local data | New Suite v1 state | Status | What is left |
| --- | --- | --- | --- | --- |
| Meeting Transcriber / full meeting library | 8 local meeting manifests across current and legacy completed meeting runs | `meeting_metadata.py`, tests, registry row, local backfill evidence, full-sweep JSON with 8 records and 0 rejects | transferred | Reviewed summaries only; raw media/transcripts stay local |
| Meeting runtime/artifacts | extractor scripts/docs/state/library, 1,391 library files | Suite stores refs/counts, not runtime | smoke-tested | Package runner only if Palimpsest runtime is promoted |
| Raw archive ledgers | 4 archived videos; 4 archive rows; 4 deletion-ledger rows | raw refs for all 8 meeting manifests where present | inventoried-only | archive-ledger source-ref importer |
| Source registry bridge | 18 source rows; source-map has 14 local repos, 8 primary sources, 17 reservoir files, 16 outputs | bridge and reconciliation modules exist | smoke-tested | redacted source-map projection with accepts/rejects |
| X/Twit reservoir | 1,239 personal rows; 7,574 X archive rows | policy/reconcile modules exist | inventoried-only | X/Twit redacted manifest importer |
| RAG/retrieval | 12-source RAG manifest; 1 ready retrieval row | eligibility adapter exists | smoke-tested | retrieval manifest import with policy decisions |
| AI conversations | 8 assistant rows: 1 ready, 5 normalize, 2 `.47` blocked | metadata-only ingest exists | smoke-tested | local export manifest run; no raw chats |
| Notes/raw words | 1 manual Notes row; notes export file | raw-preservation/policy gates exist | smoke-tested | reviewed Notes summary/source-ref registry |
| Timeline/private records | 23 timeline files; 5 timeline rows | no direct timeline module | inventoried-only | timeline adapter if still wanted |
| Static timeline UI | 1 static page | no backend destination | obsolete/do-not-transfer | UI freeze remains |
| Catalog/inbox/labels/media | catalog 22, inbox 12, labels 11, summaries 4 | no importer beyond refs/policy | inventoried-only | catalog/media source-ref importer |
| Old Palimpsest brics | old registry 62 brics plus 6 candidates | current Suite registry only | obsolete/do-not-transfer | old rows may be lineage refs only |
| Tool configs | Gemini/Qwen/opencode configs | ignored `.local-runtime` only | transferred-local-only | human review before any tracked note |
| External/future lanes | Gmail, Drive, finance, `.47` rows | blocked by policy | blocked | human-gated export/import plan |

Palimpsest bottom line: Meeting Transcriber manifest metadata is transferred for all 8 local meetings. The other Palimpsest lanes are counted/indexed and routed to explicit import brics.

## Switchboard v2

| Lane | Old local data | New Suite v1 state | Status | What is left |
| --- | --- | --- | --- | --- |
| Pull-bundle/Git Gateway sync | old API has pull/git endpoints; old history has 0 bundles; smoke modeled 89 files | sync transaction, `no_downstream_write=true` | smoke-tested | local/.47 pull-package smoke after review |
| Account routing | scattered old evidence; old dashboard remotes differ | account contract and validation | smoke-tested | live preflight record before writes |
| Commit/push/PR lane | old direct action endpoints | validation-only commit lane and human gates | smoke-tested | future release transaction runner |
| Current bric registry | old registry 254 brics plus 2 candidates | new registry has 24 rows, 23 code-backed brics, 0 stale | transferred | none for current backend registry |
| Obsolete old bric rows | old registry rows, old markdown bric-style rows | no active truth destination | obsolete/do-not-transfer | lineage/reject only by lane |
| Task ledger rows | old task markdown 3,543 lines; 96 headings; 210 parseable rows | bridge exists | smoke-tested | approval-backfill policy/import |
| Route ownership | old API 70 endpoints; old node API 23 routes | 7 route ownership keys | smoke-tested | thin runtime API shim/UI compatibility |
| Agent-control state | old hooks 7 files / 2,588 lines | evidence-only state, `execution_enabled=false` | smoke-tested | read-only display endpoint only |
| Context packet/hooks | old hooks registry and runtime | reference-only context assembler | smoke-tested | human-gated hook/context bridge |
| Runtime config | old config/manifests: services 18, servers 4, envs 9, projects 14, workspaces 4 | ignored `.local-runtime` only | inventoried-only | redacted runtime manifest adapter |
| Remote/node actions | old deploy/restart/inspect endpoints; old server manifest includes `.47`, `.114`, `.253` | no active transfer | blocked | human-gated `.47` proof |
| Backend/UI compatibility | old backend/UI coupling | backend compatibility tests only | smoke-tested | UI planner/build after sign-off |
| Evidence cache | 12 old JSON files | counts/gates only | inventoried-only | evidence importer brics per lane |

Switchboard bottom line: v2 backend contracts are real. Old Switchboard runtime/data is not bulk migrated; `.47` remains later and human-gated.

## Agent Ops v1

| Lane | Old local data | New Suite v1 state | Status | What is left |
| --- | --- | --- | --- | --- |
| Current intake rows | 814 lines; 313 rows: 174 active, 136 done, 2 blocked, 1 superseded | work ledger/source registry/projection modules | inventoried-only | `agentops-v1-intake-row-bridge` |
| Historical archive/stale rows | 13,196-line archive; 138 stale mirror rows | source refs only | obsolete/do-not-transfer | archive ref index only |
| Canonical edit log | 24 JSONL rows | canonical editor/backend path exists | smoke-tested | `agentops-v1-canonical-log-import` |
| Tasks completed/projections | old completed/task evidence; 181 parsed entries in prior bridge | projection and bridge modules | blocked | approval-backfill policy |
| Approval/completion mechanics | old status text, no uniform independent approval | typed approval/completion contracts | transferred | old-data backfill still separate |
| MISTAKES/guardrails | 100 lines, 13 sections | complaint-pattern module exists | smoke-tested | `agentops-v1-mistakes-pattern-import` |
| Raw Pratik words | 80 `source-*` files; 30 plan-source md; 27 note-source html | raw-source-ref policy exists | smoke-tested | source-language ref index |
| Prior chat/session refs | archive/read-and-ingest/session refs | AI/source registry modules | inventoried-only | session-ref import with summaries |
| Old registry mirrors | old Agent Ops registry 365 stale brics; 97 manager mirror rows | new Switchboard registry only | obsolete/do-not-transfer | lineage refs only |
| Manager tasks/active lanes | suite 96, switchboard 70, agent_ops 66, website 38, palimpsest 26 | no bulk active truth | inventoried-only | lane classifier keep/simplify/defer/archive |
| Agent instructions/routing docs | 7 instruction docs | source records/guardrail extraction only | inventoried-only | instruction policy import |
| `.47` deployment evidence | only policy/gates, no allowed proof | later package/deploy proof | blocked | human-provided proof |

Agent Ops bottom line: new v1 mechanics are transferred. Old Agent Ops records are mostly old-manager evidence until classified and bridged.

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
