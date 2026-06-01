# Suite v1 Feature Tree Readiness

Generated: 2026-06-01 IST

## Rules

- Use Pratik's names first. Backend module names are evidence, not the product tree.
- UI planning can start only for rows marked `GO`.
- Rows marked `HOLD` need import/code/policy work before UI can present them as live.
- Old brics are not migrated as truth. They are obsolete evidence or lineage refs.
- Raw media, raw transcripts, raw notes, raw chats, envs, keys, and `.47` material stay out of Git.
- No more agents should be spawned in this clogged thread except a final verifier if explicitly needed.

## Palimpsest

| Feature | Sub / sub-sub features in Pratik words | Old data state | New Suite v1 state | UI | What is still left |
| --- | --- | --- | --- | --- | --- |
| Palimpsest Timeline | On This Day, date keys, dated records, source filters, private timeline records | old `timeline/` has 5 records and working local timeline code | safe-indexed only in Suite v1; no dedicated v1 timeline adapter | HOLD for live timeline; GO for "5 indexed records" | build/import timeline-record adapter and decide whether Timeline remains first-class Palimpsest UI |
| Palimpsest Project Tree | Project Tree, Project re-tool, project catalog, canonical project map, project screenshots/summaries | old catalog has `projects.md`, `project-canonical-map.md`, project summaries, screenshots | safe-indexed through source-map refs; no v1 Project Tree adapter | HOLD | define Project Tree shape shared with Switchboard, then import project catalog as refs/records |
| Palimpsest X Scraper | X Scraper, Twitter scraper, twit, X archive, personal reservoir | old X/personal reservoir has 7,574 X rows and 1,239 personal rows | safe-indexed only; no row-level import | HOLD for rows; GO for corpus counts | build redacted X/Twit manifest importer with privacy/data-health status |
| Palimpsest Meeting Transcriber | compression, audio, frames, screenshots, transcript, breakdown, raw archive, cleanup | old meeting library has 8 manifests; raw archives stay local | imported as metadata refs for all 8 manifests; 8 records, 0 rejects, no raw payload | GO for metadata cards; HOLD for raw transcript/media viewer | reviewed summaries and optional UI-safe transcript snippets later |
| Palimpsest Lineage / Privacy / Data Health | lineage, privacy, freshness, stale/old, relevant, confidence, source-of-truth, missing-source, duplicate | old labels include 6 exposure tags plus source/text/media tags; CEO wanted 3-ish labels | policy/ref/reconciliation code exists; exact label taxonomy not finalized | GO for provisional badges; HOLD for final taxonomy | confirm canonical 3 labels and map old exposure tags |
| Palimpsest RAG | private retrieval, filtered summaries, source refs, no raw chunk dumps | old RAG manifest has 12 sources; chunks/text stay local | eligibility adapter exists; manifest safe-indexed | HOLD | import old RAG manifest and produce approved summary/ref rows |
| Palimpsest AI Chat Ingest | GPT/OpenAI, Claude, web exports, local sessions, app exports, provider lanes | old plan reports GPT/OpenAI 17,739 and Claude 4,949 ingested in v0; current local refs safe-indexed | ingest code exists; no full raw export import into Suite v1 | HOLD | import provider manifests with summaries/refs; keep raw chats local |

## Switchboard

| Feature | Sub / sub-sub features in Pratik words | Old data state | New Suite v1 state | UI | What is still left |
| --- | --- | --- | --- | --- | --- |
| Switchboard Pull Bundles | bundle creation, checksums, diffs, exposure/leak findings, backup bridge | old API/code exists; old pull history has no active bundle rows | sync package model exists with `no_downstream_write=true` | GO for review queue shape; HOLD for live history | run a real local pull-package proof after review |
| Switchboard Project Trees | per-project trees, services, workspaces, servers, project manifests | old manifests have services, servers, projects, workspaces, envs | safe-indexed only; no v2 Project Trees adapter | HOLD | redacted runtime/project-tree manifest adapter |
| Switchboard Brickboard | Bric Board, bric registry, current brics, evidence, done/green/stale | old brics are obsolete; old registry should not become truth | current Suite v1 registry is imported: 24 rows, 23 code-backed, 0 stale | GO | old bric rows stay lineage/reject only |
| Switchboard Hooks Record | human record, agent side record, prompt dump tagging, session records, hook history | old hooks registry and hook files exist locally | safe-indexed/context-shape only | HOLD | hook-record importer that separates human vs agent lanes |
| Switchboard Hooks Ingest | inject context, RAG summaries, source refs, GPT/Claude/Codex session refs | old hook runtime exists; old prompt/context records are not imported | context assembler exists; no live hook ingest | HOLD | human-gated hook/context bridge; no raw prompt injection |
| Switchboard Canonical Editor | one editor, inspect, validate, dry-run, apply, timestamps, generated projections | old tool existed in Agent Ops; old edit log safe-indexed | v1 canonical edit path exists and tests pass | GO for new edits; HOLD for old log migration | import old canonical edit log as refs/work items |
| Switchboard Git backbone | account routing, pull vs push split, no pull-push back-to-back, commit/PR gates | old Switchboard had direct git endpoints and mixed remotes | v1 Git Gateway contracts exist and tests pass | GO as backbone/status, not standalone product app | real transaction runner remains human-gated |

## Agent Ops

| Feature | Sub / sub-sub features in Pratik words | Old data state | New Suite v1 state | UI | What is still left |
| --- | --- | --- | --- | --- | --- |
| Agent Ops agentops.md | active manager ledger, task list, completed list, raw Pratik words, timestamps | old `AGENT_OPS.md` has 313 current rows; old archives are huge/stale | safe-indexed only; v1 work ledger mechanics exist | HOLD for old rows; GO for import queue | classify rows into keep/simplify/defer/archive, then import active rows |
| Agent Ops research.md | compact research index, backend research packets, source refs | old `research.md` plan exists; packets live in archives | safe-indexed only | HOLD | import research rows as source refs/summaries |
| Agent Ops mistakes.md | mistakes ledger, guardrails, top relevant mistakes, operational rules | old `MISTAKES.md` exists and is canonical v0 | safe-indexed; complaint-pattern code exists | HOLD | import cleaned mistake patterns with raw words by ref |
| Agent Ops insultbench.md | bad prompts, abuse/slop quality lane, skill-security lane, keyword IDs, bucket IDs | old plan exists; no real dataset imported | not built as Suite v1 data | HOLD | CEO notes, scoring labels, importer, optional scanner decision |
| Agent Ops Canonical Editor | same shared editor reused in Agent Ops; no second editor | old canonical edit log has 24 rows | new edit mechanics exist; old log safe-indexed | GO for new edits; HOLD for old log | canonical-log importer |
| Agent Ops Talk to Agent | agents name themselves, route to Claude for UI/planning, no code from planner | old plan exists; this thread's subagent UI is clogged | no v1 router; agent-control state is evidence-only | HOLD | do not build until subagent lifecycle is clean and auditable |
| Agent Ops Talk to Chrome | Chrome plugin, GPT Pro via browser, existing conversation reuse, connector proof | old plan exists; no proof run in Suite v1 | not imported; no Chrome run | HOLD | deliberate Chrome proof run later, then record as research route |
| Agent Ops Agent names + timestamps | agent self-name, timestamps, canonical records, generated ids | old workflow mostly agent/manager-driven | v1 typed records have timestamps; no full historical import | GO for new records; HOLD for history | import historical agent/name/timestamp refs if needed |
| Agent Ops start.md | lightweight pointer, not the main truth | old plan says `AGENT_OPS.md` remains canonical | not a Suite v1 live feature | HOLD/low | leave pointer-only unless CEO renames main file |

## Finish Now / Hold

| Result | Features |
| --- | --- |
| Finished now | Palimpsest / Meeting Transcriber full manifest metadata sweep |
| GO for UI planning now | Palimpsest meeting metadata cards; Switchboard Brickboard; Switchboard Canonical Editor; Switchboard Git backbone/status; Agent Ops new typed work/approval mechanics |
| GO only as counts/import queues | Palimpsest Timeline, X Scraper, AI Chat Ingest; Agent Ops agentops.md, research.md, mistakes.md; Switchboard Project Trees and Hooks |
| HOLD for live UI | Project Tree adapters, X/Twit rows, RAG manifest, AI chat content, Hooks Record, Hooks Ingest, old Agent Ops rows, Insultbench, Talk to Agent, Talk to Chrome |
| Later human-gated | `.47`, remote deploy proof, Chrome/GPT Pro proof, final Lineage / Privacy / Data Health labels |
