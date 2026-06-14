# Suite Canonical Data Map Reset Plan

Prepared: 2026-06-14 IST

Branch base: `0e6c0c229feeffc6bd773394be83905a0c113d38`

## Goal

Create one canonical data spine for Suite/Palimpsest.

Every meaningful thing becomes one row in `items`. Old source tables remain as source mirrors or compatibility feeds until migration is proven. Search, timeline, newspaper, finance summaries, agent activity, and pratikr exports must join through `items.item_id`.

No large refactor. No UI redesign first. No table confetti.

## Repo roles

| Repo | Branch | Role | Rule |
| --- | --- | --- | --- |
| `Pratikreddy/suite` | `suite` | private source/control repo | owns canonical item spine |
| `Pratikreddy/pratikr` | `main` | website receiver | receives only curated exports |
| `Pratikreddy/personal-finance-dashbord-for-union-bacnk-users` | `pro-review` | private finance provider | sends derived summaries only |

Finance blocker: `.gitignore` currently contains:

```gitignore
data/*
!data/app.db
```

That means `data/app.db` is intentionally tracked. This must be reversed or isolated before finance becomes a Palimpsest provider. Raw bank SQLite does not go to website, public repos, or normal review commits.

## Canonical rule

```text
source row -> canonical item -> search/timeline/newspaper/export views
```

Never:

```text
source row -> random product table -> random UI route -> search somehow maybe
```

## Allowed new tables

Only these are allowed:

1. `items` - one row per meaningful thing.
2. `item_runtime` - temporary job/run state only.
3. `items_fts` - generated search cache only.

## Canonical DDL

```sql
CREATE TABLE IF NOT EXISTS items (
    item_id TEXT PRIMARY KEY,
    item_type TEXT NOT NULL,
    title TEXT NOT NULL,
    short_text TEXT NOT NULL DEFAULT '',
    full_text TEXT NOT NULL DEFAULT '',
    search_text TEXT NOT NULL DEFAULT '',
    happened_at TEXT NOT NULL DEFAULT '',
    collected_at TEXT NOT NULL DEFAULT '',
    source_name TEXT NOT NULL,
    source_kind TEXT NOT NULL DEFAULT '',
    source_id TEXT NOT NULL DEFAULT '',
    source_path TEXT NOT NULL DEFAULT '',
    open_target TEXT NOT NULL DEFAULT '',
    external_url TEXT NOT NULL DEFAULT '',
    parent_item_id TEXT NOT NULL DEFAULT '',
    thread_item_id TEXT NOT NULL DEFAULT '',
    project_key TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    annotation_status TEXT NOT NULL DEFAULT 'needs_review',
    rating INTEGER NOT NULL DEFAULT 0,
    privacy_level TEXT NOT NULL DEFAULT 'private',
    held_fields_json TEXT NOT NULL DEFAULT '[]',
    tags_json TEXT NOT NULL DEFAULT '[]',
    people_json TEXT NOT NULL DEFAULT '[]',
    refs_json TEXT NOT NULL DEFAULT '[]',
    numbers_json TEXT NOT NULL DEFAULT '{}',
    source_meta_json TEXT NOT NULL DEFAULT '{}',
    export_state TEXT NOT NULL DEFAULT 'blocked',
    export_target TEXT NOT NULL DEFAULT '',
    export_text TEXT NOT NULL DEFAULT '',
    export_reason TEXT NOT NULL DEFAULT '',
    exported_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK (item_type IN (
        'tweet', 'tweet_comment', 'meeting', 'meeting_summary',
        'agent_session', 'agent_event', 'agent_usage',
        'task', 'project', 'document',
        'finance_summary', 'finance_month', 'finance_alert',
        'source_status', 'calendar_day', 'newspaper_card',
        'public_export', 'note', 'unknown'
    )),
    CHECK (rating BETWEEN 0 AND 5),
    CHECK (privacy_level IN ('private', 'internal', 'public_safe')),
    CHECK (annotation_status IN ('needs_review', 'auto_summary', 'reviewed', 'rejected')),
    CHECK (export_state IN ('blocked', 'candidate', 'approved', 'exported'))
);

CREATE INDEX IF NOT EXISTS idx_items_type_time ON items(item_type, happened_at);
CREATE INDEX IF NOT EXISTS idx_items_source ON items(source_name, source_kind, source_id);
CREATE INDEX IF NOT EXISTS idx_items_privacy_export ON items(privacy_level, export_state, export_target);
CREATE INDEX IF NOT EXISTS idx_items_project ON items(project_key, happened_at);
CREATE INDEX IF NOT EXISTS idx_items_parent ON items(parent_item_id);
CREATE INDEX IF NOT EXISTS idx_items_thread ON items(thread_item_id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_items_source_unique
ON items(source_name, source_kind, source_id)
WHERE source_id != '';
```

```sql
CREATE TABLE IF NOT EXISTS item_runtime (
    item_id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    runtime_key TEXT NOT NULL,
    runtime_state TEXT NOT NULL DEFAULT 'running',
    note TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (item_id, run_id, runtime_key),
    FOREIGN KEY (item_id) REFERENCES items(item_id)
);
```

```sql
CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
    item_id UNINDEXED,
    title,
    short_text,
    full_text,
    search_text,
    tags
);
```

## Compatibility views

```sql
CREATE VIEW IF NOT EXISTS v_items_timeline AS
SELECT item_id, substr(happened_at, 1, 10) AS event_date, happened_at AS event_at,
       item_type, title, short_text AS detail, status, source_name, source_kind,
       source_id, source_path, open_target, external_url, tags_json, numbers_json,
       privacy_level, annotation_status, rating
FROM items
WHERE status != 'deleted'
ORDER BY happened_at DESC, item_id DESC;
```

```sql
CREATE VIEW IF NOT EXISTS v_items_search AS
SELECT item_id, item_type, title, short_text, full_text, search_text, happened_at,
       source_name, source_kind, source_id, source_path, open_target, external_url,
       tags_json, refs_json, privacy_level, held_fields_json, annotation_status, rating
FROM items
WHERE status = 'active';
```

```sql
CREATE VIEW IF NOT EXISTS v_pratikr_export AS
SELECT item_id, item_type, title, COALESCE(NULLIF(export_text, ''), short_text) AS text,
       happened_at, tags_json, refs_json, export_reason, exported_at
FROM items
WHERE privacy_level = 'public_safe'
  AND export_state IN ('approved', 'exported')
  AND export_target = 'pratikr'
  AND COALESCE(NULLIF(export_text, ''), short_text) != '';
```

## Stable ID helper

```python
from __future__ import annotations

import hashlib
import re


def clean_key(value: str) -> str:
    text = re.sub(r"[^a-zA-Z0-9_:-]+", "-", str(value or "").strip())
    return text.strip("-").lower() or "unknown"


def item_id_for(source_name: str, source_kind: str, source_id: str, happened_at: str = "") -> str:
    readable = clean_key(source_kind or source_name)[:24]
    raw = "|".join([source_name or "", source_kind or "", source_id or "", happened_at or ""])
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return f"item_{readable}_{digest}"
```

## Old-to-new map

| Source | New item type | Readable fields | Held fields |
| --- | --- | --- | --- |
| `timeline_activities` meeting rows | `meeting` | title, short_text, happened_at, open_target | raw transcript/audio/video |
| `timeline_activities` X rows | `tweet` | title, short_text, happened_at, external_url | cookies/raw JSON/screenshots/public export |
| `timeline_activities` AI rows | `agent_event` or `agent_usage` | agent summary, token/message numbers | raw messages/session payloads |
| `search_documents` | generated compatibility only | none as truth | do not treat as canonical |
| `searchability_audit` | generated compatibility only | audit status | not product truth |
| `switchboard_task_ledger` | `task` | title, short_text, project_key | private notes |
| meeting manifests | `meeting_summary` | what was discussed | raw transcript held |
| X/Twitter `posts` | `tweet` | private tweet text where allowed | public blocked by default |
| X/Twitter `comments` | `tweet_comment` | private comment text where allowed | public blocked by default |
| assistant usage index | `agent_session`, `agent_event`, `agent_usage` | session summary and counts | raw chats |
| finance provider | `finance_summary`, `finance_month`, `finance_alert` | derived category/balance/trend summary | raw DB/PDF/account numbers |
| pratikr receiver | `public_export` via `v_pratikr_export` | approved export text | anything private |

## Agent landlines

Each landline is one small commit.

### Landline 00 - plan only

Allowed file: this document.

Done when no product code and no DB files changed.

### Landline 01 - local schema inventory

Add `documentation/2026-06-14-suite-canonical-schema-inventory.md`.

Run:

```bash
sqlite3 runtime/suite-v1.sqlite3 ".tables"
sqlite3 runtime/suite-v1.sqlite3 "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;"
```

Record each table as `canonical`, `source mirror`, `generated cache`, or `runtime only`.

### Landline 02 - add canonical schema only

Touch only `runtime/services/suite_read_api.py` and focused schema tests.

```python
def _create_canonical_items_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(CANONICAL_ITEMS_DDL)
```

Done when new tables/views exist and existing APIs still work.

### Landline 03 - backfill timeline rows

```python
def backfill_timeline_activities_to_items(conn: sqlite3.Connection) -> int:
    count = 0
    for row in conn.execute("SELECT * FROM timeline_activities"):
        stream = str(row["stream"] or "unknown")
        source_id = str(row["source_record_id"] or row["id"])
        item_type = {"x": "tweet", "meeting": "meeting", "ai_chat": "agent_event"}.get(stream, "unknown")
        upsert_item(conn, {
            "item_id": item_id_for("timeline_activities", stream, source_id, str(row["event_at"] or row["event_date"] or "")),
            "item_type": item_type,
            "title": row["title"],
            "short_text": row["detail"],
            "happened_at": row["event_at"] or row["event_date"],
            "collected_at": row["collected_at"],
            "source_name": "timeline_activities",
            "source_kind": stream,
            "source_id": source_id,
            "source_path": row["source_path"],
            "open_target": row["open_target"],
            "external_url": row["external_url"],
            "tags_json": row["tags_json"],
            "numbers_json": {
                "token_count": int(row["token_count"] or 0),
                "message_count": int(row["message_count"] or 0),
                "word_count": int(row["word_count"] or 0),
            },
            "privacy_level": "private",
            "export_state": "blocked",
        })
        count += 1
    return count
```

### Landline 04 - backfill Switchboard tasks

Map `switchboard_task_ledger` to `item_type = 'task'`. Populate `project_key` where known. Keep Brickboard rows scoped correctly.

### Landline 05 - private X text enrichment

Private `tweet` items may include allowed text in `full_text`. Public export stays blocked. Do not copy cookies, sessions, screenshots, or raw JSON.

### Landline 06 - meeting summary enrichment

Meeting items must show what was discussed. Raw transcripts stay held unless opened through private detail endpoints.

### Landline 07 - search from items

```python
def rebuild_items_fts(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM items_fts")
    conn.execute(
        """
        INSERT INTO items_fts(item_id, title, short_text, full_text, search_text, tags)
        SELECT item_id, title, short_text, full_text, search_text, tags_json
        FROM items
        WHERE status = 'active'
        """
    )
```

Search must answer what an item is about, not just where metadata lives.

### Landline 08 - newspaper from items

`/api/search/newspaper` reads from `items`. Sections are dynamic. Cards include `annotation_status` and `rating`. Rejected cards are hidden.

### Landline 09 - finance derived summaries only

Finance emits only `finance_summary`, `finance_month`, and `finance_alert` items. Raw bank DB and raw transactions stay out of Suite/pratikr.

### Landline 10 - pratikr export gate

Export reads only from `v_pratikr_export`. Export fails closed if privacy fields are missing.

```json
{
  "schema_version": "suite-pratikr-curated-export-v1",
  "generated_at": "2026-06-14T00:00:00+05:30",
  "source": "suite.items",
  "items": []
}
```

## Required reasoning note

Every agent commit must include:

```md
## Reasoning Note

- Landline:
- Status:
- What changed:
- Why it changed:
- Files touched:
- Old tables read:
- Canonical item rule used:
- New tables created:
- Privacy risk:
- Raw payload copied: no
- SQLite DB committed: no
- Tests run:
- Result:
- Open concern:
```

No note, no merge.

## Tests to add

```python
def test_canonical_items_schema_exists(conn):
    names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'view')")}
    assert "items" in names
    assert "item_runtime" in names
    assert "items_fts" in names
    assert "v_items_timeline" in names
    assert "v_items_search" in names
    assert "v_pratikr_export" in names
```

```python
def test_items_have_human_text(conn):
    rows = conn.execute("SELECT item_id, title, short_text, full_text, search_text FROM items WHERE status = 'active' LIMIT 100").fetchall()
    assert rows
    for row in rows:
        assert row["item_id"]
        assert row["title"].strip()
        assert (row["short_text"] or row["full_text"] or row["search_text"]).strip()
```

```python
def test_no_runtime_sqlite_files_are_tracked(repo_root):
    import subprocess
    forbidden = {"runtime/suite-v1.sqlite3", "runtime/suite-v1-discovery.sqlite3", "runtime/twitter/db/twit.db", "data/app.db"}
    tracked = set(subprocess.check_output(["git", "ls-files"], cwd=repo_root, text=True).splitlines())
    assert forbidden.isdisjoint(tracked)
```

## Hard stops

Stop the agent if it:

- Deletes old tables before compatibility is proven.
- Moves UI first.
- Adds product tables outside `items`, `item_runtime`, `items_fts`.
- Commits runtime DBs.
- Copies raw bank data to Suite or pratikr.
- Sends private tweets, transcripts, assistant messages, cookies, tokens, or raw payloads to pratikr.
- Calls metadata-only search done.
- Calls newspaper done before it is dynamic, annotated, and rating-aware.

## Final mental model

```sql
SELECT item_type, COUNT(*)
FROM items
GROUP BY item_type
ORDER BY COUNT(*) DESC;
```

```sql
SELECT title, short_text, happened_at, source_name, privacy_level, export_state
FROM items
ORDER BY happened_at DESC
LIMIT 50;
```

One table spine. Source machinery behind it. Humans and agents should not need to spelunk through every extractor table like database raccoons.
