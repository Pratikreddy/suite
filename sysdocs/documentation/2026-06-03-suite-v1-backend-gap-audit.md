# Suite v1 — backend & data gap audit + "make v1 the standard" challenges

Generated: 2026-06-03 IST · Author: UI agent (Claude). For Codex.
Scope: what state every lane is in, what's missing, and what it takes to make suite-v1 the
single standard. Verified by reading the repo, not assumed. No backend changes made.

Legend for state: **LIVE** = materialized + UI-readable · **PARTIAL** = counts/refs only ·
**CONTRACT-ONLY** = schema/wall/test exists, no data emitted · **HOLD** = blocked/gated.

---

## CEO override for backend agent — 2026-06-04
This supersedes any broad "feature tree" or inflated root-table interpretation.
Keep this cleaned for implementation agents; do not copy raw venting language into
builder prompts.

The backend is not a big product rebuild. Treat Suite v1 as timestamped local data
collection plus a small read surface. The backend agent must build around a **data gate**:
one narrow control layer where changing one variable/line can switch privacy, node type,
and exposure state.

Hard rules for the next backend pass:

- **Singular control files, not scattered feature rows.** One control/data-gate file should
  define node type, privacy/exposure, enabled surfaces, projection paths, and ports.
- **One-line privacy switch.** A lane should be markable private/HOLD/public by changing
  one value in the control file, not by editing many feature tables.
- **Three suite items only.** Keep the root surface to Switchboard, Palimpsest, and Agent
  Ops. Do not inflate per-root feature tables with every old candidate.
- **Manager node vs server node is first-class.** A local manager node gets the dense UI
  and cross-suite controls. A server/project node gets a slim UI: identity, health, ports,
  docs pack, latest snapshot, pull/import status. `.47` is only a server/remote target
  unless explicitly installed as a manager node by Pratik.
- **Timestamp/data collection is the core.** The backend must prioritize dated, redacted
  rows and generated_at/freshness metadata over new UI features.
- **No hidden completion claim.** A bric/contract/test pass is not done unless the UI can
  read the materialized projection through the chosen node/data-gate path.

## A. Biggest gap — there is NO serving layer
- No FastAPI/uvicorn/HTTP server anywhere in suite-v1. `api_routes/ownership.py` is pure
  metadata (7 route keys). Both UIs read evidence JSON off disk directly.
- The "UI-API compatibility shim" (`…p4-b11`) is still HOLD.
- **Consequence:** every UI is coupled to file paths; no auth, no freshness, no single
  read contract. This is the #1 thing blocking v1 from being the standard.

## B. Contract → producer → materialized-evidence matrix
19 contracts exist; only **2 evidence files** are materialized (both Switchboard).

**Switchboard** (8 contracts, 8 adapters, 2 evidence files):
| Contract / lane | Producer | Materialized? | State |
| --- | --- | --- | --- |
| bric | bric_registry_adapter | brick-registry.json | **LIVE** |
| project tree | project_projection_adapter | project-tree-projection.json | **LIVE** |
| git-transaction / git-account / git-commit / git-human-gate | git_gateway_adapter | none | CONTRACT-ONLY |
| context-packet | context_adapter | none | CONTRACT-ONLY |
| agent-control-state | agent_control_adapter | none | CONTRACT-ONLY (exec disabled) |
| (task ledger) | task_ledger_adapter | none | CONTRACT-ONLY |
| (pull bundle) | pull_bundle_adapter | none | HOLD (0 real bundles) |
| (approval) | approval_adapter | none | CONTRACT-ONLY |

**Palimpsest** (7 contracts, walls only, **0 evidence**):
| Lane | Wall | Materialized? | State |
| --- | --- | --- | --- |
| timeline spine | timeline_records / timeline_query / timeline_sqlite | none | CONTRACT-ONLY |
| timeline importers (x, ai, git, meetings, trees) | timeline_import_* | none | CONTRACT-ONLY |
| meetings | source_registry/meeting_metadata | only via sysdocs/documentation/*.json sweep | PARTIAL |
| x-archive / reservoir / rag / ai-conversation | source_registry/* | counts in source-ref-index | PARTIAL |

**Agent Ops** (4 contracts, walls only, **0 evidence**):
| Lane | Wall | State |
| --- | --- | --- |
| work-item / completion / approval | work_ledger / approval_ledger / projections | CONTRACT-ONLY (mechanics tested, no rows) |
| canonical editor | canonical_editor | CONTRACT-ONLY |
| source records | source_registry | PARTIAL (refs/counts only) |

**→ Action:** every adapter/wall needs to emit a materialized, redacted projection JSON
(like brick-registry). 17 of 19 lanes produce nothing the UI can read.

## C. The dated-spine gap (why Palimpsest "only shows meetings")
Only **meetings (8)** carry per-item dates. All other streams are counts only because raw
rows are HELD (no dates): X posts **7,574**, reservoir **1,239**, timeline rows **5**, RAG
sources **12**, AI chats (not even in the local index yet).
**→ Action:** each `timeline_import_*` wall must emit dated rows `{date, stream,
short_title}` (bodies stay private) into the spine. Without dates nothing else can land on
the calendar/On-This-Day.

## D. Route coverage gap (93 → 7)
Old API surface = **70** (api.py) + **23** (node_api.py) = **93 endpoints**. New
`ROUTE_OWNERSHIP` covers **7 keys** (manager_state, project_registry, runtime_health,
bric_registry, git_gateway, pull_bundle_safety, context_packet_status).
**→ Action:** produce an old-endpoint → new-wall mapping table: kept / merged / dropped,
so nothing silently disappears when v1 replaces the old API.

## E. Old-data migration / approval backfill (counts, not truth)
Not migrated as truth: Switchboard old completed-tasks **96**, old brics **254**(+2 cand);
Agent Ops completed-tasks mirror **250**, old brics **365**, manager ledger **459**
timestamps, old tasks-md **1,864** rows. All ref/lineage only.
**→ Action:** the approval-backfill policy (`…p4-b09`) must decide done-row proof rules
before any of these become active truth.

## F. `.47` / secrets / remote — gated everywhere (correct, but blocking)
`.47`, hosts, env bodies, remote pulls, GitHub push: all HOLD/human-gated. Servers
manifest "may include .47/.114/.253; no remote pull". Local pull/import allowed as review
metadata only. **→ Action:** define the one human-gated proof path; until then Sync/Pull
stay dummy in both UIs (they are).

## G. Desktop / repo sprawl (you flagged this)
`~/Desktop` holds parallel, competing copies: `dashboard/` (old switchboard backend+UI),
`agent-ops/`, `palimpsest/`, `suite-v1-build/` (this worktree), plus a loose
`suite-v1-ui-venv/` venv folder, `main/`, `work/`, `sysdocs/`. Several of these contain
their own nested `switchboard/` copy. There is no single source of truth on disk.
**→ Action:** one monorepo (`suite-v1-build` → `Pratikreddy/suite`), delete/zip the old
`dashboard`, `agent-ops`, `palimpsest` desktop copies after extracting evidence, and keep
venvs inside the repo (e.g. `<app>/ui/.venv`) not loose on Desktop.

## H. Challenges to make suite-v1 the single standard (ordered)
1. **Create the data gate/control file first** — one authoritative local config for
   node type, privacy/exposure, enabled surfaces, projection paths, and ports.
2. **Build the read API shim** (B11) — one HTTP layer serving the materialized projections;
   without it every UI stays file-coupled.
3. **Materialize 17 missing projections** (section B) so the API has something to serve.
4. **Date the timeline spine** (section C) — unlocks Palimpsest calendar/timeline.
5. **Map 93 old routes → walls** (D) so feature parity is provable before cutover.
6. **Approval-backfill policy** (E) before old rows become truth.
7. **Consolidate the desktop** (G) to one repo + remove old-backend reads.
8. **Agent Ops is not built** — its UI is correctly on hold; its 4 contracts have no data.
9. **Freshness/auth**: every projection needs `generated_at` + a live/stale signal so UIs
   can show truthfully (the data-state model the UIs already render).

---

## I. Exact tasks to hand a Sonnet sub-agent (precise specs)
These are dumb-agent-proof: each says exactly what file, what to check, what shape.

**Agent 0 — "Data gate/control-file spec"** (read-only, no edits):
Define the smallest single control file needed before backend coding. Output only a table
and one proposed JSON/TOML shape. Required fields: `node_type` (`manager` or `server`),
`privacy_default`, per-lane `exposure_state` (`private`, `hold`, `public`), enabled suite
items (`switchboard`, `palimpsest`, `agent_ops`), projection paths, ports, and freshness
policy. Explicitly state how changing one value makes a lane private or HOLD. Do not add
feature rows.

**Agent 1 — "Materialization audit"** (read-only, no edits):
For each of the 8 Switchboard adapters and each Palimpsest/Agent-Ops wall, report:
`{adapter_or_wall, has_public_function_returning_dict (yes/no + name), writes_evidence_json
(path or none), conforms_to_contract (which schema), sample_keys}`. Output a single table.
Do NOT propose code.

**Agent 2 — "API shim shape spec"** (read-only):
For each of the 7 route keys + the projections the two UIs consume, define the GET
endpoint and JSON response shape the UI needs. Every response must include node/data-gate
metadata: `{node_type, privacy_default, generated_at, freshness}`. Target shapes (verify
against contracts, fill gaps):
- `GET /api/node` → `{node_type, node_id, mode, ports, enabled_surfaces, privacy_default}`
- `GET /api/switchboard/companies` → `{node_type, generated_at, companies:[{id,name,tier,status,
  server_refs:[{server_id,display_label,vpn_required}],projects:[{project_id,name,
  source_kind,service_ids}]}]}`  (matches project-tree-projection.json today)
- `GET /api/switchboard/bric-board` → brick-registry.json `{summary, bricks[]}` (already live)
- `GET /api/palimpsest/streams` → `{generated_at, streams:[{key,plain_name,count,dated:bool}]}`
- `GET /api/palimpsest/activities?from&to` → `[{date, stream, title, detail, status}]`
  (today: meetings only; must include x/ai/timeline once dated)
- `GET /api/palimpsest/calendar?year&month` → `{day_counts:{YYYY-MM-DD:int_by_stream}}`
- `GET /api/palimpsest/tool/{tool}` → `{plain_what, metrics:[{label,value}], actions:[...]}`
Report each as: endpoint, request params, response shape, which contract backs it, and
whether the data exists yet (LIVE/PARTIAL/CONTRACT-ONLY/HOLD).
Do NOT implement — only specify and flag missing data.
