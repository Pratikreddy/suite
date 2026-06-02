# Suite v1 Feature Tree Readiness

Generated: 2026-06-01 IST

## Rules

- Use Pratik's names first. Backend module names are evidence, not the product tree.
- UI planning can start for rows marked `GO` or `GO_WITH_HOLDS`, but held payloads must stay visibly gated.
- Rows marked `HOLD` need import/code/policy work before UI can present them as live.
- Old brics are not migrated as truth. They are obsolete evidence or lineage refs.
- Brickboard active items are only `switchboard/switchboard/evidence/brick-registry.json.bricks` from Suite v1. Project Trees, runtime inventory, old registries, and import candidates render outside Brickboard as HOLD/lineage metadata unless promoted by a Suite v1 bric.
- Raw media, raw transcripts, raw notes, raw chats, envs, keys, and `.47` material stay out of Git.
- No more agents should be spawned in this clogged thread except a final verifier if explicitly needed.

## Palimpsest

| Feature | Sub / sub-sub features in Pratik words | Old data state | New Suite v1 state | UI | What is still left |
| --- | --- | --- | --- | --- | --- |
| Palimpsest Timeline | On This Day, date keys, dated records, source filters, private timeline records | old `timeline/` has 5 records and working local timeline code | metadata imported: 5 timeline rows, source/status refs, hashes, no private row text | GO_WITH_HOLDS for source/ref/count views | live promoted records/contracts remain HOLD |
| Palimpsest Project Tree | Project Tree, Project re-tool, project catalog, canonical project map, project screenshots/summaries | old catalog has `projects.md`, `project-canonical-map.md`, project summaries, screenshots | metadata imported: 15 catalog rows, 7 canonical-map rows, 4 summaries, source-map counts | GO_WITH_HOLDS for source/ref/count views | live promoted Project Tree records/contracts remain HOLD |
| Palimpsest X Scraper | X Scraper, Twitter scraper, twit, X archive, personal reservoir | old X/personal reservoir has 7,574 X rows and 1,239 personal rows | counts+refs imported: 1,239 threads/posts, 5,878 comments, hashes and coverage only | GO_WITH_HOLDS for counts+refs | raw row display, handles, URLs, screenshots, prompt/RAG use remain HOLD |
| Palimpsest Meeting Transcriber | compression, audio, frames, screenshots, transcript, breakdown, raw archive, cleanup | old meeting library has 8 manifests; raw archives stay local | imported as metadata refs for all 8 manifests; 8 records, 0 rejects, no raw payload | GO_WITH_HOLDS for metadata cards | raw media, transcripts, screenshots, frames, breakdown payloads, and reviewed summaries remain HOLD |
| Palimpsest Lineage / Privacy / Data Health | lineage, privacy, freshness, stale/old, relevant, confidence, source-of-truth, missing-source, duplicate | old labels include 6 exposure tags plus source/text/media tags; CEO wanted 3-ish labels | provisional counts imported: 18 source-state refs, privacy/exposure/status/confidence counts, 45 catalog/label/inbox files counted | GO_WITH_HOLDS for provisional/ref counts | final taxonomy and old-label promotion remain HOLD |
| Palimpsest RAG | private retrieval, filtered summaries, source refs, no raw chunk dumps | old RAG manifest has 12 sources; chunks/text stay local | metadata refs imported: 12-source manifest, private output row counts, no chunks/text | GO_WITH_HOLDS for ref-only/provider/count views | raw chunks, embeddings, private text, prompt context remain HOLD |
| Palimpsest AI Chat Ingest | GPT/OpenAI, Claude, web exports, local sessions, app exports, provider lanes | old plan reports GPT/OpenAI 17,739 and Claude 4,949 ingested in v0; current local refs safe-indexed | provider manifest refs imported: 2 providers, 22,688 ingested records ref-only, 5,227 files discovered | GO_WITH_HOLDS for provider/count/source-ref views | raw chats/messages/session payloads and `.47` exports remain HOLD |

## Switchboard

| Feature | Sub / sub-sub features in Pratik words | Old data state | New Suite v1 state | UI | What is still left |
| --- | --- | --- | --- | --- | --- |
| Switchboard Pull Bundles | bundle creation, checksums, diffs, exposure/leak findings, backup bridge | old API/code exists; old pull history has no active bundle rows | metadata imported: old history has 0 real bundles; dry-run lane shape has 2 blocked runs, 136 files/run, 115 unresolved exposure findings/run | GO_WITH_HOLDS for lane shape and dry-run metadata | real bundle history remains HOLD because old history has 0 real bundles |
| Switchboard Project Trees | per-project trees, services, workspaces, servers, project manifests | old manifests have services, servers, projects, workspaces, envs | redacted local metadata imported: 4 workspaces, 18 services, 4 servers, 14 projects, 9 environments; summary manifest only | GO_WITH_HOLDS for redacted local metadata | `.47`, live remote verification, env/host/user/command bodies remain HOLD |
| Switchboard Brickboard | Bric Board, bric registry, current brics, evidence, done/green/stale | old brics are obsolete; old registry should not become truth | current Suite v1 registry is imported: 32 rows, 31 code-backed, 1 branch event, 0 stale, 0 candidates | GO | old bric rows stay lineage/reject only |
| Switchboard Hooks Record | human record, agent side record, prompt dump tagging, session records, hook history | old hooks registry and hook files exist locally | safe metadata imported: hook counts, event counts, prompt-label counts, refs/hashes only | GO_WITH_HOLDS for safe metadata | raw prompts/session payloads/live ingest remain HOLD |
| Switchboard Hooks Ingest | inject context, RAG summaries, source refs, GPT/Claude/Codex session refs | old hook runtime exists; old prompt/context records are not imported | safe metadata imported: hook contract names/counts, booleans, source refs; no prompt bodies | GO_WITH_HOLDS for safe metadata | raw/session/live ingest and prompt injection remain HOLD |
| Switchboard Canonical Editor | one editor, inspect, validate, dry-run, apply, timestamps, generated projections | old tool existed in Agent Ops; old edit log safe-indexed | v1 canonical edit path exists and tests pass | GO for new edits; HOLD for old log migration | import old canonical edit log as refs/work items |
| Switchboard Git backbone | account routing, pull vs push split, no pull-push back-to-back, commit/PR gates | old Switchboard had direct git endpoints and mixed remotes | v1 Git Gateway contracts exist and tests pass | GO as backbone/status, not standalone product app | real transaction runner remains human-gated |

## Agent Ops

| Feature | Sub / sub-sub features in Pratik words | Old data state | New Suite v1 state | UI | What is still left |
| --- | --- | --- | --- | --- | --- |
| Agent Ops agentops.md | active manager ledger, task list, completed list, raw Pratik words, timestamps | old `AGENT_OPS.md` has 314 counted rows; old archives are huge/stale | metadata imported: source refs, counts, status counts; old row bodies not imported | GO_WITH_HOLDS for source refs/counts | old rows/raw Pratik words remain HOLD |
| Agent Ops research.md | compact research index, backend research packets, source refs | old `research.md` plan exists; packets live in archives | metadata imported: 5 research index rows, refs/hashes only | GO_WITH_HOLDS for source refs/counts | archive packet bodies remain HOLD |
| Agent Ops mistakes.md | mistakes ledger, guardrails, top relevant mistakes, operational rules | old `MISTAKES.md` exists and is canonical v0 | metadata imported: 13 mistake entries counted, refs/hashes only | GO_WITH_HOLDS for source refs/counts | ledger text duplication and cleaned pattern promotion remain HOLD |
| Agent Ops insultbench.md | bad prompts, abuse/slop quality lane, skill-security lane, keyword IDs, bucket IDs | old plan exists; no real dataset imported | not built as Suite v1 data | HOLD | CEO notes, scoring labels, importer, optional scanner decision |
| Agent Ops Canonical Editor | same shared editor reused in Agent Ops; no second editor | old canonical edit log has 24 rows | metadata imported: 24 JSONL rows, 42 targets, refs/hashes only | GO_WITH_HOLDS for source refs/counts | old log payload migration remains HOLD |
| Agent Ops Talk to Agent | agents name themselves, route to Claude for UI/planning, no code from planner | old plan exists; this thread's subagent UI is clogged | metadata imported for plan refs only; 0 live round trips proven | GO_WITH_HOLDS for source refs/counts | agent round-trip proof remains HOLD |
| Agent Ops Talk to Chrome | Chrome plugin, GPT Pro via browser, existing conversation reuse, connector proof | old plan exists; no proof run in Suite v1 | metadata imported for plan refs only; 0 Chrome proof runs | GO_WITH_HOLDS for source refs/counts | Chrome proof and GPT-Pro reuse remain HOLD |
| Agent Ops Agent names + timestamps | agent self-name, timestamps, canonical records, generated ids | old workflow mostly agent/manager-driven | metadata imported: 24 timestamped canonical-log rows, 6 owner labels, 6 approval-agent labels | GO_WITH_HOLDS for source refs/counts | full history remains HOLD |
| Agent Ops start.md | lightweight pointer, not the main truth | old plan says `AGENT_OPS.md` remains canonical | not a Suite v1 live feature | HOLD/low | leave pointer-only unless CEO renames main file |

## Finish Now / Hold

| Result | Features |
| --- | --- |
| Finished now | Local metadata imports for Meeting Transcriber, X Scraper counts, RAG/AI Chat provider refs, Timeline/Project Tree refs, Lineage/Privacy/Data Health counts, Switchboard Project Trees/Hooks/Pull Bundles metadata, and Agent Ops manager/canonical/agent/chrome refs |
| GO_WITH_HOLDS for UI planning now | Palimpsest metadata/ref/count views; Switchboard redacted metadata and dry-run views; Agent Ops source-ref/count views; Switchboard Brickboard current registry; shared editor mechanics |
| GO only as counts/import queues | Any lane whose raw content, live remote proof, promoted records, final taxonomy, Chrome proof, or agent round-trip is still held |
| HOLD for live UI | Project Tree adapters, X/Twit rows, RAG manifest, AI chat content, Hooks Record, Hooks Ingest, old Agent Ops rows, Insultbench, Talk to Agent, Talk to Chrome |
| Later human-gated | `.47`, remote deploy proof, Chrome/GPT Pro proof, final Lineage / Privacy / Data Health labels |
