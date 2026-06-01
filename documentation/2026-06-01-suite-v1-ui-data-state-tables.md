# Suite v1 UI Data State Tables

Generated: 2026-06-01 IST

## Contract

- Repo: `Pratikreddy/suite`
- Branch: `suite-v1`
- Worktree: `/Users/p/Desktop/suite-v1-build`
- Audience: UI planning agent.
- Purpose: show how each sub-suite stores data now, what old data exists, what is imported, what is only indexed, and what is still not done.
- Status terms:
  - `imported`: new Suite v1 has usable records/metadata for this lane.
  - `safe-indexed`: new Suite v1 has path/hash/count/status refs only; raw payload is not imported.
  - `smoke-tested`: backend shape exists and tests prove the model, but old data is not fully imported.
  - `blocked`: policy, approval, `.47`, privacy, or missing importer blocks import.
  - `obsolete`: old rows are legacy evidence only and should not become active truth.

## Hard Truth For UI Planning

Full old-data import is **not done**.

The UI must not imply that all old Agent Ops, Palimpsest, or Switchboard data is already live in Suite v1. The UI should show lane status explicitly: imported, indexed, smoke-tested, blocked, obsolete.

Current import truth:

- Palimpsest: the two newest meetings are imported as metadata/source refs. Most other old Palimpsest data is safe-indexed only.
- Switchboard: the new v2 backend registry/control/Git contracts are active. Old Switchboard ledgers and old brics are not imported as truth.
- Agent Ops: the new v1 work/completion/approval/canonical mechanics are active. Old manager rows are safe-indexed and need classification/import policy.

## Palimpsest v1 Data State

| Main thing | Old data/source | New Suite v1 storage | Current state | What UI can display now | What is not done |
| --- | --- | --- | --- | --- | --- |
| Meeting metadata | 2 newest Desktop recordings processed through old meeting extractor | `SourceRecord`, `raw_source_ref`, reconciliation counts, `meeting_metadata.py`, backfill evidence JSON | imported | meeting cards with title/id/date, duration, transcript status, frame count, screenshot count, transcript char count, local raw ref, privacy/review status | reviewed summaries are still pending; raw media/transcript content is not in Suite |
| Remaining meeting library | 8 meeting folders total; 6 older folders not in Suite evidence | path/hash/count refs in local source index; P3-B08 adapter exists | safe-indexed | "available for import" list with local folder refs and blocked/raw-local badges | full sweep importer for all old meeting manifests |
| Raw archive and deletion ledgers | 4 archive rows and 4 deletion/archive rows | path/hash/count refs only | safe-indexed | archive policy/audit status, counts, local-only warning | archive-ledger importer and reviewed retention/deletion policy |
| Source registry/source map | 18 old source rows; source-map has local repos, primary sources, reservoir files, outputs | `palimpsest_bridge.py`, reconciliation wall, ref index | smoke-tested | source inventory with accepted/reject/pending buckets | persisted redacted projection of all 18 rows plus source-map accepts/rejects |
| X/Twit and personal reservoir | 1,239 personal reservoir rows; 7,574 X archive rows | path/hash/count refs only | safe-indexed | high-level corpus counts and "not imported" badge | redacted row manifest/importer; privacy review; summary/index strategy |
| RAG/retrieval | RAG manifest with 12 sources; one ready retrieval row | `palimpsest_rag_policy.py`, retrieval eligibility contract | smoke-tested | retrieval readiness status per source/ref if manifest is imported | old RAG manifest import; no chunks/vector/private text moved |
| AI conversations | 8 assistant rows: 1 ready, 5 normalize, 2 `.47` blocked | `ai_conversation_ingest.py`, source policy refs | smoke-tested | import queue by provider/status; blocked `.47` rows hidden or gated | local export manifest import and approved summaries; `.47` rows stay blocked |
| Notes/raw words | one old Notes row and notes-export file | `raw_preservation.py`, raw source ref policy | smoke-tested | private source lane with pending-review summary refs | reviewed note summaries and source-ref registry; no raw note text in UI context |
| Timeline/private records | 23 timeline files; 5 timeline rows | ref-index only; no dedicated timeline adapter | safe-indexed | timeline lane can show "5 records indexed, not migrated" | timeline adapter if the UI still needs timeline as a first-class view |
| Catalog/inbox/labels/media | catalog 22, inbox 12, labels 11, summaries 4 | ref-index only | safe-indexed | evidence lake counts, private/local badges | catalog/media source-ref importer and manual privacy review |
| Static old Palimpsest UI | one old static timeline HTML page | no new backend destination | obsolete | maybe link as legacy reference only | do not transfer as backend truth; UI is being rebuilt |

## Switchboard v2 Data State

| Main thing | Old data/source | New Suite v1 storage | Current state | What UI can display now | What is not done |
| --- | --- | --- | --- | --- | --- |
| Git Gateway transactions | old API had direct git/pull/push endpoints | transaction contract, sync lane, commit lane, human gates | smoke-tested | transaction intent/review screens with lane, operation, no-downstream-write, blocked reasons | real transaction runner remains future and human-gated |
| Pull-bundle sync | old pull-bundle history has 0 actual bundles; smoke modeled 89 files | `PullBundleSyncPackage`, `no_downstream_write=true` | smoke-tested | pull package review queue and "ready_for_review" states | live local/.47 pull-package proof after backend/UI review |
| Account routing | old account evidence scattered across Agent Ops and dashboard remotes | `accounts.py`, git-account contract | smoke-tested | preflight/account route panel showing owner/email/remote verification requirements | live preflight records before any write |
| Current bric registry | new Suite v1 registry has 24 rows, 23 code-backed brics, 0 stale | `switchboard/evidence/brick-registry.json`, registry v2 adapter | imported | Bric Board for current Suite v1 backend brics | none for current backend brics |
| Obsolete old brics | old Switchboard registry 254 brics plus candidates; old task markdown bric rows | lineage/reject only | obsolete | legacy evidence count and "do not import as truth" badge | only targeted lineage imports if reviewer approves |
| Task ledger bridge | old task markdown and completed JSON rows | `switchboard_bridge.py`, task ledger adapter | smoke-tested/blocked | migration candidate table with accepted/rejected/missing approval columns | approval-backfill policy for old done rows |
| Route ownership | old API 70 endpoints and node API 23 routes | 7 route ownership keys | smoke-tested | backend capability map by route family | thin runtime API shim and UI compatibility checks |
| Agent-control state | old hooks/control evidence and hooks folder | evidence-only state, execution disabled | smoke-tested | agent-control dashboard showing disabled execution and blocked autonomy actions | no executor; read-only display only |
| Context packets/hooks | old hook/context injection runtime | reference-only context assembler | smoke-tested | context packet preview with source refs, summaries, approvals, omissions | human-gated hook/context bridge; no raw prompt injection |
| Runtime config/manifests | services 18, servers 4, envs 9, projects 14, workspaces 4 | ignored `.local-runtime` plus safe ref index | safe-indexed/blocked | local runtime inventory with secret/redaction status | redacted runtime manifest adapter; `.47` proof |
| Remote/node deployment actions | old deploy/restart/inspect endpoints and server manifest | no active transfer; actions blocked | blocked | "not available until human-gated proof" state | `.47` deploy/package proof for Agent Ops + Switchboard |
| Backend/UI compatibility | old backend and UI were coupled | backend tests and UI-freeze docs | smoke-tested | API readiness/gaps panel | UI build and compatibility shim after planner review |

## Agent Ops v1 Data State

| Main thing | Old data/source | New Suite v1 storage | Current state | What UI can display now | What is not done |
| --- | --- | --- | --- | --- | --- |
| Work ledger mechanics | old manager statuses in `AGENT_OPS.md` | typed `WorkItem` contract and work ledger | imported for mechanics | create/read work items in new shape; show lifecycle states | old rows are not imported as work items yet |
| Completion and approval mechanics | old done text had no uniform independent approval proof | `CompletionEvent`, `ApprovalEvent`, generated projections | imported for mechanics | approval gate state, reviewer independence, G5 floors | old done rows need approval-backfill decision |
| Current manager rows | 814 lines; 313 rows: 174 active, 136 done, 2 blocked, 1 superseded | safe ref index only | safe-indexed | old manager backlog count and import queue | lane classifier and intake-row bridge |
| Historical archive/stale rows | 13,196-line archive; stale mirror rows | source refs only | obsolete/safe-indexed | legacy archive count, not active task list | archive ref index only; no active projection |
| Canonical edit log | 24 old JSONL canonical edit rows | canonical editor adapter and backend path validation | smoke-tested | canonical edit history/import queue | canonical-log import into typed work/edit refs |
| Tasks completed/projections | old completed/task evidence and parsed entries | projection generator and Switchboard bridge | smoke-tested/blocked | migration table showing missing completion/approval proof | approval-backfill policy |
| MISTAKES/guardrails | 100 lines, 13 mistake sections | complaint-pattern ingestion module | smoke-tested | guardrail candidates and source refs | mistakes-pattern importer with cleaned operational summaries |
| Raw Pratik words/source language | 80 `source-*` files; plan-source docs; note-source HTML | raw source ref policy | smoke-tested | private source refs and pending-review summaries | source-language ref index/import; no raw text by default |
| Prior chats/session refs | archived prompts/outputs/read-and-ingest/session JSONL paths | AI/source registry modules and context assembler | safe-indexed | session/source reference list for reviewers | session-ref import with summaries and privacy gates |
| Old bric registry mirrors | old Agent Ops registry 365 stale brics; manager mirror rows | current Switchboard registry only | obsolete | legacy bric count with obsolete badge | no wholesale import; lineage only |
| Manager lanes/tasks | suite 96, switchboard 70, agent_ops 66, website 38, palimpsest 26, others | no active bulk truth | safe-indexed | lane summary and classification queue | keep/simplify/defer/archive classifier |
| Agent instruction docs | AGENTS/CLAUDE/GEMINI/QWEN/tester/start/research docs | source records/guardrail extraction only | safe-indexed | durable rule candidates | instruction policy import; reject stale tool-specific rules |

## What Is Still Not Done

1. Full Palimpsest import is not done.
2. Full Switchboard old ledger import is not done.
3. Full Agent Ops old manager import is not done.
4. Old brics are not migrated as truth and should not be.
5. Old done rows do not become completed work until completion and approval proof is backfilled or explicitly rejected.
6. Raw media, transcript text, raw notes, raw chats, screenshots, envs, keys, and `.47` material are not imported into Git.
7. `.47` is not touched.
8. UI planner can start planning displays for the states above, but must show incomplete/import-pending states clearly.

## Next Import Brics For UI-Aware Data

| Priority | Bric | Purpose |
| --- | --- | --- |
| 1 | `suite-v1-p1-b02-agentops-intake-row-bridge` | classify/import active Agent Ops rows into typed WorkItems or rejects |
| 2 | `suite-v1-p4-b09-switchboard-approval-backfill-policy` | decide old done-row proof rules |
| 3 | `suite-v1-p3-b09-meeting-library-full-sweep` | index/import remaining meeting manifests |
| 4 | `suite-v1-p3-b10-palimpsest-source-map-projection` | persist redacted old source-map accepts/rejects |
| 5 | `suite-v1-p3-b11-x-twit-redacted-manifest-import` | make X/Twit reservoir visible without raw row dumps |
| 6 | `suite-v1-p3-b13-ai-conversation-local-export-import` | register local chat exports/sessions as private summaries/refs |
| 7 | `suite-v1-p1-b04-agentops-mistakes-pattern-import` | convert MISTAKES into cleaned guardrail records |
| 8 | `suite-v1-p4-b10-switchboard-runtime-manifest-redaction` | show local runtime config safely |
| 9 | `suite-v1-p4-b11-switchboard-ui-api-compatibility-shim` | provide UI-ready read endpoints/contracts |
