# Suite v1 UI Data State Tables

Generated: 2026-06-01 IST

## Contract

- Repo: `Pratikreddy/suite`
- Branch: `suite-v1`
- Worktree: `/Users/p/Desktop/suite-v1-build`
- Audience: UI planning agent.
- Purpose: show how each sub-suite stores data now, what old data exists, what is imported, what is only indexed, and what is still not done.
- Pratik-name-first feature tree lives in `sysdocs/documentation/2026-06-01-suite-v1-feature-tree-readiness.md`; use that file as the UI planner's primary product map.
- Status terms:
  - `imported`: new Suite v1 has usable records/metadata for this lane.
  - `GO_WITH_HOLDS`: UI can show the named metadata/ref/count fields, but raw payloads/live proof/promoted truth remain blocked.
  - `safe-indexed`: new Suite v1 has path/hash/count/status refs only; raw payload is not imported.
  - `smoke-tested`: backend shape exists and tests prove the model, but old data is not fully imported.
  - `blocked`: policy, approval, `.47`, privacy, or missing importer blocks import.
  - `obsolete`: old rows are legacy evidence only and should not become active truth.

## Hard Truth For UI Planning

Full old-data import is **not done**. Local metadata import is now broad enough for UI planning, but it is mostly `GO_WITH_HOLDS`, not full live truth.

The UI must not imply that all old Agent Ops, Palimpsest, or Switchboard data is already live in Suite v1. The UI should show lane status explicitly: imported, indexed, smoke-tested, blocked, obsolete.

Brickboard active items are only `switchboard/switchboard/evidence/brick-registry.json.bricks` from Suite v1. Project Trees, runtime inventory, old registries, and import candidates render outside Brickboard as HOLD/lineage metadata unless promoted by a Suite v1 bric.

Current import truth:

- Palimpsest: all 8 local meeting manifests are imported as metadata/source refs; X, RAG/AI Chat, Timeline/Project Tree, and Lineage/Privacy/Data Health now have metadata/count/ref imports with raw payload HOLDs.
- Switchboard: the new v2 backend registry/control/Git contracts are active; Project Trees, Hooks, and Pull Bundles have redacted metadata/dry-run imports with `.47`, raw/session, and real bundle history HOLDs.
- Agent Ops: the new v1 work/completion/approval/canonical mechanics are active; manager files, canonical/editor, agent, Chrome, and timestamp lanes have source-ref/count imports with raw/proof HOLDs.

## Palimpsest v1 Data State

| Main thing | Old data/source | New Suite v1 storage | Current state | What UI can display now | What is not done |
| --- | --- | --- | --- | --- | --- |
| Meeting metadata | 8 local meeting manifests across current and legacy completed meeting runs | `SourceRecord`, `raw_source_ref`, reconciliation counts, `meeting_metadata.py`, backfill evidence JSON, full-sweep JSON | GO_WITH_HOLDS / metadata imported | meeting cards with title/id/date, status counts, artifact counts, local raw refs, privacy/review status | reviewed summaries are still pending; raw media/transcript/screenshot/frame/breakdown content is not in Suite |
| Raw archive and deletion ledgers | 4 archive rows and 4 deletion/archive rows | path/hash/count refs only | safe-indexed | archive policy/audit status, counts, local-only warning | archive-ledger importer and reviewed retention/deletion policy |
| Source registry/source map | 18 old source rows; source-map has local repos, primary sources, reservoir files, outputs | `palimpsest_bridge.py`, reconciliation wall, ref index | smoke-tested | source inventory with accepted/reject/pending buckets | persisted redacted projection of all 18 rows plus source-map accepts/rejects |
| X/Twit and personal reservoir | 1,239 personal reservoir rows; 7,574 X archive rows | path/hash/count refs only | GO_WITH_HOLDS / counts+refs imported | source status, latest run, 1,239 thread/post count, 5,878 comment count, coverage, hashes, privacy badges | raw row display, handles, URLs, screenshots, prompt/RAG use |
| RAG/retrieval | RAG manifest with 12 sources; private retrieval output refs | `palimpsest_rag_policy.py`, retrieval eligibility contract, ref-only manifest counts | GO_WITH_HOLDS / ref-only counts imported | provider/source/ref/count readiness; private output row counts | raw chunks, embeddings, vector payloads, private text |
| AI conversations | GPT/OpenAI and Claude provider manifests | `ai_conversation_ingest.py`, source policy refs, provider manifest refs | GO_WITH_HOLDS / provider/count refs imported | 2 providers, 22,688 ref-only ingested records, 5,227 discovered files, timestamp coverage | raw chats/messages/session payloads and `.47` exports |
| Notes/raw words | one old Notes row and notes-export file | `raw_preservation.py`, raw source ref policy | smoke-tested | private source lane with pending-review summary refs | reviewed note summaries and source-ref registry; no raw note text in UI context |
| Timeline/private records | 23 timeline files; 5 timeline rows | source/status/hash/count refs | GO_WITH_HOLDS / metadata imported | 5 timeline rows indexed, source-state counts, allowlist counts, local/private badges | live promoted records/contracts and private row text |
| Catalog/inbox/labels/media | catalog 22, inbox 12, labels 11, summaries 4 | lineage/privacy/data-health counts and refs | GO_WITH_HOLDS / provisional counts imported | provisional privacy/exposure/status/confidence counts, 45 catalog/label/inbox files, 1,304 media candidates counted | final taxonomy, media display, old-label promotion |
| Static old Palimpsest UI | one old static timeline HTML page | no new backend destination | obsolete | maybe link as legacy reference only | do not transfer as backend truth; UI is being rebuilt |

## Switchboard v2 Data State

| Main thing | Old data/source | New Suite v1 storage | Current state | What UI can display now | What is not done |
| --- | --- | --- | --- | --- | --- |
| Git Gateway transactions | old API had direct git/pull/push endpoints | transaction contract, sync lane, commit lane, human gates | smoke-tested | transaction intent/review screens with lane, operation, no-downstream-write, blocked reasons | real transaction runner remains future and human-gated |
| Pull-bundle sync | old pull-bundle history has 0 actual bundles; dry-run evidence has 2 blocked runs | `PullBundleSyncPackage`, `no_downstream_write=true`, dry-run metadata refs | GO_WITH_HOLDS / lane shape imported | pull package lane shape, dry-run status, 0 real old bundles, blocked-run metadata | real bundle history, exposure details, live local/.47 pull proof |
| Account routing | old account evidence scattered across Agent Ops and dashboard remotes | `accounts.py`, git-account contract | smoke-tested | preflight/account route panel showing owner/email/remote verification requirements | live preflight records before any write |
| Current bric registry | new Suite v1 registry has 32 rows, 31 code-backed brics, 1 branch event, 0 stale, 0 candidates | `switchboard/evidence/brick-registry.json`, registry v2 adapter | imported | Bric Board for current Suite v1 backend brics only | none for current backend brics |
| Obsolete old brics | old Switchboard registry 254 brics plus candidates; old task markdown bric rows | lineage/reject only | obsolete | legacy evidence count and "do not import as truth" badge | only targeted lineage imports if reviewer approves |
| Task ledger bridge | old task markdown and completed JSON rows | `switchboard_bridge.py`, task ledger adapter | smoke-tested/blocked | migration candidate table with accepted/rejected/missing approval columns | approval-backfill policy for old done rows |
| Route ownership | old API 70 endpoints and node API 23 routes | 7 route ownership keys | smoke-tested | backend capability map by route family | thin runtime API shim and UI compatibility checks |
| Agent-control state | old hooks/control evidence and hooks folder | evidence-only state, execution disabled | smoke-tested | agent-control dashboard showing disabled execution and blocked autonomy actions | no executor; read-only display only |
| Context packets/hooks | old hook/context injection runtime | reference-only context assembler plus safe metadata import | GO_WITH_HOLDS / safe metadata imported | hook counts, context packet counts, contract names, source refs, disabled/raw HOLD status | human-gated hook/context bridge; no raw prompt/session/live ingest |
| Runtime config/manifests | services 18, servers 4, envs 9, projects 14, workspaces 4 | compressed Project Trees summary manifest | GO_WITH_HOLDS / redacted local metadata imported | 4 workspaces, 18 services, 4 servers, 14 projects, 9 environments, section digests, gate counts | raw env/secret/host/user/command values and `.47` proof |
| Remote/node deployment actions | old sysdocs/deploy/restart/inspect endpoints and server manifest | no active transfer; actions blocked | blocked | "not available until human-gated proof" state | `.47` sysdocs/deploy/package proof for Agent Ops + Switchboard |
| Backend/UI compatibility | old backend and UI were coupled | backend tests and UI-freeze docs | smoke-tested | API readiness/gaps panel | UI build and compatibility shim after planner review |

## Agent Ops v1 Data State

| Main thing | Old data/source | New Suite v1 storage | Current state | What UI can display now | What is not done |
| --- | --- | --- | --- | --- | --- |
| Work ledger mechanics | old manager statuses in `AGENT_OPS.md` | typed `WorkItem` contract and work ledger | imported for mechanics | create/read work items in new shape; show lifecycle states | old rows are not imported as work items yet |
| Completion and approval mechanics | old done text had no uniform independent approval proof | `CompletionEvent`, `ApprovalEvent`, generated projections | imported for mechanics | approval gate state, reviewer independence, G5 floors | old done rows need approval-backfill decision |
| Current manager rows | 815 lines; 314 rows: 174 active, 137 done, 2 blocked, 1 superseded | source refs, hashes, status counts only | GO_WITH_HOLDS / source refs and counts imported | old manager backlog counts, status counts, source-ref queue | row bodies, raw Pratik words, active-truth promotion |
| Historical archive/stale rows | 13,196-line archive; stale mirror rows | source refs only | obsolete/safe-indexed | legacy archive count, not active task list | archive ref index only; no active projection |
| Canonical edit log | 24 old JSONL canonical edit rows | canonical editor adapter and backend path validation plus count refs | GO_WITH_HOLDS / metadata imported | 24 rows, 42 targets, kind/status counts, source refs | JSONL payload promotion into typed records |
| Tasks completed/projections | old completed/task evidence and parsed entries | projection generator and Switchboard bridge | smoke-tested/blocked | migration table showing missing completion/approval proof | approval-backfill policy |
| MISTAKES/guardrails | 100 lines, 13 mistake sections | complaint-pattern ingestion module plus count refs | GO_WITH_HOLDS / source refs and counts imported | 13 mistake entries, correction bullet count, source refs | ledger text duplication and cleaned pattern promotion |
| Raw Pratik words/source language | 80 `source-*` files; plan-source docs; note-source HTML | raw source ref policy | smoke-tested | private source refs and pending-review summaries | source-language ref index/import; no raw text by default |
| Prior chats/session refs | archived prompts/outputs/read-and-ingest/session JSONL paths | AI/source registry modules and context assembler | GO_WITH_HOLDS / source refs and counts only | source refs/counts for reviewer queues | raw session text, Chrome/GPT payloads, cookies/tokens/envs |
| Old bric registry mirrors | old Agent Ops registry 365 stale brics; manager mirror rows | current Switchboard registry only | obsolete | legacy bric count with obsolete badge | no wholesale import; lineage only |
| Manager lanes/tasks | suite 96, switchboard 70, agent_ops 66, website 38, palimpsest 26, others | no active bulk truth | safe-indexed | lane summary and classification queue | keep/simplify/defer/archive classifier |
| Agent instruction docs | AGENTS/CLAUDE/GEMINI/QWEN/tester/start/research docs | source records/guardrail extraction only | GO_WITH_HOLDS / source refs and counts | durable rule candidates and start.md pointer status | stale tool-specific rule promotion |

## What Is Still Not Done

1. Full Palimpsest import is not done.
2. Full Switchboard old ledger import is not done.
3. Full Agent Ops old manager import is not done.
4. Old brics are not migrated as truth and should not be.
5. Old done rows do not become completed work until completion and approval proof is backfilled or explicitly rejected.
6. Raw media, transcript text, raw notes, raw chats, screenshots, envs, keys, and `.47` material are not imported into Git.
7. `.47` is not touched.
8. UI planner can start planning `GO_WITH_HOLDS` displays for metadata/ref/count states, but must show incomplete/import-pending states clearly.

## Next Import Brics For UI-Aware Data

| Priority | Bric | Purpose |
| --- | --- | --- |
| 1 | `suite-v1-p1-b02-agentops-intake-row-bridge` | classify/import active Agent Ops rows into typed WorkItems or rejects |
| 2 | `suite-v1-p4-b09-switchboard-approval-backfill-policy` | decide old done-row proof rules |
| 3 | `suite-v1-p3-b10-palimpsest-source-map-projection` | persist redacted old source-map accepts/rejects |
| 4 | `suite-v1-p3-b11-x-twit-redacted-manifest-import` | make X/Twit reservoir visible without raw row dumps |
| 5 | `suite-v1-p3-b13-ai-conversation-local-export-import` | register local chat exports/sessions as private summaries/refs |
| 6 | `suite-v1-p1-b04-agentops-mistakes-pattern-import` | convert MISTAKES into cleaned guardrail records |
| 7 | `suite-v1-p4-b10-switchboard-runtime-manifest-redaction` | show local runtime config safely |
| 8 | `suite-v1-p4-b11-switchboard-ui-api-compatibility-shim` | provide UI-ready read endpoints/contracts |
