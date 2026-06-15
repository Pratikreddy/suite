# Suite Canonical Data Map Reset Plan

Prepared: 2026-06-14 IST  
Repo: `Pratikreddy/suite`  
Branch: `suite`  
Verified base commit: `e49cb3bfcd81ff25337ec38afd2cd6b7939b847d`

## 0. What this document is

This is the single planning document for resetting the Suite / Palimpsest data map.

This commit is documentation only. Do not edit product code in the same commit as this plan.

The goal is simple:

> Every meaningful thing becomes one row in `items`.

Tweet? One item.  
Meeting? One item.  
Finance summary? One item.  
Agent session? One item.  
Switchboard task? One item.  
Search result? Not a separate thing. It is a view over an item.  
Timeline row? Not a separate thing. It is a view over an item.  
Newspaper card? Not a separate thing. It is a curated view over an item.

The old shape makes a human open DBeaver and hate computers. The new shape must make a human open DBeaver and understand the system in under five minutes.

## 1. Problem statement in plain English

Current Suite data is scattered across product-facing projection tables:

- `timeline_activities`
- `search_documents`
- `search_documents_fts`
- `searchability_audit`
- `switchboard_task_ledger`
- `payloads`
- `lanes`
- `meta`
- `code_metrics`
- `uptime_samples`

Some of those are useful runtime/status internals. The problem is that Palimpsest content, search, newspaper, source refs, tasks, meetings, X posts, and agent activity do not share one obvious human-readable spine.

That creates three failures:

1. Humans cannot understand the data map.
2. Small agents keep adding side tables because there is no canonical table to obey.
3. Search/newspaper/timeline drift into separate products instead of separate views of the same item.

## 2. Inspected current code facts

Inspection was against `runtime/services/suite_read_api.py` on branch `suite`.

Current build flow:

```python
_create_schema(conn)
_clear_rows(conn)
_insert_meta(conn, cfg)
_insert_lanes(conn, cfg)
_insert_payloads(conn, cfg)
_insert_timeline_activities(conn)
_insert_code_metrics(conn)
_insert_switchboard_task_ledger(conn)
_insert_search_documents(conn)
_insert_searchability_audit(conn)
```

Current important behavior:

- `timeline_activities` is the daily Palimpsest activity table.
- `search_documents` is the search projection.
- `search_documents_fts` is the full-text-search index.
- `switchboard_task_ledger` is a task projection.
- `searchability_audit` is a lane-level searchability report.
- Newspaper currently reads from `search_documents` and builds cards dynamically.
- X newspaper cards can pull readable post text from the local Twit DB via `posts` + `post_versions`.
- Meeting newspaper cards can read meeting breakdown or transcript text.
- Raw private payloads are intentionally not committed.

The good news: the code already has projections and privacy instincts.

The bad news: the data model is table-first instead of item-first. Naturally, the database now looks like someone dropped a filing cabinet down a staircase.

## 3. Non-negotiable target rule

All meaningful data must map to this:

```text
items.item_id
```

If a source cannot explain how its records become `items.item_id`, it is not allowed to add a new top-level table.

Allowed persistent content tables after the reset:

1. `items`
2. `item_runtime`, only for strict temporary runtime/debug state

Allowed compatibility objects during migration:

- Views with old names or `v_` names.
- Rebuildable runtime indexes only if approved.
- Legacy tables until their landline removes or replaces them.

Not allowed:

- New source-specific product tables.
- Raw SQLite payload dumps in Git.
- Raw bank DB or bank payloads in Suite or `pratikr`.
- Treating metadata-only search as useful search.

## 4. Canonical naming rules

Use names a non-database person can read.

Bad names:

```text
root_key
lane_key
doc_id
payload_json
fts
source_record_id
```

Allowed only at old compatibility edges.

Preferred names:

```text
item_id
major_area
minor_area
stream_name
item_type
item_title
item_summary
item_text
item_date
item_time
source_name
source_id
privacy_level
review_state
rating
export_state
```

Plain-language meaning:

| Name | Meaning |
|---|---|
| `major_area` | Big bucket: `palimpsest`, `agent_ops`, `switchboard`, `finance`, `website` |
| `minor_area` | Smaller bucket: `x_scraper`, `meeting_transcriber`, `ai_chat_ingest`, `task_ledger` |
| `stream_name` | Timeline stream: `x`, `meeting`, `ai_chat`, `task`, `finance` |
| `item_type` | Human thing type: `tweet`, `meeting`, `agent_session`, `task`, `finance_summary` |
| `item_text` | The readable body that search/newspaper needs |
| `safe_extra_json` | Small safe facts only, not raw payloads |
| `hidden_fields_json` | Names of private fields deliberately not copied |

## 5. Final canonical SQLite DDL

Agents must add this schema first. Do not delete old tables in the same landline.

```sql
CREATE TABLE IF NOT EXISTS items (
    item_id TEXT PRIMARY KEY,

    major_area TEXT NOT NULL DEFAULT 'palimpsest',
    minor_area TEXT NOT NULL DEFAULT '',
    stream_name TEXT NOT NULL DEFAULT '',
    item_type TEXT NOT NULL,

    item_title TEXT NOT NULL DEFAULT 'Untitled',
    item_summary TEXT NOT NULL DEFAULT '',
    item_text TEXT NOT NULL DEFAULT '',

    item_date TEXT NOT NULL DEFAULT '',
    item_time TEXT NOT NULL DEFAULT '',

    source_name TEXT NOT NULL DEFAULT '',
    source_table TEXT NOT NULL DEFAULT '',
    source_id TEXT NOT NULL DEFAULT '',
    source_path TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    open_target TEXT NOT NULL DEFAULT '',
    source_hash TEXT NOT NULL DEFAULT '',

    parent_item_id TEXT NOT NULL DEFAULT '',
    thread_item_id TEXT NOT NULL DEFAULT '',
    project_name TEXT NOT NULL DEFAULT '',

    person_names_json TEXT NOT NULL DEFAULT '[]',
    place_names_json TEXT NOT NULL DEFAULT '[]',
    tag_names_json TEXT NOT NULL DEFAULT '[]',
    number_facts_json TEXT NOT NULL DEFAULT '{}',
    safe_extra_json TEXT NOT NULL DEFAULT '{}',
    hidden_fields_json TEXT NOT NULL DEFAULT '[]',

    privacy_level TEXT NOT NULL DEFAULT 'private'
        CHECK (privacy_level IN ('private', 'sensitive', 'public_candidate', 'public')),

    review_state TEXT NOT NULL DEFAULT 'unreviewed'
        CHECK (review_state IN ('unreviewed', 'auto_readable', 'human_reviewed', 'blocked')),

    rating INTEGER NOT NULL DEFAULT 0
        CHECK (rating >= 0 AND rating <= 5),

    export_state TEXT NOT NULL DEFAULT 'blocked'
        CHECK (export_state IN ('blocked', 'candidate', 'approved', 'exported')),

    export_target TEXT NOT NULL DEFAULT '',

    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    last_seen_at TEXT NOT NULL DEFAULT (datetime('now')),
    deleted_at TEXT NOT NULL DEFAULT ''
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_items_source_unique
ON items(source_name, source_table, source_id)
WHERE source_name <> '' AND source_id <> '';

CREATE INDEX IF NOT EXISTS idx_items_date_type
ON items(item_date, item_type);

CREATE INDEX IF NOT EXISTS idx_items_major_minor
ON items(major_area, minor_area, item_date);

CREATE INDEX IF NOT EXISTS idx_items_stream_date
ON items(stream_name, item_date);

CREATE INDEX IF NOT EXISTS idx_items_review_rating
ON items(review_state, rating, item_date);

CREATE INDEX IF NOT EXISTS idx_items_export
ON items(export_state, export_target, privacy_level);

CREATE INDEX IF NOT EXISTS idx_items_parent
ON items(parent_item_id, thread_item_id);
```

Strict runtime table:

```sql
CREATE TABLE IF NOT EXISTS item_runtime (
    runtime_id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL,
    run_name TEXT NOT NULL DEFAULT '',
    runtime_state TEXT NOT NULL DEFAULT 'running'
        CHECK (runtime_state IN ('running', 'done', 'failed', 'expired')),
    runtime_note TEXT NOT NULL DEFAULT '',
    detail_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at TEXT NOT NULL DEFAULT '',
    expires_at TEXT NOT NULL DEFAULT '',
    FOREIGN KEY(item_id) REFERENCES items(item_id)
);

CREATE INDEX IF NOT EXISTS idx_item_runtime_item
ON item_runtime(item_id, runtime_state);

CREATE INDEX IF NOT EXISTS idx_item_runtime_expiry
ON item_runtime(expires_at);
```

Runtime cleanup rule:

```sql
DELETE FROM item_runtime
WHERE expires_at <> ''
  AND expires_at < datetime('now');
```

## 6. Compatibility views

Old callers should be moved carefully. First add views so agents can compare outputs without rewriting the UI in one slapdash mega-refactor.

Timeline compatibility:

```sql
CREATE VIEW IF NOT EXISTS v_timeline_activities AS
SELECT
    item_id AS source_record_id,
    item_date AS event_date,
    item_time AS event_at,
    stream_name AS stream,
    item_title AS title,
    item_summary AS detail,
    review_state AS status,
    source_name AS source_ref,
    source_path,
    source_id,
    open_target,
    source_url AS external_url,
    last_seen_at AS collected_at,
    tag_names_json AS tags_json,
    0 AS token_count,
    0 AS input_token_count,
    0 AS output_token_count,
    0 AS tool_token_count,
    0 AS thinking_token_count,
    0 AS other_token_count,
    0 AS word_count,
    '' AS model,
    0 AS message_count,
    0 AS is_archived,
    '' AS token_source,
    item_type AS source_type,
    item_type AS record_kind,
    '' AS role,
    '' AS model_source,
    thread_item_id AS thread_key,
    '' AS agent_kind,
    '' AS agent_nickname,
    parent_item_id AS parent_thread_id,
    0 AS input_messages,
    0 AS output_messages
FROM items
WHERE deleted_at = '';
```

Search compatibility:

```sql
CREATE VIEW IF NOT EXISTS v_search_documents AS
SELECT
    item_id AS doc_id,
    major_area AS root_key,
    minor_area AS lane_key,
    item_type AS kind,
    stream_name AS stream,
    item_date AS event_date,
    item_time AS event_at,
    item_title AS title,
    CASE
        WHEN item_summary <> '' THEN item_summary
        ELSE substr(item_text, 1, 1000)
    END AS summary,
    review_state AS status,
    source_name AS source_ref,
    source_path,
    source_id AS source_record_id,
    open_target,
    source_url AS external_url,
    '[]' AS media_refs_json,
    '["item_title","item_summary","item_text","tag_names"]' AS searchable_fields_json,
    hidden_fields_json AS held_fields_json,
    tag_names_json AS tags_json,
    safe_extra_json AS metadata_json
FROM items
WHERE deleted_at = '';
```

Export compatibility:

```sql
CREATE VIEW IF NOT EXISTS v_pratikr_exports AS
SELECT
    item_id,
    item_type,
    item_title,
    item_summary,
    item_text,
    item_date,
    source_name,
    source_url,
    tag_names_json,
    safe_extra_json
FROM items
WHERE deleted_at = ''
  AND export_state = 'approved'
  AND export_target = 'pratikr'
  AND privacy_level IN ('public_candidate', 'public');
```

## 7. Old-to-new mapping

| Old thing | New item mapping | Notes |
|---|---|---|
| `timeline_activities` | `items` with `major_area='palimpsest'` | Timeline becomes a view over items. |
| X post rows | `item_type='tweet'`, `stream_name='x'`, `minor_area='x_scraper'` | `item_text` stores allowed private tweet text. No cookies/screenshots. |
| Meeting rows | `item_type='meeting'`, `stream_name='meeting'`, `minor_area='meeting_transcriber'` | `item_text` stores readable meeting summary, not full raw transcript by default. |
| AI chat rows | `item_type='agent_session'`, `stream_name='ai_chat'`, `minor_area='ai_chat_ingest'` | Prefer session-level rows. Token receipts are not default human items. |
| `switchboard_task_ledger` | `item_type='task'`, `major_area='switchboard'`, `minor_area='task_ledger'` | Task title/summary become item title/summary. |
| `search_documents` | View over `items` | Search is not separate product data. |
| `search_documents_fts` | Rebuildable runtime index only if approved | It is an index, not source data. |
| `searchability_audit` | `item_type='readiness_note'` or view | Do not make it the human content source. |
| `payloads` | Runtime/source cache only | Raw payload JSON must not become user-facing data. |
| `lanes` | Runtime/config or `readiness_note` items | Keep while status page needs it. Do not use it as content memory. |
| `meta` | Runtime/config | Not a Palimpsest memory table. |
| `code_metrics` | `item_type='system_metric'` if shown to humans | Otherwise runtime only. |
| `uptime_samples` | Runtime only | Do not mix uptime with memory/search/newspaper content. |
| Finance summaries | `item_type='finance_summary'`, `major_area='finance'` | Derived summaries only. Raw bank DB never leaves finance provider. |
| `pratikr` website data | `v_pratikr_exports` | Website receives approved rows only. |

## 8. Agent landlines

Each landline must be a small commit. No mega-refactors. No heroic garbage.

### Landline 0: Schema inventory freeze

Goal: record the current database shape before touching code.

Files to create:

- `documentation/schema-inventory/2026-06-14-current-suite-schema.md`

Commands for the local agent:

```bash
sqlite3 runtime/suite-v1.5.sqlite3 ".tables"
sqlite3 runtime/suite-v1.5.sqlite3 "SELECT name, type FROM sqlite_master ORDER BY type, name;"
sqlite3 runtime/suite-v1.5.sqlite3 "PRAGMA table_info(timeline_activities);"
sqlite3 runtime/suite-v1.5.sqlite3 "PRAGMA table_info(search_documents);"
sqlite3 runtime/suite-v1.5.sqlite3 "PRAGMA table_info(switchboard_task_ledger);"
sqlite3 runtime/suite-v1.5.sqlite3 "PRAGMA table_info(searchability_audit);"
```

Acceptance:

- Document has table list.
- Document has row counts.
- Document says raw DB is not committed.
- No product code changed.

### Landline 1: Add canonical schema only

Goal: add `items` and `item_runtime` to `_create_schema`.

File to edit:

- `runtime/services/suite_read_api.py`

Add helper:

```python
def _create_canonical_item_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS items (
            item_id TEXT PRIMARY KEY,
            major_area TEXT NOT NULL DEFAULT 'palimpsest',
            minor_area TEXT NOT NULL DEFAULT '',
            stream_name TEXT NOT NULL DEFAULT '',
            item_type TEXT NOT NULL,
            item_title TEXT NOT NULL DEFAULT 'Untitled',
            item_summary TEXT NOT NULL DEFAULT '',
            item_text TEXT NOT NULL DEFAULT '',
            item_date TEXT NOT NULL DEFAULT '',
            item_time TEXT NOT NULL DEFAULT '',
            source_name TEXT NOT NULL DEFAULT '',
            source_table TEXT NOT NULL DEFAULT '',
            source_id TEXT NOT NULL DEFAULT '',
            source_path TEXT NOT NULL DEFAULT '',
            source_url TEXT NOT NULL DEFAULT '',
            open_target TEXT NOT NULL DEFAULT '',
            source_hash TEXT NOT NULL DEFAULT '',
            parent_item_id TEXT NOT NULL DEFAULT '',
            thread_item_id TEXT NOT NULL DEFAULT '',
            project_name TEXT NOT NULL DEFAULT '',
            person_names_json TEXT NOT NULL DEFAULT '[]',
            place_names_json TEXT NOT NULL DEFAULT '[]',
            tag_names_json TEXT NOT NULL DEFAULT '[]',
            number_facts_json TEXT NOT NULL DEFAULT '{}',
            safe_extra_json TEXT NOT NULL DEFAULT '{}',
            hidden_fields_json TEXT NOT NULL DEFAULT '[]',
            privacy_level TEXT NOT NULL DEFAULT 'private'
                CHECK (privacy_level IN ('private', 'sensitive', 'public_candidate', 'public')),
            review_state TEXT NOT NULL DEFAULT 'unreviewed'
                CHECK (review_state IN ('unreviewed', 'auto_readable', 'human_reviewed', 'blocked')),
            rating INTEGER NOT NULL DEFAULT 0
                CHECK (rating >= 0 AND rating <= 5),
            export_state TEXT NOT NULL DEFAULT 'blocked'
                CHECK (export_state IN ('blocked', 'candidate', 'approved', 'exported')),
            export_target TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            last_seen_at TEXT NOT NULL DEFAULT (datetime('now')),
            deleted_at TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS item_runtime (
            runtime_id TEXT PRIMARY KEY,
            item_id TEXT NOT NULL,
            run_name TEXT NOT NULL DEFAULT '',
            runtime_state TEXT NOT NULL DEFAULT 'running'
                CHECK (runtime_state IN ('running', 'done', 'failed', 'expired')),
            runtime_note TEXT NOT NULL DEFAULT '',
            detail_json TEXT NOT NULL DEFAULT '{}',
            started_at TEXT NOT NULL DEFAULT (datetime('now')),
            finished_at TEXT NOT NULL DEFAULT '',
            expires_at TEXT NOT NULL DEFAULT '',
            FOREIGN KEY(item_id) REFERENCES items(item_id)
        )
        """
    )
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_items_source_unique ON items(source_name, source_table, source_id) WHERE source_name <> '' AND source_id <> ''")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_date_type ON items(item_date, item_type)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_major_minor ON items(major_area, minor_area, item_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_stream_date ON items(stream_name, item_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_review_rating ON items(review_state, rating, item_date)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_export ON items(export_state, export_target, privacy_level)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_parent ON items(parent_item_id, thread_item_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_item_runtime_item ON item_runtime(item_id, runtime_state)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_item_runtime_expiry ON item_runtime(expires_at)")
```

Call it inside `_create_schema(conn)` before old table creation:

```python
def _create_schema(conn: sqlite3.Connection) -> None:
    _create_canonical_item_schema(conn)
    conn.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)")
```

Acceptance:

```bash
python3 -m py_compile runtime/services/suite_read_api.py
sqlite3 runtime/suite-v1.5.sqlite3 "PRAGMA table_info(items);"
sqlite3 runtime/suite-v1.5.sqlite3 "PRAGMA table_info(item_runtime);"
```

### Landline 2: Backfill items from existing projections

Goal: populate `items` after current old projections are built. This is surgical because it does not change UI reads yet.

File to edit:

- `runtime/services/suite_read_api.py`

Add imports if missing:

```python
import hashlib
```

Add helpers:

```python
def _stable_item_id(*parts: object) -> str:
    raw = "|".join(str(part or "") for part in parts)
    return f"item:{uuid.uuid5(uuid.NAMESPACE_URL, raw).hex}"


def _short_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8", errors="ignore")).hexdigest()[:24]


def _json_text(value: object, default: object) -> str:
    try:
        return json.dumps(value if value is not None else default, sort_keys=True)
    except TypeError:
        return json.dumps(default, sort_keys=True)
```

Add upsert:

```python
def _upsert_item(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    conn.execute(
        """
        INSERT INTO items(
            item_id, major_area, minor_area, stream_name, item_type,
            item_title, item_summary, item_text, item_date, item_time,
            source_name, source_table, source_id, source_path, source_url,
            open_target, source_hash, parent_item_id, thread_item_id, project_name,
            person_names_json, place_names_json, tag_names_json, number_facts_json,
            safe_extra_json, hidden_fields_json, privacy_level, review_state, rating,
            export_state, export_target, last_seen_at
        )
        VALUES(
            :item_id, :major_area, :minor_area, :stream_name, :item_type,
            :item_title, :item_summary, :item_text, :item_date, :item_time,
            :source_name, :source_table, :source_id, :source_path, :source_url,
            :open_target, :source_hash, :parent_item_id, :thread_item_id, :project_name,
            :person_names_json, :place_names_json, :tag_names_json, :number_facts_json,
            :safe_extra_json, :hidden_fields_json, :privacy_level, :review_state, :rating,
            :export_state, :export_target, datetime('now')
        )
        ON CONFLICT(item_id) DO UPDATE SET
            major_area=excluded.major_area,
            minor_area=excluded.minor_area,
            stream_name=excluded.stream_name,
            item_type=excluded.item_type,
            item_title=excluded.item_title,
            item_summary=excluded.item_summary,
            item_text=excluded.item_text,
            item_date=excluded.item_date,
            item_time=excluded.item_time,
            source_name=excluded.source_name,
            source_table=excluded.source_table,
            source_id=excluded.source_id,
            source_path=excluded.source_path,
            source_url=excluded.source_url,
            open_target=excluded.open_target,
            source_hash=excluded.source_hash,
            parent_item_id=excluded.parent_item_id,
            thread_item_id=excluded.thread_item_id,
            project_name=excluded.project_name,
            person_names_json=excluded.person_names_json,
            place_names_json=excluded.place_names_json,
            tag_names_json=excluded.tag_names_json,
            number_facts_json=excluded.number_facts_json,
            safe_extra_json=excluded.safe_extra_json,
            hidden_fields_json=excluded.hidden_fields_json,
            privacy_level=excluded.privacy_level,
            review_state=excluded.review_state,
            rating=excluded.rating,
            export_state=excluded.export_state,
            export_target=excluded.export_target,
            updated_at=datetime('now'),
            last_seen_at=datetime('now'),
            deleted_at=''
        """,
        row,
    )
```

Backfill from timeline:

```python
def _item_type_for_timeline_stream(stream: str, record_kind: str) -> str:
    if stream == "x":
        return "tweet"
    if stream == "meeting":
        return "meeting"
    if stream == "ai_chat":
        return "agent_session" if record_kind != "token_receipt" else "agent_usage_event"
    return "activity"


def _minor_area_for_timeline_stream(stream: str) -> str:
    return {
        "x": "x_scraper",
        "meeting": "meeting_transcriber",
        "ai_chat": "ai_chat_ingest",
    }.get(stream, stream or "unknown")


def _items_from_timeline_activities(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = []
    for row in conn.execute("SELECT * FROM timeline_activities"):
        item = dict(row)
        stream = str(item.get("stream") or "")
        source_id = str(item.get("source_record_id") or item.get("id") or "")
        item_type = _item_type_for_timeline_stream(stream, str(item.get("record_kind") or ""))
        readable_text = str(item.get("detail") or "")
        rows.append(
            {
                "item_id": _stable_item_id("timeline_activities", stream, source_id, item.get("event_at"), item.get("title")),
                "major_area": "palimpsest",
                "minor_area": _minor_area_for_timeline_stream(stream),
                "stream_name": stream,
                "item_type": item_type,
                "item_title": str(item.get("title") or "Untitled")[:240],
                "item_summary": str(item.get("detail") or "")[:1000],
                "item_text": readable_text[:8000],
                "item_date": str(item.get("event_date") or ""),
                "item_time": str(item.get("event_at") or item.get("event_date") or ""),
                "source_name": str(item.get("source_ref") or stream or "timeline"),
                "source_table": "timeline_activities",
                "source_id": source_id,
                "source_path": str(item.get("source_path") or ""),
                "source_url": str(item.get("external_url") or ""),
                "open_target": str(item.get("open_target") or item.get("external_url") or item.get("source_path") or ""),
                "source_hash": _short_hash(json.dumps(item, sort_keys=True, default=str)),
                "parent_item_id": str(item.get("parent_thread_id") or ""),
                "thread_item_id": str(item.get("thread_key") or ""),
                "project_name": "",
                "person_names_json": "[]",
                "place_names_json": "[]",
                "tag_names_json": str(item.get("tags_json") or "[]"),
                "number_facts_json": _json_text(
                    {
                        "token_count": int(item.get("token_count") or 0),
                        "message_count": int(item.get("message_count") or 0),
                        "word_count": int(item.get("word_count") or 0),
                    },
                    {},
                ),
                "safe_extra_json": _json_text(
                    {
                        "model": item.get("model") or "",
                        "record_kind": item.get("record_kind") or "",
                        "agent_kind": item.get("agent_kind") or "",
                        "agent_nickname": item.get("agent_nickname") or "",
                    },
                    {},
                ),
                "hidden_fields_json": _json_text(_default_held_fields("palimpsest", _minor_area_for_timeline_stream(stream)), []),
                "privacy_level": "private",
                "review_state": "auto_readable" if readable_text else "unreviewed",
                "rating": 1 if readable_text else 0,
                "export_state": "blocked",
                "export_target": "",
            }
        )
    return rows
```

Backfill task ledger:

```python
def _items_from_switchboard_task_ledger(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = []
    for row in conn.execute("SELECT * FROM switchboard_task_ledger"):
        task = dict(row)
        source_id = str(task.get("task_row_id") or task.get("legacy_task_id") or "")
        text = "\n".join(part for part in (str(task.get("title") or ""), str(task.get("summary") or "")) if part)
        rows.append(
            {
                "item_id": _stable_item_id("switchboard_task_ledger", source_id),
                "major_area": "switchboard",
                "minor_area": "task_ledger",
                "stream_name": "task",
                "item_type": "task",
                "item_title": str(task.get("title") or "Untitled task")[:240],
                "item_summary": str(task.get("summary") or "")[:1000],
                "item_text": text[:8000],
                "item_date": _date_from_iso(str(task.get("timestamp") or "")),
                "item_time": str(task.get("timestamp") or ""),
                "source_name": "switchboard_task_ledger",
                "source_table": "switchboard_task_ledger",
                "source_id": source_id,
                "source_path": str(task.get("source_path") or ""),
                "source_url": "",
                "open_target": str(task.get("source_path") or ""),
                "source_hash": _short_hash(json.dumps(task, sort_keys=True, default=str)),
                "parent_item_id": "",
                "thread_item_id": "",
                "project_name": str(task.get("project_root") or task.get("service_id") or ""),
                "person_names_json": "[]",
                "place_names_json": "[]",
                "tag_names_json": str(task.get("tags_json") or "[]"),
                "number_facts_json": "{}",
                "safe_extra_json": _json_text(
                    {
                        "agent": task.get("agent") or "",
                        "tool": task.get("tool") or "",
                        "version": task.get("version") or "",
                        "changed_paths": _json_payload(task.get("changed_paths_json"), []),
                    },
                    {},
                ),
                "hidden_fields_json": "[]",
                "privacy_level": "private",
                "review_state": "auto_readable" if text else "unreviewed",
                "rating": 1 if text else 0,
                "export_state": "blocked",
                "export_target": "",
            }
        )
    return rows
```

Insert after old projections:

```python
def _insert_canonical_items(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM items")
    for row in [*_items_from_timeline_activities(conn), *_items_from_switchboard_task_ledger(conn)]:
        _upsert_item(conn, row)
```

Call it in `ensure_database()` after old projection inserts:

```python
_insert_timeline_activities(conn)
_insert_code_metrics(conn)
_insert_switchboard_task_ledger(conn)
_insert_search_documents(conn)
_insert_searchability_audit(conn)
_insert_canonical_items(conn)
```

Acceptance:

```bash
python3 -m py_compile runtime/services/suite_read_api.py
./start.sh status
sqlite3 runtime/suite-v1.5.sqlite3 "SELECT item_type, COUNT(*) FROM items GROUP BY item_type ORDER BY COUNT(*) DESC;"
sqlite3 runtime/suite-v1.5.sqlite3 "SELECT COUNT(*) FROM items WHERE item_title = '' OR item_title IS NULL;"
```

Expected:

- `items` has rows.
- No empty titles.
- Existing UI still works because reads have not moved yet.

### Landline 3: Add canonical read endpoint

Goal: expose `items` without changing old UI.

Add route:

```python
if parsed.path == "/api/items":
    self._send_json(items_payload(params))
    return
```

Add payload:

```python
def items_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    limit = max(1, min(_int_param(params, "limit", 100), 500))
    major_area = (params.get("major_area") or [""])[0]
    item_type = (params.get("item_type") or [""])[0]
    values: list[Any] = []
    where = ["deleted_at = ''"]
    if major_area:
        where.append("major_area = ?")
        values.append(major_area)
    if item_type:
        where.append("item_type = ?")
        values.append(item_type)
    sql = """
        SELECT *
        FROM items
        WHERE {where}
        ORDER BY CASE WHEN item_date = '' THEN 1 ELSE 0 END, item_date DESC, item_time DESC, item_id
        LIMIT ?
    """.format(where=" AND ".join(where))
    values.append(limit)
    with db_connect() as conn:
        return {
            "schema_version": "suite-items-v1",
            "items": [_item_api_row(dict(row)) for row in conn.execute(sql, values)],
        }


def _item_api_row(row: dict[str, Any]) -> dict[str, Any]:
    for key in ("person_names_json", "place_names_json", "tag_names_json", "hidden_fields_json"):
        row[key.removesuffix("_json")] = _json_payload(row.pop(key), [])
    for key in ("number_facts_json", "safe_extra_json"):
        row[key.removesuffix("_json")] = _json_payload(row.pop(key), {})
    return row
```

Acceptance:

```bash
curl -fsS 'http://127.0.0.1:8790/api/items?limit=5'
curl -fsS 'http://127.0.0.1:8790/api/items?major_area=palimpsest&item_type=meeting&limit=5'
```

### Landline 4: Make search compare old vs canonical

Goal: prove canonical `items` can answer the same or better search queries.

Do not delete `search_documents` yet.

Add debug endpoint:

```text
/api/search/items?q=...
```

Use a simple SQL search first. Do not add FTS unless needed.

```python
def item_search_payload(params: dict[str, list[str]]) -> dict[str, Any]:
    query = (params.get("q") or [""])[0].strip()
    limit = max(1, min(_int_param(params, "limit", 20), 100))
    terms = _search_terms(query)
    if not terms:
        return {"schema_version": "suite-item-search-v1", "query": query, "results": []}
    where = " AND ".join(["(item_title LIKE ? OR item_summary LIKE ? OR item_text LIKE ? OR tag_names_json LIKE ?)"] * len(terms))
    values: list[str] = []
    for term in terms:
        needle = f"%{term}%"
        values.extend([needle, needle, needle, needle])
    sql = f"""
        SELECT *
        FROM items
        WHERE deleted_at = '' AND {where}
        ORDER BY rating DESC, CASE WHEN item_date = '' THEN 1 ELSE 0 END, item_date DESC, item_time DESC
        LIMIT ?
    """
    values.append(str(limit))
    with db_connect() as conn:
        return {
            "schema_version": "suite-item-search-v1",
            "query": query,
            "results": [_item_api_row(dict(row)) for row in conn.execute(sql, values)],
        }
```

Acceptance:

```bash
curl -fsS 'http://127.0.0.1:8790/api/search?q=meeting&limit=5'
curl -fsS 'http://127.0.0.1:8790/api/search/items?q=meeting&limit=5'
curl -fsS 'http://127.0.0.1:8790/api/search?q=canonical%20editor&limit=5'
curl -fsS 'http://127.0.0.1:8790/api/search/items?q=canonical%20editor&limit=5'
```

Pass rule:

- Canonical search returns understandable titles/summaries.
- Canonical search has no private raw payload leaks.
- Results can be traced to `item_id`.

### Landline 5: Move newspaper to items

Goal: newspaper reads from `items`, not `search_documents`.

Do not redesign the UI.

Replace section queries with item filters:

```sql
SELECT *
FROM items
WHERE deleted_at = ''
  AND major_area = 'palimpsest'
  AND minor_area = 'x_scraper'
  AND item_text <> ''
ORDER BY rating DESC, item_date DESC, item_time DESC
LIMIT ?;
```

Newspaper card rule:

```text
item_title -> title
item_summary -> summary
item_text -> article_text
review_state -> annotation_state
rating -> rating.score
```

Acceptance:

```bash
curl -fsS 'http://127.0.0.1:8790/api/search/newspaper?limit=5'
```

Pass rule:

- X cards show readable text when policy allows.
- Meeting cards show meeting summary, not just timestamp metadata.
- AI activity is aggregated as agent/session usage, not token receipt rows by default.

### Landline 6: Improve X item text

Goal: X posts become readable items.

Rules:

- Store allowed private tweet text in `items.item_text`.
- Do not store cookies.
- Do not store browser sessions.
- Do not store screenshots unless explicitly approved as media refs later.
- Comments can become child items only if useful. Do not create 6,000 comment rows by default just because SQLite permits suffering.

Acceptance SQL:

```sql
SELECT COUNT(*)
FROM items
WHERE item_type = 'tweet'
  AND item_text <> '';
```

### Landline 7: Improve meeting item text

Goal: meetings become understandable items.

Rules:

- `item_title`: readable meeting name.
- `item_summary`: one-paragraph summary.
- `item_text`: cleaned breakdown, capped.
- `hidden_fields_json`: must include raw transcript/audio/video fields when not copied.

Acceptance SQL:

```sql
SELECT item_title, length(item_text) AS text_chars, hidden_fields_json
FROM items
WHERE item_type = 'meeting'
ORDER BY item_date DESC
LIMIT 10;
```

Pass rule:

- A human can understand what was discussed without opening raw transcript.

### Landline 8: Collapse AI chat into agent/session items

Goal: stop making token receipts look like the product.

Rules:

- Default `items` row should be `agent_session` or `agent_day_summary`.
- Token receipts go into `number_facts_json` on the session/day item.
- Raw messages stay hidden unless a future explicit private reading mode is built.

Acceptance SQL:

```sql
SELECT item_type, COUNT(*)
FROM items
WHERE major_area = 'palimpsest'
  AND minor_area = 'ai_chat_ingest'
GROUP BY item_type;
```

Pass rule:

- `agent_session` or `agent_day_summary` is visible.
- `agent_usage_event` is not the dominant default item type unless explicitly filtered.

### Landline 9: Move Switchboard ledger to task items

Goal: tasks become normal `items`.

Rules:

- `item_type='task'`
- `major_area='switchboard'`
- `minor_area='task_ledger'`
- `project_name` must be filled when known.
- `item_title` and `item_summary` must read like normal human task text.

Acceptance SQL:

```sql
SELECT project_name, COUNT(*)
FROM items
WHERE item_type = 'task'
GROUP BY project_name
ORDER BY COUNT(*) DESC;
```

### Landline 10: Finance provider adapter

Goal: finance enters Palimpsest only as derived summaries.

Allowed finance items:

- `finance_summary`
- `finance_balance_snapshot`
- `finance_spending_summary`
- `finance_category_trend`

Forbidden:

- raw bank DB
- raw statement rows
- account secrets
- transaction payload dumps
- anything copied directly into `pratikr`

Example finance item:

```json
{
  "major_area": "finance",
  "minor_area": "unionbank_summary",
  "stream_name": "finance",
  "item_type": "finance_summary",
  "item_title": "June spending summary",
  "item_summary": "Food and subscriptions increased; transfers were normal.",
  "item_text": "Derived private finance summary for local Palimpsest only.",
  "privacy_level": "sensitive",
  "export_state": "blocked"
}
```

Acceptance:

- Finance items exist only as summaries.
- `hidden_fields_json` names raw transaction fields as hidden.
- No finance raw DB appears in Suite Git or `pratikr`.

### Landline 11: Pratikr export gate

Goal: website receives only approved curated items.

Export SQL:

```sql
SELECT item_id, item_type, item_title, item_summary, item_text, item_date, source_name, source_url, tag_names_json, safe_extra_json
FROM items
WHERE deleted_at = ''
  AND export_state = 'approved'
  AND export_target = 'pratikr'
  AND privacy_level IN ('public_candidate', 'public')
ORDER BY item_date DESC, item_time DESC;
```

Acceptance:

- Raw private rows are blocked by default.
- Finance rows are blocked unless manually converted to safe public writing.
- Local assistant rows are blocked by default.
- Meeting rows are blocked by default.

### Landline 12: Replace old tables with views

Only after Landlines 1 to 11 pass.

Goal:

- Replace product-facing reads with `items`.
- Keep old names only as compatibility views.
- Remove old persistent projection tables after a full compare.

Strict rule:

Do not do this until old/new output comparisons are documented.

Acceptance:

```bash
curl -fsS 'http://127.0.0.1:8790/api/palimpsest/fast-home?limit=50'
curl -fsS 'http://127.0.0.1:8790/api/search?q=meeting&limit=10'
curl -fsS 'http://127.0.0.1:8790/api/search/newspaper?limit=10'
```

Pass rule:

- Same UI surfaces still render.
- Results are more readable.
- DBeaver shows `items` as the obvious content table.

## 9. Required reasoning note after every landline

Every agent must create one note:

```text
documentation/agent-notes/YYYY-MM-DD-landline-N-short-name.md
```

Template:

```md
# Landline N: <short name>

Completed: YYYY-MM-DD HH:MM IST
Commit: <commit sha>

## What changed

- 

## Why it changed

- 

## Files touched

- 

## Old tables touched

- 

## New canonical table used

- `items`: yes/no
- `item_runtime`: yes/no

## Privacy risk

- Raw payload copied: yes/no
- Raw finance data copied: yes/no
- Raw chat messages copied: yes/no
- Public export affected: yes/no

## Tests run

```bash

```

## Test result

- Passed:
- Failed:
- Not run, with reason:

## Open concern

- 
```

No reasoning note means no merge. Agents do cute little magic tricks when nobody forces them to leave fingerprints.

## 10. Global acceptance tests

Run after each major landline.

```bash
python3 -m py_compile runtime/services/suite_read_api.py
./start.sh status
curl -fsS http://127.0.0.1:8790/api/health
curl -fsS http://127.0.0.1:8790/api/status
curl -fsS 'http://127.0.0.1:8790/api/palimpsest/fast-home?limit=20'
curl -fsS 'http://127.0.0.1:8790/api/search?q=meeting&limit=10'
curl -fsS 'http://127.0.0.1:8790/api/search/newspaper?limit=10'
sqlite3 runtime/suite-v1.5.sqlite3 "SELECT item_type, COUNT(*) FROM items GROUP BY item_type ORDER BY COUNT(*) DESC;"
sqlite3 runtime/suite-v1.5.sqlite3 "SELECT COUNT(*) FROM items WHERE item_title = '' OR item_title IS NULL;"
sqlite3 runtime/suite-v1.5.sqlite3 "SELECT COUNT(*) FROM items WHERE privacy_level = 'public' AND export_state NOT IN ('approved', 'exported');"
```

Expected:

- API starts.
- UI payloads still return.
- `items` exists.
- No blank item titles.
- No public rows without export approval.
- No raw SQLite databases are committed.

## 11. Definition of done

The reset is done only when:

1. Every source maps to `items.item_id`.
2. A human can understand DBeaver by opening `items` first.
3. Timeline is a view/query over `items`.
4. Search is a view/query over `items`.
5. Newspaper is a curated view/query over `items`.
6. Finance contributes only derived summaries.
7. `pratikr` receives only approved exports.
8. Old source-specific product tables are either removed, converted to views, or marked runtime-only.
9. Every completed landline has a reasoning note.
10. No agent can add a random top-level source table without explicit approval.

## 12. One-line builder prompt

Use this prompt for smaller agents:

```text
You are working on Suite canonical data map reset. Make only the assigned landline. Read the relevant file before editing. Do not delete old tables unless the landline explicitly says so. Do not commit SQLite DBs or private payloads. Every meaningful record must map to items.item_id. Commit code separately from data. After finishing, create documentation/agent-notes/YYYY-MM-DD-landline-N-short-name.md with the required reasoning note and tests run.
```

## 13. Final warning

The system is not supposed to become a scientific warehouse. It is supposed to become a private Jarvis-style memory layer.

That means the default answer to new tables is no.

The default answer to new columns is also no, unless the column helps a human understand the item.

The default answer to raw payloads is absolutely not.

The spine is `items`. Everything else must justify its existence.