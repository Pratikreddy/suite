# Suite v1 Local Import Rollup

Generated: 2026-06-01 IST

## Contract

- Scope: UI-planner truth state from local import files only.
- Status rule: `GO_WITH_HOLDS` means metadata/ref/count UI is allowed; raw payloads, live remote proof, promoted records, and final policy decisions remain held.
- Git policy: no raw notes, chats, tweets, transcripts, media, session payloads, envs, keys, cookies, tokens, or `.47` remote material are imported here.
- Brickboard active items are only current Suite v1 rows from `switchboard/switchboard/evidence/brick-registry.json.bricks`. Old registries, Project Trees, runtime inventory, and import candidates stay outside Brickboard unless promoted by a Suite v1 bric.

## Feature Rollup

| Pratik feature name | Import file | UI state | Counts now usable for UI planning | Remaining HOLD |
| --- | --- | --- | --- | --- |
| Palimpsest Meeting Transcriber | `2026-06-01-suite-v1-meeting-library-full-sweep.json` | GO_WITH_HOLDS | 8 meeting records; 0 rejects; statuses: 6 `transcript_complete_whisper_fallback`, 2 `legacy_import_complete_raw_deleted`; 8 media refs omitted | raw media/audio/screenshots/frames/transcripts/breakdowns; reviewed summaries |
| Palimpsest X Scraper | `imports/2026-06-01-palimpsest-x-scraper-import.json` | GO_WITH_HOLDS | 1 metadata bundle; 1,239 threads/posts; 5,878 comments; 1,240 thread chunks counted; 0 parse errors; latest post `2026-05-29T11:26:20.000Z` | raw rows, handles, URLs, screenshots, cookies/session data, prompt/RAG use |
| Palimpsest RAG | `imports/2026-06-01-palimpsest-rag-ai-chat-import.json` | GO_WITH_HOLDS | 12-source RAG manifest; 22,688 private timeline rows ref-only; 22,688 retrieval chunk rows ref-only | raw chunks, embeddings, vector DB payloads, private text |
| Palimpsest AI Chat Ingest | `imports/2026-06-01-palimpsest-rag-ai-chat-import.json` | GO_WITH_HOLDS | 2 providers; 5,227 discovered files; 443 parsed; 4,784 rejected; 22,688 ingested records ref-only | raw chats/messages/session JSONL payloads; `.47` GPT/Claude exports |
| Palimpsest Timeline | `imports/2026-06-01-palimpsest-timeline-project-tree-import.json` | GO_WITH_HOLDS | 5 timeline rows; 18 source-state sources; 4 enabled allowlist sources; 9 Switchboard timeline-related items | private row text; live promoted timeline records/contracts |
| Palimpsest Project Tree | `imports/2026-06-01-palimpsest-timeline-project-tree-import.json` | GO_WITH_HOLDS | 15 project catalog rows; 7 canonical-map rows; 4 summaries; 14 local git repos; 16 outputs; 17 reservoir files | live promoted Project Tree records/contracts |
| Palimpsest Lineage / Privacy / Data Health | `imports/2026-06-01-palimpsest-lineage-privacy-health-import.json` | GO_WITH_HOLDS | 18 source-state refs; 12 metadata sources accepted; 5 rejected/blocked; 1 pending; 45 catalog/label/inbox files; 1,304 media candidates counted | final taxonomy, old-label promotion, media/private source display |
| Switchboard Project Trees | `imports/2026-06-01-switchboard-project-trees-import.json` | GO_WITH_HOLDS | 4 workspaces; 18 services; 4 servers; 14 projects; 9 environments/deployments; 11 manager roots; 88 scope updates; section digests preserved | `.47` and live remote proof; env/secret/host/user/command/log payloads |
| Switchboard Hooks Record | `imports/2026-06-01-switchboard-hooks-brickboard-import.json` | GO_WITH_HOLDS | 5 registered hook brics; 5 dashboard hooks; 4 Agent Ops mirror hooks; 5,045 timeline events; 109 context packets; prompt label counts imported | raw prompt text and session payloads |
| Switchboard Hooks Ingest | `imports/2026-06-01-switchboard-hooks-brickboard-import.json` | GO_WITH_HOLDS | 5 hook contract names; 4 budget tiers; direct hook/CLI prompt/CLI fallback/Desktop hook booleans indexed | live ingest, prompt injection, raw/session payloads |
| Switchboard Pull Bundles | `imports/2026-06-01-switchboard-pull-git-import.json` | GO_WITH_HOLDS | 4 old evidence files; 0 real old bundles; 2 blocked dry-runs; 136 included files/run; 115 unresolved exposure findings/run; 5 Suite v2 refs | real bundle history, exposure details, commit/push/PR/.47 execution |
| Switchboard Brickboard | `imports/2026-06-01-switchboard-hooks-brickboard-import.json` | GO_WITH_HOLDS | 32 current Suite v1 rows; 31 registered/code-backed; 1 branch event; 45 dependency/data-flow/used-by edges; 32 timeline rows; old 254 dashboard + 371 Agent Ops rows lineage-only | old bric row promotion |
| Agent Ops manager files | `imports/2026-06-01-agent-ops-manager-files-import.json` | GO_WITH_HOLDS | 4 features indexed; 314 intake rows; 97 bric mirror rows; 5 research rows; 13 mistake entries; 2 insultbench lanes | old row bodies, raw Pratik words, archive packet bodies, dataset/scanner promotion |
| Agent Ops Canonical Editor | `imports/2026-06-01-agent-ops-canonical-agent-chrome-import.json` | GO_WITH_HOLDS | 24 old JSONL rows; 42 targets; 6 completed-task refs; tool/source refs hashed | JSONL payload promotion into typed records |
| Agent Ops Talk to Agent | `imports/2026-06-01-agent-ops-canonical-agent-chrome-import.json` | GO_WITH_HOLDS | 1 plan ref; 1 notes-source ref; 4 planned bricks; 0 live round trips proven | agent round-trip proof and promoted skill bric |
| Agent Ops Talk to Chrome | `imports/2026-06-01-agent-ops-canonical-agent-chrome-import.json` | GO_WITH_HOLDS | 1 plan ref; 1 notes-source ref; 4 planned bricks; 0 Chrome proof runs | Chrome plugin/GPT-Pro proof and raw browser payloads |
| Agent Ops Agent names + timestamps | `imports/2026-06-01-agent-ops-canonical-agent-chrome-import.json` | GO_WITH_HOLDS | 24 timestamped canonical-log rows; 6 owner labels; 6 approval-agent labels; 251 completed-task timestamp refs | full historical promotion |
| Agent Ops start.md | `imports/2026-06-01-agent-ops-canonical-agent-chrome-import.json` | GO_WITH_HOLDS | 1 pointer file; 5 `start.md` lines; 2 completed-task refs | turning pointer into second manager truth |

## Bottom Line

The UI planner can design metadata/ref/count surfaces for every row above. It must not design raw-content views, live remote proof views, full promoted history, final taxonomy, Chrome proof, or agent round-trip claims as if they are already imported.
