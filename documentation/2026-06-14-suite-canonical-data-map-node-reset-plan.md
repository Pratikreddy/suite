# Suite Canonical Data Map + Node Reset Plan

Prepared: 2026-06-14 IST
Branch: `suite`
Scope: planning and execution contract for small agents.

## 0. Why This Exists

The current Suite data map is too scattered for a human to understand in DBeaver and too scattered for agents to maintain safely. Palimpsest, Switchboard, Agent Ops, search, newspaper, task ledger, and future finance/provider exports need one obvious join spine.

The fix is not a broad rebuild. The fix is a thin canonical layer over the existing tables, then controlled migration of reads to that layer. Existing UI design is locked. Only the data shown inside existing UI slots becomes cleaner, simpler, richer, and easier to join.

## 1. Inputs Already Reviewed

Files and surfaces reviewed for this plan:

- `documentation/2026-06-14-suite-gpt-pro-review-packet.md`
- `documentation/2026-06-14-gpt-pro-repo-note.md`
- `suite-data-gate.json`
- `runtime/services/suite_read_api.py`
- `runtime/services/suite_bootstrap.py`
- `start.sh`
- `.gitignore`
- `switchboard/ui/app.py`
- `palimpsest/html/palimpsest_fast.html`
- `agent-ops/AGENT_OPS.md`
- `agent-ops/research.md`
- `agent-ops/MISTAKES.md`

Commit visibility note:

- Suite commit `0e6c0c229feeffc6bd773394be83905a0c113d38` is visible through the GitHub connector.
- The repo note says other repo commit lookup may fail through the connector even when `git ls-remote` proves the remote tip. Treat connector 404s for adjacent repos as visibility failure, not proof the commit is absent.

## 2. Non-Negotiable Locks

1. UI design is locked.
   - Do not redesign Palimpsest, Switchboard, Suite Status, or the newspaper layout.
   - Allowed: cleaner API fields, cleaner text, better grouping under existing places.
   - Forbidden: new layout systems, new pages, new visual metaphors.

2. One canonical item spine.
   - Every meaningful thing joins through `items.item_id`.
   - Meetings, X posts, comments, agent sessions, task ledger rows, brics, project records, Agent Ops notes, finance summaries, search results, and export records must map to an item.

3. Small surgical changes only.
   - No delete-and-rebuild.
   - No large refactor.
   - One landline should touch four files max unless the manager splits the task.

4. No raw private payloads in Git.
   - Runtime SQLite databases stay ignored.
   - Finance DBs stay private.
   - Raw transcripts, assistant messages, browser/session payloads, private media, raw bank records, and similar sensitive payloads do not go to Git or the website receiver.

5. DBeaver must be readable.
   - DBeaver should show `items` in the center.
   - Foreign keys and unique indexes must make the join graph obvious.
   - Human-readable views must exist.

6. Switchboard must shrink conceptually.
   - Switchboard should have max five active human-facing docs/files.
   - Retire `pull_bundles` as a product lane.
   - Use GitHub CLI as the Git operation bridge, with a status/check layer, not a new pull-bundle product.

7. Agent Ops docs must merge.
   - Agent Ops should not be many `.md` files.
   - Keep a small canonical set and move ongoing agent completion notes into structured JSONL.

8. Newspaper must expose rich clean data.
   - Newspaper is a data exposure layer, not decorative metadata.
   - It should show useful private summaries and readable content where policy allows.
   - UI stays locked; the payload gets better.

9. Server/node deploy path must exist.
   - Suite should run as main node or secondary node.
   - Node identity, storage, ports, auth/password checker, GitHub CLI status, and export permissions must be explicit.

## 3. Current Shape Problem

Current tables such as `timeline_activities`, `search_documents`, `searchability_audit`, and `switchboard_task_ledger` are useful projections, but they are not one clear source of truth. They are more like separate clipboards. Useful, yes. A system spine, no.

Target mental model:

- Every data thing becomes an item.
- Every item gets one stable `item_id`.
- Text, links, tags, relations, events, checks, and exports attach to that item.
- Old tables remain as adapters/source projections until retired.

## 4. Canonical Table Cap

Canonical product tables hard cap: 8.

Allowed canonical tables:

1. `items`
2. `item_text`
3. `item_links`
4. `item_tags`
5. `item_relations`
6. `item_events`
7. `item_exports`
8. `item_checks`

Allowed helper tables:

- `item_text_fts`
- optional `item_search_index`

Allowed runtime/debug tables, strict cap 4:

- `runtime_runs`
- `runtime_logs`
- `runtime_locks`
- `runtime_cache`

No new source-specific top-level table without written exception.

## 5. Canonical DDL

Agents must add this beside the existing schema first. Do not delete old tables.

```sql
CREATE TABLE IF NOT EXISTS items (
    item_id TEXT PRIMARY KEY,
    item_type TEXT NOT NULL,
    item_title TEXT NOT NULL,
    item_summary TEXT NOT NULL DEFAULT '',
    item_status TEXT NOT NULL DEFAULT 'active',
    source_name TEXT NOT NULL,
    source_table TEXT NOT NULL DEFAULT '',
    source_id TEXT NOT NULL DEFAULT '',
    source_path TEXT NOT NULL DEFAULT '',
    happened_at TEXT NOT NULL DEFAULT '',
    captured_at TEXT NOT NULL DEFAULT '',
    privacy_level TEXT NOT NULL DEFAULT 'private',
    node_id TEXT NOT NULL DEFAULT 'suite-v1.5-local-manager',
    content_hash TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (item_type <> ''),
    CHECK (item_title <> ''),
    CHECK (privacy_level IN ('private', 'internal', 'public_safe'))
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_items_source
ON items(source_name, source_table, source_id);

CREATE INDEX IF NOT EXISTS ix_items_type_time
ON items(item_type, happened_at DESC);
```

```sql
CREATE TABLE IF NOT EXISTS item_text (
    item_id TEXT PRIMARY KEY,
    body_text TEXT NOT NULL DEFAULT '',
    body_preview TEXT NOT NULL DEFAULT '',
    search_text TEXT NOT NULL DEFAULT '',
    text_policy TEXT NOT NULL DEFAULT 'private_summary',
    language TEXT NOT NULL DEFAULT 'en',
    word_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(item_id) REFERENCES items(item_id) ON DELETE CASCADE,
    CHECK (text_policy IN ('private_summary', 'private_full_text', 'public_safe_summary', 'blocked'))
);
```

```sql
CREATE TABLE IF NOT EXISTS item_links (
    link_id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL,
    link_kind TEXT NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    target TEXT NOT NULL,
    is_openable INTEGER NOT NULL DEFAULT 0,
    is_private INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(item_id) REFERENCES items(item_id) ON DELETE CASCADE,
    CHECK (link_kind IN ('source', 'open_target', 'external_url', 'file', 'media', 'repo', 'github', 'website'))
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_item_links_unique_target
ON item_links(item_id, link_kind, target);
```

```sql
CREATE TABLE IF NOT EXISTS item_tags (
    item_id TEXT NOT NULL,
    tag_key TEXT NOT NULL,
    tag_value TEXT NOT NULL,
    source_name TEXT NOT NULL DEFAULT 'system',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(item_id, tag_key, tag_value),
    FOREIGN KEY(item_id) REFERENCES items(item_id) ON DELETE CASCADE
);
```

```sql
CREATE TABLE IF NOT EXISTS item_relations (
    parent_item_id TEXT NOT NULL,
    child_item_id TEXT NOT NULL,
    relation_type TEXT NOT NULL,
    relation_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(parent_item_id, child_item_id, relation_type),
    FOREIGN KEY(parent_item_id) REFERENCES items(item_id) ON DELETE CASCADE,
    FOREIGN KEY(child_item_id) REFERENCES items(item_id) ON DELETE CASCADE,
    CHECK (relation_type IN ('belongs_to', 'mentions', 'depends_on', 'used_by', 'same_source_as', 'derived_from', 'exported_as', 'agent_worked_on', 'task_for_project', 'task_for_company', 'comment_on_post', 'summary_of'))
);

CREATE INDEX IF NOT EXISTS ix_item_relations_child
ON item_relations(child_item_id, relation_type);
```

```sql
CREATE TABLE IF NOT EXISTS item_events (
    event_id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    event_at TEXT NOT NULL,
    event_note TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL DEFAULT 'system',
    node_id TEXT NOT NULL DEFAULT 'suite-v1.5-local-manager',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(item_id) REFERENCES items(item_id) ON DELETE CASCADE,
    CHECK (event_type IN ('captured', 'updated', 'annotated', 'rated', 'displayed', 'exported', 'blocked', 'verified'))
);
```

```sql
CREATE TABLE IF NOT EXISTS item_exports (
    export_id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL,
    target_name TEXT NOT NULL,
    export_state TEXT NOT NULL DEFAULT 'blocked',
    export_reason TEXT NOT NULL DEFAULT '',
    exported_payload_json TEXT NOT NULL DEFAULT '{}',
    exported_at TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(item_id) REFERENCES items(item_id) ON DELETE CASCADE,
    CHECK (target_name IN ('pratikr', 'local_newspaper', 'private_search', 'backup')),
    CHECK (export_state IN ('blocked', 'private_only', 'ready', 'exported'))
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_item_exports_target
ON item_exports(item_id, target_name);
```

```sql
CREATE TABLE IF NOT EXISTS item_checks (
    item_id TEXT NOT NULL,
    check_name TEXT NOT NULL,
    check_state TEXT NOT NULL,
    check_note TEXT NOT NULL DEFAULT '',
    checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(item_id, check_name),
    FOREIGN KEY(item_id) REFERENCES items(item_id) ON DELETE CASCADE,
    CHECK (check_state IN ('pass', 'fail', 'warn', 'unknown'))
);
```

```sql
CREATE VIRTUAL TABLE IF NOT EXISTS item_text_fts USING fts5(
    item_id UNINDEXED,
    item_title,
    item_summary,
    body_preview,
    search_text,
    tags
);
```

## 6. DBeaver Views

Add these views so the graph is readable without becoming a SQL monk.

```sql
CREATE VIEW IF NOT EXISTS v_items_join_map AS
SELECT
    i.item_id,
    i.item_type,
    i.item_title,
    i.item_summary,
    i.source_name,
    i.source_table,
    i.source_id,
    i.happened_at,
    i.privacy_level,
    t.body_preview,
    COUNT(DISTINCT l.link_id) AS link_count,
    COUNT(DISTINCT e.event_id) AS event_count,
    COUNT(DISTINCT r.child_item_id) AS child_count
FROM items i
LEFT JOIN item_text t ON t.item_id = i.item_id
LEFT JOIN item_links l ON l.item_id = i.item_id
LEFT JOIN item_events e ON e.item_id = i.item_id
LEFT JOIN item_relations r ON r.parent_item_id = i.item_id
GROUP BY i.item_id;
```

```sql
CREATE VIEW IF NOT EXISTS v_item_relations_readable AS
SELECT
    p.item_id AS parent_item_id,
    p.item_title AS parent_title,
    p.item_type AS parent_type,
    r.relation_type,
    c.item_id AS child_item_id,
    c.item_title AS child_title,
    c.item_type AS child_type,
    r.relation_note
FROM item_relations r
JOIN items p ON p.item_id = r.parent_item_id
JOIN items c ON c.item_id = r.child_item_id;
```

```sql
CREATE VIEW IF NOT EXISTS v_newspaper_ready_items AS
SELECT
    i.item_id,
    i.item_type,
    i.item_title AS title,
    i.item_summary AS summary,
    t.body_preview,
    i.happened_at,
    i.source_name,
    i.privacy_level,
    COALESCE(MAX(CASE WHEN c.check_name = 'newspaper_quality' THEN c.check_state END), 'unknown') AS newspaper_quality,
    COALESCE(MAX(CASE WHEN c.check_name = 'export_safety' THEN c.check_state END), 'unknown') AS export_safety
FROM items i
LEFT JOIN item_text t ON t.item_id = i.item_id
LEFT JOIN item_checks c ON c.item_id = i.item_id
WHERE i.item_status = 'active'
GROUP BY i.item_id;
```

```sql
CREATE VIEW IF NOT EXISTS v_export_gate AS
SELECT
    i.item_id,
    i.item_type,
    i.item_title,
    i.privacy_level,
    e.target_name,
    e.export_state,
    e.export_reason,
    e.exported_at
FROM items i
JOIN item_exports e ON e.item_id = i.item_id;
```

## 7. Old To New Mapping

| Current source/concept | New item type | ID rule | Notes |
|---|---|---|---|
| `timeline_activities` meeting row | `meeting` | `meeting:{source_record_id}` | Summary from meeting breakdown where available. |
| `timeline_activities` X row | `x_post` | `x:{source_record_id}` | Private text allowed only in private local item text. |
| Twitter comment | `x_comment` | `x_comment:{hash/id}` | Relation to parent post using `comment_on_post`. |
| AI chat/agent row | `agent_session` | `agent_session:{thread_key}` | Display agents, main agents, subagents, not chats. |
| `search_documents` | search projection | map to source item | Search indexes canonical items; not canonical truth. |
| `searchability_audit` | check rows | `check:{root}:{lane}` | Convert into `item_checks` or summary items. |
| `switchboard_task_ledger` | `task` | `task:{duplicate_key/task_row_id}` | Relate to company/project/service/bric where possible. |
| Bric registry row | `bric` | `bric:{brick_id}` | Relations show dependencies and usage. |
| Company/project tree | `company`, `project`, `service` | source IDs | Task ledger joins here. |
| Agent Ops docs | `agentops_note` | section hash | Merge docs; avoid scattered active `.md`. |
| Finance provider summary | `finance_summary` | period/hash | Derived only. Raw DB never leaves provider. |
| pratikr receiver export | export record | `export:{item_id}:pratikr` | Only from `item_exports`. |

## 8. Implementation Landlines

### Landline 1: Canonical schema only

Touch:

- `runtime/services/suite_read_api.py`
- tests only if needed

Do:

- Add `_create_canonical_schema(conn)`.
- Call it inside `_create_schema(conn)`.
- Add stale checks for canonical tables and core columns.
- Add DBeaver views.
- No UI changes.
- No old table deletion.

Acceptance:

```bash
python -m py_compile runtime/services/suite_read_api.py
rm -f runtime/suite-v1.5.sqlite3
./start.sh reload
sqlite3 runtime/suite-v1.5.sqlite3 ".tables"
sqlite3 runtime/suite-v1.5.sqlite3 "PRAGMA foreign_key_list(item_text);"
sqlite3 runtime/suite-v1.5.sqlite3 "SELECT name FROM sqlite_master WHERE type='view' AND name LIKE 'v_%';"
```

### Landline 2: Backfill canonical items

Touch:

- `runtime/services/suite_read_api.py`

Do:

- Backfill items from existing source/projection tables.
- Do not change UI.
- Every item gets text/link/event/check rows where possible.
- Rebuild `item_text_fts`.

Acceptance:

```bash
sqlite3 runtime/suite-v1.5.sqlite3 "SELECT item_type, COUNT(*) FROM items GROUP BY item_type;"
sqlite3 runtime/suite-v1.5.sqlite3 "SELECT * FROM v_items_join_map LIMIT 10;"
```

### Landline 3: Task ledger joins

Touch:

- `runtime/services/suite_read_api.py`
- `switchboard/ui/app.py` only if required for wording, no design changes

Do:

- Create canonical `task` items for task ledger rows.
- Match tasks to company/project/service/bric items.
- Add `item_relations` rows.
- Keep `/api/switchboard/task-ledger` route.
- Add fields: `item_id`, `matched_company_item_id`, `matched_project_item_id`, `matched_bric_item_id`, `plain_status`, `plain_reason`.

Acceptance:

```bash
curl -fsS http://127.0.0.1:8790/api/switchboard/task-ledger | python -m json.tool >/tmp/task-ledger.json
python - <<'PY'
import json
p=json.load(open('/tmp/task-ledger.json'))
assert 'rows' in p
for row in p['rows'][:10]:
    assert 'item_id' in row
    assert 'title' in row
    assert 'summary' in row
print('task ledger canonical payload ok')
PY
```

### Landline 4: Retire pull bundles and add GitHub bridge status

Touch:

- `suite-data-gate.json`
- `runtime/services/suite_read_api.py`

Do:

- Hide or retire `pull_bundles`.
- Do not add pull bundle replacement UI.
- Add `github_bridge` as status/check concept if needed.
- Use GitHub CLI for actual GitHub interaction checks.
- GitHub bridge reports status only unless explicitly approved.

Acceptance:

```bash
gh auth status
gh repo view Pratikreddy/suite --json name,owner,defaultBranchRef
curl -fsS http://127.0.0.1:8790/api/status | python -m json.tool >/tmp/status.json
```

### Landline 5: Merge Agent Ops docs

Touch:

- `runtime/services/suite_bootstrap.py`
- `suite-data-gate.json`
- `agent-ops/AGENT_OPS.md`
- `agent-ops/MISTAKES.md`
- `agent-ops/NOTES.jsonl`

Do:

- Keep active human-facing Agent Ops files at max five.
- `AGENT_OPS.md` becomes entry/status/manual.
- `MISTAKES.md` becomes concise guardrails only.
- `NOTES.jsonl` receives agent completion reasoning notes.
- Old research/start/insultbench content is merged or archived as records.

Target active files:

1. `agent-ops/AGENT_OPS.md`
2. `agent-ops/MISTAKES.md`
3. `agent-ops/NOTES.jsonl`
4. `agent-ops/canonical-edits/suite-edit-log.jsonl`
5. `agent-ops/generated/agent-timestamps.jsonl`

Acceptance:

```bash
find agent-ops -maxdepth 1 -type f -name '*.md' -print
python runtime/services/suite_bootstrap.py agent-ops-status | python -m json.tool
```

### Landline 6: Newspaper rich payload, no UI design change

Touch:

- `runtime/services/suite_read_api.py`

Do:

- Keep `/api/search/newspaper` route.
- Keep existing section keys.
- Feed richer canonical item data.
- Add fields: `item_id`, `body_preview`, `source_label`, `why_this_matters`, `privacy`, `rating`.
- X and meeting cards should show readable private summaries where policy allows.
- Agent Ops cards should show concise operational summaries, not giant pasted bodies.

Acceptance:

```bash
curl -fsS 'http://127.0.0.1:8790/api/search/newspaper?limit=8' | python -m json.tool >/tmp/newspaper.json
python - <<'PY'
import json
p=json.load(open('/tmp/newspaper.json'))
assert p['sections']
for sec in p['sections']:
    for card in sec.get('cards', []):
        assert 'title' in card
        assert 'summary' in card
        assert 'rating' in card
        assert card.get('summary') or card.get('body_preview') or card.get('article_text')
print('newspaper rich payload ok')
PY
```

### Landline 7: Deployable node profile and access checker

Touch:

- `runtime/services/suite_read_api.py`
- `start.sh`
- `documentation/node-profile-example.json`

Do:

- Add example node profile.
- Add local/main/worker node identity model.
- Add password/access checker plan or implementation.
- Add GitHub CLI status to health/check output.
- Keep local defaults working.

Node profile fields:

```json
{
  "schema_version": "suite-node-profile-v1",
  "node_id": "suite-node-name",
  "node_role": "main_or_worker",
  "host": "127.0.0.1",
  "ports": {"read_api": 8790, "switchboard_ui": 8787, "palimpsest_ui": 8788},
  "storage": {"engine": "sqlite", "path": "runtime/suite-v1.5.sqlite3"},
  "access_control": {"mode": "password_required_for_non_local", "configured_from_environment": true},
  "github": {"cli_required": true, "allowed_remote_owner": "Pratikreddy", "allowed_repos": ["suite", "pratikr"]},
  "exports": {"allow_public_export": false, "receiver_repo": "Pratikreddy/pratikr"}
}
```

Acceptance:

```bash
./start.sh status
curl -fsS http://127.0.0.1:8790/api/health | python -m json.tool
```

## 9. Hard Caps

| Area | Cap |
|---|---:|
| Switchboard active human-facing docs/files | 5 |
| Agent Ops active human-facing docs/files | 5 |
| Canonical product DB tables | 8 |
| Runtime/debug DB tables | 4 |
| Files touched per landline | 4 |
| Entire active Suite product code | 40,000 nonblank noncomment LOC |
| Switchboard active product code target | 12,000 LOC |
| Switchboard absolute ceiling | 15,000 LOC |
| Single Python file soft cap | 1,200 LOC |
| Single Python file hard cap | 1,800 LOC |
| New code per landline soft cap | 300 LOC |

Before and after Switchboard/Agent Ops work, agents must capture code-line status.

## 10. Naming Rules

Use simple names.

Good:

- `items`
- `item_text`
- `item_links`
- `item_relations`
- `item_events`
- `item_exports`

Bad:

- long technical projection names
- versioned table names without need
- source-specific random top-level tables
- table names that require a senior backend developer to decode

Columns should read like English:

- `item_title`
- `item_summary`
- `happened_at`
- `source_name`
- `privacy_level`
- `body_preview`
- `why_this_matters`

## 11. Export Direction

Data direction:

```text
private providers -> Suite/Palimpsest annotation/search/newspaper -> curated export -> pratikr website receiver
```

Rules:

- `pratikr` receives only `item_exports` records with target `pratikr` and state `ready` or `exported`.
- Finance provider sends derived summaries only.
- Website never receives raw Palimpsest, assistant, meeting, or finance payloads.
- GitHub carries code, docs, schemas, tests, reviewed summaries, and public-safe exports only.

## 12. GitHub CLI Bridge

Use GitHub CLI as the Git bridge. Do not rebuild pull bundles.

Allowed checks:

```bash
gh auth status
gh repo view Pratikreddy/suite
gh pr status
gh run list --limit 5
```

Before any GitHub operation, agents must run:

```bash
gh auth status
git remote -v
git branch --show-current
git status --short
```

Stop if the account, owner, branch, or remote is wrong.

## 13. Node Deploy Requirements

A deployable node must expose:

- `node_id`
- `node_role`
- `storage.path`
- `db_exists`
- `canonical_schema_ok`
- `github_cli_ok`
- `access_checker_configured`
- `export_allowed`
- `private_payload_git_block_ok`

If the server is not local-only, private endpoints require the access checker. No exceptions.

## 14. Reasoning Note Required After Every Landline

Append one JSON line to `agent-ops/NOTES.jsonl` or the approved canonical note sink:

```json
{
  "schema_version": "suite-agent-note-v1",
  "finished_at": "YYYY-MM-DDTHH:MM:SS+05:30",
  "agent": "agent-name-or-id",
  "landline": "short-task-name",
  "changed_files": [],
  "what_changed": "plain English",
  "why": "plain English",
  "old_tables_touched": [],
  "canonical_tables_used": [],
  "privacy_risk": "none/private fields held/etc",
  "tests_run": [],
  "tests_passed": true,
  "open_concern": "none or exact blocker"
}
```

No reasoning note means the landline is not complete.

## 15. Stop Conditions

Agents must stop if:

- A change would redesign UI.
- More than four files are needed for one landline.
- A new source-specific table seems needed.
- Raw private payload would enter Git.
- Unique `item_id` mapping cannot be proved.
- DBeaver cannot show joins through `items.item_id`.
- Switchboard exceeds file/doc cap.
- Agent Ops exceeds file/doc cap.
- GitHub account/remote/branch is wrong.
- Server node would expose private endpoints without access control.

## 16. Done Definition

This reset is done only when:

1. DBeaver shows `items` as the clear central join table.
2. Every old major source has a canonical item mapping.
3. Unique indexes prevent duplicate source records.
4. Task ledger exposes `item_id` and matched relations where available.
5. Pull bundles are no longer visible as a product lane.
6. GitHub CLI bridge status exists.
7. Agent Ops docs are merged to max five active human-facing files.
8. Newspaper payload has rich clean data under existing UI.
9. Node deploy preflight exists for main/worker nodes.
10. No raw SQLite/private payload/finance DB is committed.
11. Every landline left a reasoning note.

## 17. First Builder Prompt

```text
You are working in /Users/p/Desktop/suite on branch suite.

Task: implement Landline 1 only from documentation/2026-06-14-suite-canonical-data-map-node-reset-plan.md.

Rules:
- Small surgical change only.
- No UI design changes.
- Do not delete old tables.
- Do not commit runtime SQLite databases.
- Do not touch pratikr.
- Do not touch finance provider.
- Add canonical schema, unique indexes, foreign keys, and DBeaver-readable views.
- Touch only runtime/services/suite_read_api.py and tests if absolutely needed.
- After finishing, append one reasoning note in the required format.

Acceptance:
- python -m py_compile runtime/services/suite_read_api.py passes.
- Fresh DB contains items, item_text, item_links, item_tags, item_relations, item_events, item_exports, item_checks.
- DBeaver can see foreign keys and unique indexes.
- Views v_items_join_map, v_item_relations_readable, v_newspaper_ready_items, v_export_gate exist.

Stop after Landline 1. Commit only the surgical change and the reasoning note.
```
