"""Palimpsest SQLite schema config for Suite.

Palimpsest persists one master collector table. Repeated facts such as text,
links, tags, events, export gates, and quality checks live in JSON columns on
that row. Compatibility views are connection-local TEMP views only; they never
belong to the DBeaver-visible product schema.
"""

from __future__ import annotations

import sqlite3


PALIMPSEST_API_COLUMNS = """
            i.palimpsest_id AS item_id,
            i.kind AS item_type,
            i.title AS item_title,
            i.summary AS item_summary,
            i.status AS item_status,
            i.source_system AS source_name,
            i.source_table,
            i.source_record_id AS source_id,
            i.source_path,
            i.happened_at,
            i.captured_at,
            i.privacy_level,
            i.node_id,
            i.content_hash,
            i.metadata_json AS item_metadata_json,
            i.created_at,
            i.updated_at
"""


PALIMPSEST_KIND_CONFIG = {
    "agent_session": {
        "category": "personal_data",
        "subcategory": "ai_chat",
        "feature_key": "ai_chat_ingest",
        "tool_key": "assistant_usage_index",
    },
    "agentops_note": {
        "category": "agent_ops",
        "subcategory": "manager_document",
        "feature_key": "agent_ops_documents",
        "tool_key": "canonical_editor",
    },
    "article": {
        "category": "personal_data",
        "subcategory": "articles",
        "feature_key": "articles",
        "tool_key": "pratikr_public_data",
    },
    "chart": {
        "category": "personal_data",
        "subcategory": "charts",
        "feature_key": "charts",
        "tool_key": "pratikr_public_data",
    },
    "map": {
        "category": "personal_data",
        "subcategory": "maps",
        "feature_key": "maps",
        "tool_key": "pratikr_public_data",
    },
    "meeting": {
        "category": "personal_data",
        "subcategory": "meetings",
        "feature_key": "meeting_transcriber",
        "tool_key": "meeting_bric",
    },
    "readiness_note": {
        "category": "system",
        "subcategory": "readiness",
        "feature_key": "status",
        "tool_key": "suite_read_api",
    },
    "task": {
        "category": "work",
        "subcategory": "task_ledger",
        "feature_key": "task_ledger",
        "tool_key": "switchboard_task_ledger",
    },
    "timeline_day": {
        "category": "personal_data",
        "subcategory": "dated_timeline",
        "feature_key": "dated_timeline",
        "tool_key": "suite_read_api",
    },
    "tweet": {
        "category": "personal_data",
        "subcategory": "x",
        "feature_key": "x_scraper",
        "tool_key": "x_extractor",
    },
    "youtube": {
        "category": "personal_data",
        "subcategory": "youtube",
        "feature_key": "youtube",
        "tool_key": "pratikr_public_data",
    },
}


PALIMPSEST_TABLE = {
    "name": "palimpsest",
    "columns": [
        "palimpsest_id TEXT PRIMARY KEY",
        "kind TEXT NOT NULL",
        "category TEXT NOT NULL DEFAULT ''",
        "subcategory TEXT NOT NULL DEFAULT ''",
        "feature_key TEXT NOT NULL DEFAULT ''",
        "tool_key TEXT NOT NULL DEFAULT ''",
        "title TEXT NOT NULL",
        "summary TEXT NOT NULL DEFAULT ''",
        "status TEXT NOT NULL DEFAULT 'active'",
        "source_system TEXT NOT NULL",
        "source_table TEXT NOT NULL DEFAULT ''",
        "source_record_id TEXT NOT NULL DEFAULT ''",
        "source_path TEXT NOT NULL DEFAULT ''",
        "happened_at TEXT NOT NULL DEFAULT ''",
        "captured_at TEXT NOT NULL DEFAULT ''",
        "privacy_level TEXT NOT NULL DEFAULT 'private'",
        "node_id TEXT NOT NULL DEFAULT 'suite-v1.5-local-manager'",
        "content_hash TEXT NOT NULL DEFAULT ''",
        "body_text TEXT NOT NULL DEFAULT ''",
        "body_preview TEXT NOT NULL DEFAULT ''",
        "search_text TEXT NOT NULL DEFAULT ''",
        "text_policy TEXT NOT NULL DEFAULT 'private_summary'",
        "language TEXT NOT NULL DEFAULT 'en'",
        "word_count INTEGER NOT NULL DEFAULT 0",
        "links_json TEXT NOT NULL DEFAULT '[]'",
        "tags_json TEXT NOT NULL DEFAULT '[]'",
        "connections_json TEXT NOT NULL DEFAULT '[]'",
        "events_json TEXT NOT NULL DEFAULT '[]'",
        "exports_json TEXT NOT NULL DEFAULT '[]'",
        "checks_json TEXT NOT NULL DEFAULT '[]'",
        "metadata_json TEXT NOT NULL DEFAULT '{}'",
        "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        "updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        "CHECK (kind <> '')",
        "CHECK (title <> '')",
        "CHECK (privacy_level IN ('private', 'internal', 'public_safe'))",
        "CHECK (json_valid(links_json))",
        "CHECK (json_valid(tags_json))",
        "CHECK (json_valid(connections_json))",
        "CHECK (json_valid(events_json))",
        "CHECK (json_valid(exports_json))",
        "CHECK (json_valid(checks_json))",
        "CHECK (json_valid(metadata_json))",
    ],
}


CHILD_TABLE_NAMES = (
    "x",
    "meetings",
    "switchboard",
    "agentops",
    "maps",
    "charts",
    "aichats",
    "articles",
    "youtube",
)


CHILD_TABLE_ID_COLUMNS = {
    "x": "x_id",
    "meetings": "meeting_id",
    "switchboard": "switchboard_id",
    "agentops": "agentops_id",
    "maps": "map_id",
    "charts": "chart_id",
    "aichats": "aichat_id",
    "articles": "article_id",
    "youtube": "youtube_id",
}


def child_table_columns(table_name: str) -> list[str]:
    id_column = CHILD_TABLE_ID_COLUMNS[table_name]
    return [
        f"{id_column} TEXT PRIMARY KEY",
        "palimpsest_id TEXT NOT NULL UNIQUE",
        "kind TEXT NOT NULL DEFAULT ''",
        "title TEXT NOT NULL",
        "summary TEXT NOT NULL DEFAULT ''",
        "source_system TEXT NOT NULL DEFAULT ''",
        "source_record_id TEXT NOT NULL DEFAULT ''",
        "source_path TEXT NOT NULL DEFAULT ''",
        "happened_at TEXT NOT NULL DEFAULT ''",
        "captured_at TEXT NOT NULL DEFAULT ''",
        "privacy_level TEXT NOT NULL DEFAULT 'private'",
        "metadata_json TEXT NOT NULL DEFAULT '{}'",
        "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        "updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        f"CHECK ({id_column} <> '')",
        "CHECK (palimpsest_id <> '')",
        "CHECK (title <> '')",
        "CHECK (json_valid(metadata_json))",
        "FOREIGN KEY(palimpsest_id) REFERENCES palimpsest(palimpsest_id) ON DELETE CASCADE",
    ]


PALIMPSEST_INDEXES = [
    ("ux_palimpsest_source", "CREATE UNIQUE INDEX IF NOT EXISTS ux_palimpsest_source ON palimpsest(source_system, source_table, source_record_id) WHERE source_system <> '' AND source_record_id <> ''"),
    ("ix_palimpsest_kind_time", "CREATE INDEX IF NOT EXISTS ix_palimpsest_kind_time ON palimpsest(kind, happened_at DESC)"),
    ("ix_palimpsest_category", "CREATE INDEX IF NOT EXISTS ix_palimpsest_category ON palimpsest(category, subcategory, kind)"),
    ("ix_palimpsest_feature", "CREATE INDEX IF NOT EXISTS ix_palimpsest_feature ON palimpsest(feature_key, tool_key, kind)"),
    ("ix_palimpsest_privacy", "CREATE INDEX IF NOT EXISTS ix_palimpsest_privacy ON palimpsest(privacy_level, status)"),
    ("ix_palimpsest_status_time", "CREATE INDEX IF NOT EXISTS ix_palimpsest_status_time ON palimpsest(status, happened_at DESC)"),
    ("ix_palimpsest_source_lookup", "CREATE INDEX IF NOT EXISTS ix_palimpsest_source_lookup ON palimpsest(source_system, source_table, source_record_id)"),
]


CHILD_TABLE_INDEXES = [
    (
        f"ix_{table_name}_palimpsest",
        f"CREATE INDEX IF NOT EXISTS ix_{table_name}_palimpsest ON {table_name}(palimpsest_id)",
    )
    for table_name in CHILD_TABLE_NAMES
] + [
    (
        f"ix_{table_name}_time",
        f"CREATE INDEX IF NOT EXISTS ix_{table_name}_time ON {table_name}(happened_at DESC)",
    )
    for table_name in CHILD_TABLE_NAMES
]


PALIMPSEST_COMPAT_VIEWS = {
    "palimpsest_text": """
        CREATE VIEW IF NOT EXISTS palimpsest_text AS
        SELECT palimpsest_id, body_text, body_preview, search_text, text_policy, language, word_count, updated_at
        FROM palimpsest
    """,
    "palimpsest_links": """
        CREATE VIEW IF NOT EXISTS palimpsest_links AS
        SELECT
            json_extract(link.value, '$.link_id') AS link_id,
            p.palimpsest_id,
            json_extract(link.value, '$.link_kind') AS link_kind,
            COALESCE(json_extract(link.value, '$.label'), '') AS label,
            COALESCE(json_extract(link.value, '$.target'), '') AS target,
            COALESCE(json_extract(link.value, '$.is_openable'), 0) AS is_openable,
            COALESCE(json_extract(link.value, '$.is_private'), 1) AS is_private,
            COALESCE(json_extract(link.value, '$.created_at'), p.updated_at) AS created_at
        FROM palimpsest p, json_each(p.links_json) AS link
    """,
    "palimpsest_tags": """
        CREATE VIEW IF NOT EXISTS palimpsest_tags AS
        SELECT
            p.palimpsest_id,
            json_extract(tag.value, '$.tag_key') AS tag_key,
            json_extract(tag.value, '$.tag_value') AS tag_value,
            COALESCE(json_extract(tag.value, '$.tag_version'), 'v1') AS tag_version,
            COALESCE(json_extract(tag.value, '$.source_system'), 'system') AS source_system,
            COALESCE(json_extract(tag.value, '$.created_at'), p.updated_at) AS created_at
        FROM palimpsest p, json_each(p.tags_json) AS tag
    """,
    "palimpsest_connections": """
        CREATE VIEW IF NOT EXISTS palimpsest_connections AS
        SELECT
            p.palimpsest_id AS parent_palimpsest_id,
            COALESCE(json_extract(conn.value, '$.child_palimpsest_id'), '') AS child_palimpsest_id,
            COALESCE(json_extract(conn.value, '$.connection_kind'), '') AS connection_kind,
            COALESCE(json_extract(conn.value, '$.connection_note'), '') AS connection_note,
            COALESCE(json_extract(conn.value, '$.created_at'), p.updated_at) AS created_at
        FROM palimpsest p, json_each(p.connections_json) AS conn
    """,
    "palimpsest_events": """
        CREATE VIEW IF NOT EXISTS palimpsest_events AS
        SELECT
            COALESCE(json_extract(event.value, '$.event_id'), '') AS event_id,
            p.palimpsest_id,
            COALESCE(json_extract(event.value, '$.event_type'), '') AS event_type,
            COALESCE(json_extract(event.value, '$.event_at'), '') AS event_at,
            COALESCE(json_extract(event.value, '$.event_note'), '') AS event_note,
            COALESCE(json_extract(event.value, '$.actor'), 'system') AS actor,
            COALESCE(json_extract(event.value, '$.node_id'), p.node_id) AS node_id,
            COALESCE(json_extract(event.value, '$.created_at'), p.updated_at) AS created_at
        FROM palimpsest p, json_each(p.events_json) AS event
    """,
    "palimpsest_exports": """
        CREATE VIEW IF NOT EXISTS palimpsest_exports AS
        SELECT
            COALESCE(json_extract(export.value, '$.export_id'), '') AS export_id,
            p.palimpsest_id,
            COALESCE(json_extract(export.value, '$.target_name'), '') AS target_name,
            COALESCE(json_extract(export.value, '$.export_state'), 'blocked') AS export_state,
            COALESCE(json_extract(export.value, '$.export_reason'), '') AS export_reason,
            COALESCE(json_extract(export.value, '$.exported_payload_json'), '{}') AS exported_payload_json,
            COALESCE(json_extract(export.value, '$.exported_at'), '') AS exported_at,
            COALESCE(json_extract(export.value, '$.reviewed_by'), '') AS reviewed_by,
            COALESCE(json_extract(export.value, '$.created_at'), p.updated_at) AS created_at
        FROM palimpsest p, json_each(p.exports_json) AS export
    """,
    "palimpsest_checks": """
        CREATE VIEW IF NOT EXISTS palimpsest_checks AS
        SELECT
            p.palimpsest_id,
            COALESCE(json_extract(check_item.value, '$.check_name'), '') AS check_name,
            COALESCE(json_extract(check_item.value, '$.check_state'), 'unknown') AS check_state,
            COALESCE(json_extract(check_item.value, '$.check_note'), '') AS check_note,
            COALESCE(json_extract(check_item.value, '$.checked_at'), p.updated_at) AS checked_at
        FROM palimpsest p, json_each(p.checks_json) AS check_item
    """,
}


PALIMPSEST_READABLE_VIEWS = {
    "v_palimpsest_join_map": """
        CREATE VIEW IF NOT EXISTS v_palimpsest_join_map AS
        SELECT i.palimpsest_id, i.kind, i.category, i.subcategory, i.feature_key, i.tool_key,
               i.title, i.summary, i.source_system, i.source_table, i.source_record_id,
               i.happened_at, i.privacy_level, i.body_preview,
               json_array_length(i.links_json) AS link_count,
               json_array_length(i.events_json) AS event_count,
               json_array_length(i.connections_json) AS child_count
        FROM palimpsest i
    """,
    "v_palimpsest_connections_readable": """
        CREATE VIEW IF NOT EXISTS v_palimpsest_connections_readable AS
        SELECT p.palimpsest_id AS parent_palimpsest_id, p.title AS parent_title, p.kind AS parent_kind,
               r.connection_kind, c.palimpsest_id AS child_palimpsest_id, c.title AS child_title,
               c.kind AS child_kind, r.connection_note
        FROM palimpsest_connections r
        JOIN palimpsest p ON p.palimpsest_id = r.parent_palimpsest_id
        LEFT JOIN palimpsest c ON c.palimpsest_id = r.child_palimpsest_id
    """,
    "v_newspaper_ready_palimpsest": """
        CREATE VIEW IF NOT EXISTS v_newspaper_ready_palimpsest AS
        SELECT i.palimpsest_id, i.kind, i.category, i.subcategory, i.title, i.summary,
               i.body_preview, i.happened_at, i.source_system, i.privacy_level,
               COALESCE(MAX(CASE WHEN c.check_name = 'newspaper_quality' THEN c.check_state END), 'unknown') AS newspaper_quality,
               COALESCE(MAX(CASE WHEN c.check_name = 'export_safety' THEN c.check_state END), 'unknown') AS export_safety
        FROM palimpsest i
        LEFT JOIN palimpsest_checks c ON c.palimpsest_id = i.palimpsest_id
        WHERE i.status = 'active'
        GROUP BY i.palimpsest_id
    """,
    "v_palimpsest_export_gate": """
        CREATE VIEW IF NOT EXISTS v_palimpsest_export_gate AS
        SELECT i.palimpsest_id, i.kind, i.title, i.privacy_level, e.target_name,
               e.export_state, e.export_reason, e.exported_at
        FROM palimpsest i
        JOIN palimpsest_exports e ON e.palimpsest_id = i.palimpsest_id
    """,
}


PALIMPSEST_VIEW_NAMES = tuple(PALIMPSEST_COMPAT_VIEWS) + tuple(PALIMPSEST_READABLE_VIEWS)
OLD_CANONICAL_TABLE_NAMES = (
    "items",
    "item_text",
    "item_links",
    "item_tags",
    "item_relations",
    "item_events",
    "item_exports",
    "item_checks",
)
OLD_CANONICAL_VIEW_NAMES = (
    "v_items_join_map",
    "v_item_relations_readable",
    "v_newspaper_ready_items",
    "v_export_gate",
)
OLD_PALIMPSEST_SIDE_TABLE_NAMES = (
    "xposts",
    "palimpsest_text",
    "palimpsest_links",
    "palimpsest_tags",
    "palimpsest_connections",
    "palimpsest_events",
    "palimpsest_exports",
    "palimpsest_checks",
)
PRODUCT_TABLE_NAMES = (
    PALIMPSEST_TABLE["name"],
    *CHILD_TABLE_NAMES,
)
OLD_INDEX_NAMES = (
    "ux_items_source",
    "ix_palimpsest_links_item_kind",
    "ix_palimpsest_events_item_time",
    "ux_palimpsest_links_unique_target",
    "ix_palimpsest_links_palimpsest_kind",
    "ix_palimpsest_links_kind_target",
    "ix_palimpsest_tags_key_value",
    "ix_palimpsest_connections_child",
    "ix_palimpsest_connections_parent",
    "ix_palimpsest_events_palimpsest_time",
    "ix_palimpsest_events_type_time",
    "ux_palimpsest_exports_target",
    "ix_palimpsest_exports_target_state",
    "ix_palimpsest_checks_name_state",
    "ux_xposts_status_id",
    "ix_xposts_time",
    "ix_xposts_author",
    "ix_xposts_palimpsest",
)


def create_palimpsest_schema(conn: sqlite3.Connection, *, reset: bool = False) -> None:
    if reset:
        for view_name in (*OLD_CANONICAL_VIEW_NAMES, *PALIMPSEST_VIEW_NAMES):
            _drop_view_if_present(conn, view_name)
        for index_name in OLD_INDEX_NAMES:
            conn.execute(f'DROP INDEX IF EXISTS "{index_name}"')
        for table_name in (*OLD_PALIMPSEST_SIDE_TABLE_NAMES, *OLD_CANONICAL_TABLE_NAMES):
            _drop_table_if_present(conn, table_name)
        for table_name in (*CHILD_TABLE_NAMES, PALIMPSEST_TABLE["name"]):
            _drop_table_if_present(conn, table_name)

    columns = ",\n            ".join(PALIMPSEST_TABLE["columns"])
    conn.execute(f'CREATE TABLE IF NOT EXISTS "{PALIMPSEST_TABLE["name"]}"(\n            {columns}\n        )')
    for _, sql in PALIMPSEST_INDEXES:
        conn.execute(sql)
    for child_name in CHILD_TABLE_NAMES:
        child_columns = ",\n            ".join(child_table_columns(child_name))
        conn.execute(f'CREATE TABLE IF NOT EXISTS "{child_name}"(\n            {child_columns}\n        )')
    for _, sql in CHILD_TABLE_INDEXES:
        conn.execute(sql)
    for sql in PALIMPSEST_COMPAT_VIEWS.values():
        conn.execute(sql.replace("CREATE VIEW", "CREATE TEMP VIEW", 1))


def _drop_view_if_present(conn: sqlite3.Connection, name: str) -> None:
    row = conn.execute("SELECT type FROM sqlite_master WHERE name = ?", (name,)).fetchone()
    if row and row[0] == "view":
        conn.execute(f'DROP VIEW "{name}"')


def _drop_table_if_present(conn: sqlite3.Connection, name: str) -> None:
    row = conn.execute("SELECT type FROM sqlite_master WHERE name = ?", (name,)).fetchone()
    if row and row[0] == "table":
        conn.execute(f'DROP TABLE "{name}"')
