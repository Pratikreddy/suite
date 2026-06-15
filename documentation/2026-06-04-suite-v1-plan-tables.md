# Suite v1 Plan Tables

Generated: 2026-06-04 IST

Scope: plan only. No product code, no agents, no hidden "done" claim.

Checked docs:

- `documentation/2026-06-01-suite-v1-feature-tree-readiness.md` at `HEAD`
- `documentation/2026-06-01-suite-v1-local-import-rollup.md`
- `documentation/2026-06-01-suite-v1-ui-data-state-tables.md`
- `documentation/2026-06-03-palimpsest-ui-backend-notes.md`
- `documentation/2026-06-03-suite-v1-backend-gap-audit.md`
- `suite-data-gate.json`

## Contract Correction

The root table stays exactly three suite items:

1. Switchboard
2. Palimpsest
3. Agent Ops

The original committed feature table was not exactly 7/7/7. It was:

| Root | Original named rows in committed June 1 table | Current gate rows | Correction |
| --- | ---: | ---: | --- |
| Switchboard | 7 | 4 lanes | Gate is too compressed; restore all 7 named rows as tracked lanes. |
| Palimpsest | 7 | 3 lanes | Gate is too compressed; restore all 7 named rows as tracked lanes. |
| Agent Ops | 9 | 2 lanes | User memory says 7, committed doc has 9; preserve the 9 names but keep low-priority rows held. |

Definition of "up and running": each table row has a gate entry, a read API/status payload, a UI-visible state, freshness metadata, and a test or verification step. If action is held, the row is still running only as a disabled/status lane, not as a fake button.

## Root Plan

| Root | User-defined target | Current truth | Smallest plan to make it running |
| --- | --- | --- | --- |
| Switchboard | Git/networking plus agentic-control evidence, not broad app bloat. | Project registry and Bric Board are live; Git/pull/hooks/action lanes are mostly contract-only or hold. | Keep 7 original lanes, serve each through the read API, and show hold/live status in the UI. |
| Palimpsest | Timestamped data collection and private evidence memory. | Meetings have dates; X/reservoir/RAG/AI/timeline are counts or refs only. | Build a dated redacted spine for every source, starting with X, AI chats, reservoir, and the 5 timeline rows. |
| Agent Ops | Manager record, source language, agent/chrome proof, timestamps. | Metadata exists in Agent Ops, but no Suite v1 materialized projection. | Materialize manager/readback/search-status projections first; keep raw text private. |

## Original Rows vs Current Gate

| Root | Original named row | Current gate lane | Running now? | Blocker | Make-running action |
| --- | --- | --- | --- | --- | --- |
| Palimpsest | Palimpsest Timeline | `dated_timeline` | Partial | Only meetings have dated rows. | Emit redacted `{date, stream, short_title, source_ref}` rows for timeline, X, AI, reservoir, meetings. |
| Palimpsest | Palimpsest Project Tree | Missing/folded | No | Current gate only has source counts. | Add `project_tree` lane with catalog/map counts and read API status. |
| Palimpsest | Palimpsest X Scraper | `source_counts` | Partial | 7,574 X rows and 1,239 reservoir rows are counts only. | Emit dated redacted X/reservoir rows; keep raw text, handles, URLs, screenshots held. |
| Palimpsest | Palimpsest Meeting Transcriber | `dated_timeline` | Partial | Metadata exists, raw artifacts held, evidence path is dated docs. | Move/emit stable evidence projection and serve meeting metadata through API. |
| Palimpsest | Palimpsest Lineage / Privacy / Data Health | Missing/folded | No | Taxonomy is provisional and not a lane in the gate. | Add `lineage_privacy_health` lane with counts, confidence, freshness, and hold state. |
| Palimpsest | Palimpsest RAG | `source_counts` | Partial | 12-source manifest only; chunks/embeddings held. | Add `rag_sources` lane with ref-only source/readiness projection. |
| Palimpsest | Palimpsest AI Chat Ingest | Missing/folded | No | AI chat counts not present in local source-ref index used by UI. | Add `ai_chat_ingest` lane with provider counts, dated coverage, and source refs. |
| Switchboard | Switchboard Pull Bundles | `runner_actions` / `git_gate` | No | 0 real old bundles; dry-runs only; actions held. | Add read-only `pull_bundles` status projection and keep run action disabled. |
| Switchboard | Switchboard Project Trees | `project_registry` | Yes | Needs stable API contract and freshness. | Keep live file, serve via `/api/switchboard/companies`, verify freshness. |
| Switchboard | Switchboard Brickboard | `bric_registry` | Yes | Current rows live; old brics are lineage only. | Keep live file, serve via `/api/switchboard/bric-board`, reject old bric promotion by default. |
| Switchboard | Switchboard Hooks Record | Missing/folded | No | Safe hook metadata exists in import docs, not gate/API. | Add `hooks_record` lane with hook counts, event counts, source refs, raw prompts held. |
| Switchboard | Switchboard Hooks Ingest | Missing/folded | No | Contract exists; live ingest/prompt injection held. | Add `hooks_ingest` lane with contract/status projection and disabled action state. |
| Switchboard | Switchboard Canonical Editor | Missing/folded | Partial | Mechanics exist but old logs are refs only. | Add `canonical_editor` lane with read-only status and dry-run/apply gate state. |
| Switchboard | Switchboard Git backbone | `git_gate` | Partial | Contracts/tests only; real transaction runner human-gated. | Add read-only git preflight/status projection; no push/pull mutation from UI. |
| Agent Ops | Agent Ops agentops.md | `manager_record` | Partial | Suite v1 has no materialized Agent Ops projection. | Emit source-ref/status-count projection from Agent Ops intake rows. |
| Agent Ops | Agent Ops research.md | Missing/folded | No | Research packets are refs/archives only. | Add `research_index` lane with packet counts and source refs. |
| Agent Ops | Agent Ops mistakes.md | Missing/folded | No | Mistakes are in manager file, not a Suite v1 projection. | Add `mistakes_index` lane with section counts and cleaned guardrail refs. |
| Agent Ops | Agent Ops insultbench.md | Missing | No | No real dataset imported. | Keep held unless CEO defines dataset and scoring labels. |
| Agent Ops | Agent Ops Canonical Editor | `manager_record`/folded | Partial | Old JSONL payloads not promoted. | Add `canonical_log` lane with counts and targets; hold payload bodies. |
| Agent Ops | Agent Ops Talk to Agent | `agent_chrome_proof` | No | 0 live round trips proven. | Add proof/status lane only; no fake agent control. |
| Agent Ops | Agent Ops Talk to Chrome | `agent_chrome_proof` | No | 0 Chrome proof runs in Suite v1. | Add Chrome proof/status lane only; no raw browser payloads. |
| Agent Ops | Agent Ops Agent names + timestamps | `manager_record`/folded | Partial | Timestamp refs exist but no projection. | Add `agent_timestamps` lane with generated ids/owners/counts. |
| Agent Ops | Agent Ops start.md | Missing | No | Pointer-only file, not current truth. | Keep as pointer lane or archive-later; do not create a second manager truth. |

## User-Defined Additions After The Original Rows

| Added item | Status today | Required plan |
| --- | --- | --- |
| Root data gate | Present as `suite-data-gate.json`. | Keep it as the single control file; expand lanes without adding new roots. |
| One-line privacy switch | Present as `privacy_default`. | Every lane must inherit or override with one `exposure_state`. |
| Manager node vs server node | Present in gate profiles. | UI must adapt: manager node gets dense cross-suite UI; server node gets slim identity/health/ports/docs/snapshot/pull status. |
| Singular `start.sh` | Present, untracked. | Verify it starts one read API plus both UIs on separate ports; do not start remote or `.47`. |
| Read API shim | Present, untracked. | Treat as the read/status layer; add missing original lanes before claiming full coverage. |
| Easy chat searcher/functions | Not built. | Record in Agent Ops now; later build basic local search functions feeding Palimpsest refs, not raw public text. |
| All table items up/running | Not true yet. | Use this plan as the pass/fail table; each row must become live, partial, or held with proof visible. |

## Execution Order

| Step | Action | Exit condition |
| --- | --- | --- |
| P0 | Freeze root scope to three roots only. | No new root product rows. |
| P1 | Expand `suite-data-gate.json` lanes to include the original 7 Palimpsest, 7 Switchboard, and 9 Agent Ops names. | Original names visible in gate with live/partial/hold state. |
| P2 | Make the read API return status for every lane. | Every row has an endpoint or appears inside a root status endpoint with freshness. |
| P3 | Materialize the missing projections, starting with Palimpsest dated spine. | Non-meeting streams stop being counts-only where dates are available. |
| P4 | Keep actions disabled unless backed by a real local callable path. | No dummy Sync/Pull/Add/Scan button looks live. |
| P5 | Verify `start.sh`. | One command starts read API, Switchboard UI, and Palimpsest UI on configured local ports. |
| P6 | Add tests/checks for table completeness. | Test fails if an original row disappears or a held action is shown as live. |

## SQLite Read API Contract

Suite v1 uses one local SQLite backend for the read API: `runtime/suite-v1.5.sqlite3`. JSON files remain import/bootstrap sources only. `runtime/services/runtime/services/suite_read_api.py` creates or refreshes the SQLite database when it is missing or older than the gate/projection source files, then serves request payloads from `meta`, `lanes`, and `payloads`.

Minimum SQLite schema:

```sql
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE lanes(
  root_key TEXT,
  lane_key TEXT,
  label TEXT,
  original_row TEXT,
  state TEXT,
  running INTEGER,
  exposure_state TEXT,
  ui_visible INTEGER,
  api_path TEXT,
  blocker TEXT,
  make_running_action TEXT,
  materialized_files_json TEXT,
  actions_json TEXT,
  freshness_json TEXT,
  PRIMARY KEY(root_key,lane_key)
);
CREATE TABLE payloads(
  name TEXT PRIMARY KEY,
  source_path TEXT,
  generated_at TEXT,
  payload_json TEXT NOT NULL,
  freshness_json TEXT NOT NULL
);
```

Lane object shape:

```json
{
  "root_key": "switchboard|palimpsest|agent_ops",
  "lane_key": "string",
  "label": "string",
  "original_row": "string",
  "state": "live|partial|hold",
  "running": true,
  "exposure_state": "private|hold|public",
  "ui_visible": true,
  "api_path": "/api/lanes/{root_key}/{lane_key}",
  "blocker": "string",
  "make_running_action": "string",
  "materialized_files": ["relative/path"],
  "actions": [{"action_id": "string", "state": "hold|disabled|live"}],
  "freshness": {"status": "fresh|stale|missing", "path": "relative/path", "exists": true}
}
```

Rules:

- `running` is true only when `state == "live"`.
- `partial` and `hold` lanes report `running: false`.
- Held or partial lanes must not expose an action with `state: "live"`.
- The root table remains exactly three roots: `switchboard`, `palimpsest`, `agent_ops`.
- Lane count proof is 23 total: 7 Palimpsest, 7 Switchboard, 9 Agent Ops.

### HTTP Endpoints

`GET /api/health`

Request body: none.

Response 200:

```json
{
  "ok": true,
  "schema_version": "suite-node-read-api-v1",
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {"engine": "sqlite", "path": "runtime/suite-v1.5.sqlite3"},
  "freshness": {"status": "fresh"}
}
```

`GET /api/node`

Request body: none.

Response 200 includes existing node fields plus SQLite storage and lane counts:

```json
{
  "schema_version": "suite-node-read-api-v1",
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "mode": "read_api",
  "ports": {"read_api": 8790},
  "enabled_surfaces": ["switchboard", "palimpsest", "agent_ops"],
  "privacy_default": "private",
  "storage": {"engine": "sqlite", "path": "runtime/suite-v1.5.sqlite3"},
  "root_items": {},
  "generated_at": "2026-06-04T10:30:00+05:30",
  "freshness": {},
  "lane_summary": {
    "switchboard": {"live": 2, "partial": 2, "hold": 3, "total": 7},
    "palimpsest": {"live": 0, "partial": 4, "hold": 3, "total": 7},
    "agent_ops": {"live": 0, "partial": 3, "hold": 6, "total": 9}
  }
}
```

`GET /api/lanes`

Request body: none.

Response 200:

```json
{
  "schema_version": "suite-lane-status-v1",
  "node_type": "manager",
  "node_id": "suite-v1.5-local-manager",
  "privacy_default": "private",
  "storage": {"engine": "sqlite", "path": "runtime/suite-v1.5.sqlite3"},
  "roots": [{"root_key": "switchboard", "label": "Switchboard", "lanes": []}],
  "lane_summary": {},
  "freshness": {}
}
```

`GET /api/lanes/{root_key}`

Request body: none.

Response 200:

```json
{
  "schema_version": "suite-lane-status-v1",
  "root_key": "switchboard",
  "lanes": [],
  "summary": {"live": 2, "partial": 2, "hold": 3, "total": 7},
  "storage": {"engine": "sqlite", "path": "runtime/suite-v1.5.sqlite3"}
}
```

Unknown root response: 404 with `{"error": "unknown root", "root_key": "..."}`.

`GET /api/lanes/{root_key}/{lane_key}`

Request body: none.

Response 200:

```json
{
  "schema_version": "suite-lane-status-v1",
  "lane": {},
  "storage": {"engine": "sqlite", "path": "runtime/suite-v1.5.sqlite3"}
}
```

Unknown lane response: 404 with `{"error": "unknown lane", "root_key": "...", "lane_key": "..."}`.

Existing stable read endpoints continue to serve from SQLite-imported projections:

- `GET /api/suite-data-gate`
- `GET /api/switchboard/companies`
- `GET /api/switchboard/bric-board`
- `GET /api/palimpsest/streams`
- `GET /api/palimpsest/activities`
- `GET /api/palimpsest/calendar`
- `GET /api/palimpsest/tool/{tool}`

## Do Not Do

- Do not add new root products beyond Switchboard, Palimpsest, Agent Ops.
- Do not treat old brics, old done rows, or archived manager rows as active truth without approval-backfill.
- Do not expose raw chats, raw notes, raw tweets, transcript text, screenshots, envs, keys, tokens, or `.47` material.
- Do not claim "finished" from contracts/tests alone. UI-readable materialized data is the gate.
