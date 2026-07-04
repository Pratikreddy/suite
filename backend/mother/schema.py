"""Palimpsest SQLite schema config for Suite.

Palimpsest persists one master collector table. Repeated facts such as text,
links, tags, events, export gates, and quality checks live in JSON columns on
that row. Compatibility views are connection-local TEMP views only; they never
belong to the DBeaver-visible product schema.
"""

from __future__ import annotations

import sqlite3

from backend.api import db as suite_db


# ============================ WRITE-POLICY GATE ============================
# The `palimpsest` spine table is MATERIALIZATION-ONLY. It is never written by
# hand — not by a human, not by an agent. Data enters by:
#   source files (the only thing humans/tools touch) -> read API materialization
#   -> palimpsest spine (system write) -> child satellites synced from the spine.
# Child satellites update on usage; palimpsest itself is never touched manually.
# Mirrored in suite-data-gate.json: rules.palimpsest_manual_writes_allowed = false.
PALIMPSEST_WRITE_POLICY = "materialization_only"
PALIMPSEST_MANUAL_WRITES_ALLOWED = False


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
    "communication": {
        "category": "personal_data",
        "subcategory": "communications",
        "feature_key": "communications",
        "tool_key": "matrix_element",
    },
    "google": {
        "category": "personal_data",
        "subcategory": "google",
        "feature_key": "google",
        "tool_key": "google_inventory",
    },
    "gmail": {
        "category": "personal_data",
        "subcategory": "gmail",
        "feature_key": "gmail",
        "tool_key": "gmail_pull",
    },
    "finance": {
        "category": "personal_data",
        "subcategory": "finance",
        "feature_key": "finance_tool",
        "tool_key": "finance_liteparse",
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
    "media": {
        "category": "personal_data",
        "subcategory": "media",
        "feature_key": "media_library",
        "tool_key": "media_compressor",
    },
    "note": {
        "category": "personal_data",
        "subcategory": "notes",
        "feature_key": "notes_scanner",
        "tool_key": "notes_ocr",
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
        "full_text TEXT NOT NULL DEFAULT ''",
        "thread_text TEXT NOT NULL DEFAULT ''",
        "full_text_source TEXT NOT NULL DEFAULT ''",
        "full_text_chars INTEGER NOT NULL DEFAULT 0",
        "full_text_hash TEXT NOT NULL DEFAULT ''",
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
        # Annotation layer (#9): filled by the annotator, never overwritten by source rebuilds.
        "annotation_json TEXT NOT NULL DEFAULT '{}'",
        "label TEXT NOT NULL DEFAULT ''",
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
    "communications",
    "google",
    "gmail",
    "articles",
    "youtube",
    "notes",
    "media",
    "finances",
)


CHILD_TABLE_ID_COLUMNS = {
    "x": "x_id",
    "meetings": "meeting_id",
    "switchboard": "switchboard_id",
    "agentops": "agentops_id",
    "maps": "map_id",
    "charts": "chart_id",
    "aichats": "aichat_id",
    "communications": "communication_id",
    "google": "google_id",
    "gmail": "gmail_id",
    "articles": "article_id",
    "youtube": "youtube_id",
    "notes": "note_id",
    "media": "media_id",
    "finances": "finance_id",
}


# Per-satellite typed columns, on top of the shared skeleton. These are promoted
# from the spine row's metadata_json by _sync_child_tables_from_palimpsest, so a
# satellite can carry readable, domain-specific fields (not just the generic set).
# `(column_def, metadata_json_key)` — the key is read from palimpsest.metadata_json.
CHILD_TABLE_EXTRA_COLUMNS = {
    "x": [
        ("post_text TEXT NOT NULL DEFAULT ''", "post_text"),
        ("comments_text TEXT NOT NULL DEFAULT ''", "comments_text"),
    ],
    "meetings": [
        ("transcript_text TEXT NOT NULL DEFAULT ''", "transcript_text"),
    ],
    "aichats": [
        ("conversation_text TEXT NOT NULL DEFAULT ''", "conversation_text"),
    ],
    "notes": [
        ("image_path TEXT NOT NULL DEFAULT ''", "image_path"),
        ("image_sha256 TEXT NOT NULL DEFAULT ''", "image_sha256"),
        ("ocr_text TEXT NOT NULL DEFAULT ''", "ocr_text"),
        ("ocr_engine TEXT NOT NULL DEFAULT ''", "ocr_engine"),
        ("ocr_status TEXT NOT NULL DEFAULT 'pending'", "ocr_status"),
        ("ocr_char_count INTEGER NOT NULL DEFAULT 0", "ocr_char_count"),
        ("image_width INTEGER NOT NULL DEFAULT 0", "image_width"),
        ("image_height INTEGER NOT NULL DEFAULT 0", "image_height"),
        ("image_size_bytes INTEGER NOT NULL DEFAULT 0", "image_size_bytes"),
    ],
    "media": [
        ("original_path TEXT NOT NULL DEFAULT ''", "original_path"),
        ("stored_path TEXT NOT NULL DEFAULT ''", "stored_path"),
        ("media_type TEXT NOT NULL DEFAULT ''", "media_type"),
        ("mime_type TEXT NOT NULL DEFAULT ''", "mime_type"),
        ("image_sha256 TEXT NOT NULL DEFAULT ''", "image_sha256"),
        ("image_width INTEGER NOT NULL DEFAULT 0", "image_width"),
        ("image_height INTEGER NOT NULL DEFAULT 0", "image_height"),
        ("original_size_bytes INTEGER NOT NULL DEFAULT 0", "original_size_bytes"),
        ("stored_size_bytes INTEGER NOT NULL DEFAULT 0", "stored_size_bytes"),
        ("compressed INTEGER NOT NULL DEFAULT 0", "compressed"),
    ],
    "communications": [
        ("conversation_id TEXT NOT NULL DEFAULT ''", "conversation_id"),
        ("room_id TEXT NOT NULL DEFAULT ''", "room_id"),
        ("event_id TEXT NOT NULL DEFAULT ''", "event_id"),
        ("sender TEXT NOT NULL DEFAULT ''", "sender"),
        ("message_type TEXT NOT NULL DEFAULT ''", "message_type"),
        ("body_format TEXT NOT NULL DEFAULT ''", "body_format"),
        ("media_count INTEGER NOT NULL DEFAULT 0", "media_count"),
        ("has_media INTEGER NOT NULL DEFAULT 0", "has_media"),
        ("transcription_status TEXT NOT NULL DEFAULT 'not_applicable'", "transcription_status"),
        ("voice_note_status TEXT NOT NULL DEFAULT 'not_applicable'", "voice_note_status"),
    ],
    "google": [
        ("service_name TEXT NOT NULL DEFAULT ''", "service_name"),
        ("google_object_type TEXT NOT NULL DEFAULT ''", "google_object_type"),
        ("native_object_id TEXT NOT NULL DEFAULT ''", "native_object_id"),
        ("version_id TEXT NOT NULL DEFAULT ''", "version_id"),
        ("credential_profile_id TEXT NOT NULL DEFAULT ''", "credential_profile_id"),
        ("canonical_child_table TEXT NOT NULL DEFAULT ''", "canonical_child_table"),
        ("canonical_child_id TEXT NOT NULL DEFAULT ''", "canonical_child_id"),
        ("canonical_palimpsest_id TEXT NOT NULL DEFAULT ''", "canonical_palimpsest_id"),
        ("permission_state TEXT NOT NULL DEFAULT ''", "permission_state"),
        ("takeout_export_id TEXT NOT NULL DEFAULT ''", "takeout_export_id"),
        ("takeout_path TEXT NOT NULL DEFAULT ''", "takeout_path"),
    ],
    "gmail": [
        ("gmail_message_id TEXT NOT NULL DEFAULT ''", "gmail_message_id"),
        ("gmail_thread_id TEXT NOT NULL DEFAULT ''", "gmail_thread_id"),
        ("gmail_history_id TEXT NOT NULL DEFAULT ''", "gmail_history_id"),
        ("internal_date_ms TEXT NOT NULL DEFAULT ''", "internal_date_ms"),
        ("from_email TEXT NOT NULL DEFAULT ''", "from_email"),
        ("to_email TEXT NOT NULL DEFAULT ''", "to_email"),
        ("subject TEXT NOT NULL DEFAULT ''", "subject"),
        ("label_ids_json TEXT NOT NULL DEFAULT '[]'", "label_ids_json"),
        ("attachment_count INTEGER NOT NULL DEFAULT 0", "attachment_count"),
        ("size_estimate INTEGER NOT NULL DEFAULT 0", "size_estimate"),
        ("cleanup_state TEXT NOT NULL DEFAULT 'unreviewed'", "cleanup_state"),
    ],
    "finances": [
        ("statement_id TEXT NOT NULL DEFAULT ''", "statement_id"),
        ("txn_key TEXT NOT NULL DEFAULT ''", "txn_key"),
        ("account_id TEXT NOT NULL DEFAULT ''", "account_id"),
        ("source_kind TEXT NOT NULL DEFAULT ''", "source_kind"),
        ("extraction_tool TEXT NOT NULL DEFAULT ''", "extraction_tool"),
        ("finance_date TEXT NOT NULL DEFAULT ''", "finance_date"),
        ("amount_signed_paise INTEGER NOT NULL DEFAULT 0", "amount_signed_paise"),
        ("balance_after_paise INTEGER NOT NULL DEFAULT 0", "balance_after_paise"),
        ("currency TEXT NOT NULL DEFAULT ''", "currency"),
        ("bank_ref TEXT NOT NULL DEFAULT ''", "bank_ref"),
        ("description_text TEXT NOT NULL DEFAULT ''", "description_text"),
        ("quality_state TEXT NOT NULL DEFAULT ''", "quality_state"),
        ("canonical_priority INTEGER NOT NULL DEFAULT 10", "canonical_priority"),
    ],
}


CHILD_TYPED_COLUMNS = {
    "row_type": "TEXT NOT NULL DEFAULT ''",
    "source_lane_id": "TEXT NOT NULL DEFAULT ''",
    "source_family": "TEXT NOT NULL DEFAULT ''",
    "source_provider": "TEXT NOT NULL DEFAULT ''",
    "source_artifact_id": "TEXT NOT NULL DEFAULT ''",
    "source_artifact_path": "TEXT NOT NULL DEFAULT ''",
    "source_artifact_sha256": "TEXT NOT NULL DEFAULT ''",
    "source_artifact_size_bytes": "INTEGER NOT NULL DEFAULT 0",
    "source_artifact_mtime": "TEXT NOT NULL DEFAULT ''",
    "source_event_id": "TEXT NOT NULL DEFAULT ''",
    "event_at": "TEXT NOT NULL DEFAULT ''",
    "content_hash": "TEXT NOT NULL DEFAULT ''",
    "sync_status": "TEXT NOT NULL DEFAULT ''",
    "parse_status": "TEXT NOT NULL DEFAULT ''",
    "error_summary": "TEXT NOT NULL DEFAULT ''",
    "consumption_lane_id": "TEXT NOT NULL DEFAULT ''",
    "machine_accessible": "INTEGER NOT NULL DEFAULT 1",
}


AICHATS_EXTRA_TYPED_COLUMNS = {
    "aichat_chat_id": "TEXT NOT NULL DEFAULT ''",
    "source_chat_id": "TEXT NOT NULL DEFAULT ''",
    "source_conversation_id": "TEXT NOT NULL DEFAULT ''",
    "source_session_id": "TEXT NOT NULL DEFAULT ''",
    "source_thread_id": "TEXT NOT NULL DEFAULT ''",
    "source_message_id": "TEXT NOT NULL DEFAULT ''",
    "source_parent_message_id": "TEXT NOT NULL DEFAULT ''",
    "source_turn_id": "TEXT NOT NULL DEFAULT ''",
    "source_row_number": "INTEGER NOT NULL DEFAULT 0",
    "role": "TEXT NOT NULL DEFAULT ''",
    "model": "TEXT NOT NULL DEFAULT ''",
    "content_text": "TEXT NOT NULL DEFAULT ''",
    "content_json": "TEXT NOT NULL DEFAULT '{}'",
    "tool_name": "TEXT NOT NULL DEFAULT ''",
    "tool_provider": "TEXT NOT NULL DEFAULT ''",
    "input_tokens": "INTEGER NOT NULL DEFAULT 0",
    "output_tokens": "INTEGER NOT NULL DEFAULT 0",
    "reasoning_tokens": "INTEGER NOT NULL DEFAULT 0",
    "cached_input_tokens": "INTEGER NOT NULL DEFAULT 0",
    "cache_creation_input_tokens": "INTEGER NOT NULL DEFAULT 0",
    "cache_read_input_tokens": "INTEGER NOT NULL DEFAULT 0",
    "tool_tokens": "INTEGER NOT NULL DEFAULT 0",
    "total_tokens": "INTEGER NOT NULL DEFAULT 0",
    "estimated_cost_usd": "TEXT NOT NULL DEFAULT ''",
    "cost_source": "TEXT NOT NULL DEFAULT ''",
    "cost_confidence": "TEXT NOT NULL DEFAULT ''",
}


AICHATS_TYPED_COLUMNS = {**CHILD_TYPED_COLUMNS, **AICHATS_EXTRA_TYPED_COLUMNS}


SUITE_DATA_REGISTRY_TABLE = {
    "name": "suite_data_registry",
    "columns": [
        "registry_id TEXT PRIMARY KEY",
        "registry_level TEXT NOT NULL",
        "parent_table TEXT NOT NULL DEFAULT 'palimpsest'",
        "child_table TEXT NOT NULL DEFAULT ''",
        "row_type TEXT NOT NULL DEFAULT ''",
        "source_lane_id TEXT NOT NULL DEFAULT ''",
        "source_family TEXT NOT NULL DEFAULT ''",
        "source_provider TEXT NOT NULL DEFAULT ''",
        "consumption_lane_id TEXT NOT NULL DEFAULT ''",
        "consumption_family TEXT NOT NULL DEFAULT ''",
        "id_field_name TEXT NOT NULL DEFAULT ''",
        "id_prefix TEXT NOT NULL DEFAULT ''",
        "id_level TEXT NOT NULL DEFAULT ''",
        "required_fields_json TEXT NOT NULL DEFAULT '[]'",
        "indexed_fields_json TEXT NOT NULL DEFAULT '[]'",
        "allowed_child_table TEXT NOT NULL DEFAULT ''",
        "palimpsest_required INTEGER NOT NULL DEFAULT 0",
        "machine_accessible INTEGER NOT NULL DEFAULT 1",
        "privacy_level TEXT NOT NULL DEFAULT 'private'",
        "status TEXT NOT NULL DEFAULT 'active'",
        "cardinality TEXT NOT NULL DEFAULT ''",
        "parent_link_rule TEXT NOT NULL DEFAULT ''",
        "row_scope TEXT NOT NULL DEFAULT ''",
        "description TEXT NOT NULL DEFAULT ''",
        "metadata_json TEXT NOT NULL DEFAULT '{}'",
        "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        "updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        "CHECK (registry_id <> '')",
        "CHECK (registry_level IN ('system','table','row_type','source_lane','consumption_lane','id_rule','index_rule','privacy_rule','cardinality','content_type','annotation_version'))",
    ],
}


SUITE_DATA_REGISTRY_INDEXES = [
    (
        "ux_suite_data_registry_identity",
        "CREATE UNIQUE INDEX IF NOT EXISTS ux_suite_data_registry_identity "
        "ON suite_data_registry(registry_level,child_table,row_type,source_lane_id,consumption_lane_id,id_field_name,id_level)",
    ),
    (
        "ix_suite_data_registry_child_type",
        "CREATE INDEX IF NOT EXISTS ix_suite_data_registry_child_type ON suite_data_registry(child_table,row_type,status)",
    ),
    (
        "ix_suite_data_registry_source_lane",
        "CREATE INDEX IF NOT EXISTS ix_suite_data_registry_source_lane ON suite_data_registry(source_lane_id,source_provider,status)",
    ),
    (
        "ix_suite_data_registry_consumption_lane",
        "CREATE INDEX IF NOT EXISTS ix_suite_data_registry_consumption_lane ON suite_data_registry(consumption_lane_id,status)",
    ),
    (
        "ix_suite_data_registry_cardinality",
        "CREATE INDEX IF NOT EXISTS ix_suite_data_registry_cardinality ON suite_data_registry(cardinality,parent_link_rule)",
    ),
]


def child_extra_columns(table_name: str) -> list[tuple[str, str]]:
    """[(column_def, metadata_json_key)] of typed columns for a satellite."""
    return CHILD_TABLE_EXTRA_COLUMNS.get(table_name, [])


def child_table_columns(table_name: str) -> list[str]:
    id_column = CHILD_TABLE_ID_COLUMNS[table_name]
    columns = [
        f"{id_column} TEXT PRIMARY KEY",
        "palimpsest_id TEXT NOT NULL",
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
        # Annotation layer (#9): filled by the annotator, never overwritten by source rebuilds.
        "annotation_json TEXT NOT NULL DEFAULT '{}'",
        "label TEXT NOT NULL DEFAULT ''",
        "created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
        "updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP",
    ]
    columns.extend(column_def for column_def, _ in child_extra_columns(table_name))
    columns.extend(f"{name} {declaration}" for name, declaration in CHILD_TYPED_COLUMNS.items())
    if table_name == "aichats":
        columns.extend(f"{name} {declaration}" for name, declaration in AICHATS_EXTRA_TYPED_COLUMNS.items())
    columns.extend([
        f"CHECK ({id_column} <> '')",
        "CHECK (palimpsest_id <> '')",
        "CHECK (title <> '')",
        "CHECK (json_valid(metadata_json))",
        "FOREIGN KEY(palimpsest_id) REFERENCES palimpsest(palimpsest_id) ON DELETE CASCADE",
    ])
    return columns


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

CHILD_TYPED_INDEXES = [
    (
        f"ix_{table_name}_row_type_lane",
        f"CREATE INDEX IF NOT EXISTS ix_{table_name}_row_type_lane ON {table_name}(row_type,source_lane_id)",
    )
    for table_name in CHILD_TABLE_NAMES
] + [
    (
        f"ix_{table_name}_source_record_row_type",
        f"CREATE INDEX IF NOT EXISTS ix_{table_name}_source_record_row_type ON {table_name}(source_record_id,row_type,updated_at DESC)",
    )
    for table_name in CHILD_TABLE_NAMES
] + [
    (
        f"ix_{table_name}_source_event",
        f"CREATE INDEX IF NOT EXISTS ix_{table_name}_source_event ON {table_name}(source_event_id)",
    )
    for table_name in CHILD_TABLE_NAMES
] + [
    (
        f"ix_{table_name}_source_artifact",
        f"CREATE INDEX IF NOT EXISTS ix_{table_name}_source_artifact ON {table_name}(source_artifact_id)",
    )
    for table_name in CHILD_TABLE_NAMES
] + [
    (
        f"ix_{table_name}_event_at",
        f"CREATE INDEX IF NOT EXISTS ix_{table_name}_event_at ON {table_name}(event_at)",
    )
    for table_name in CHILD_TABLE_NAMES
] + [
    (
        f"ix_{table_name}_content_hash",
        f"CREATE INDEX IF NOT EXISTS ix_{table_name}_content_hash ON {table_name}(content_hash)",
    )
    for table_name in CHILD_TABLE_NAMES
] + [
    (
        "ix_aichats_sync_status_event_at",
        "CREATE INDEX IF NOT EXISTS ix_aichats_sync_status_event_at ON aichats(sync_status,event_at DESC)",
    )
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
            COALESCE(CAST(json_extract(link.value, '$.is_openable') AS INTEGER), 0) AS is_openable,
            COALESCE(CAST(json_extract(link.value, '$.is_private') AS INTEGER), 1) AS is_private,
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
    "v_notes_readable": """
        CREATE VIEW IF NOT EXISTS v_notes_readable AS
        SELECT n.note_id, n.title, n.happened_at AS noted_at, n.captured_at,
               n.ocr_status, n.ocr_engine, n.ocr_char_count,
               n.image_width, n.image_height, n.image_size_bytes,
               n.image_path, substr(n.ocr_text, 1, 280) AS ocr_preview,
               n.palimpsest_id
        FROM notes n
        ORDER BY n.captured_at DESC
    """,
    "v_media_readable": """
        CREATE VIEW IF NOT EXISTS v_media_readable AS
        SELECT m.media_id, m.title, m.media_type, m.mime_type,
               m.happened_at AS captured_on, m.captured_at,
               m.image_width, m.image_height,
               m.original_size_bytes, m.stored_size_bytes,
               CASE WHEN m.original_size_bytes > 0
                    THEN round(100.0 * (m.original_size_bytes - m.stored_size_bytes) / m.original_size_bytes, 1)
                    ELSE 0 END AS saved_pct,
               m.compressed, m.stored_path, m.original_path, m.palimpsest_id
        FROM media m
        ORDER BY m.captured_at DESC
    """,
    "v_communications_readable": """
        CREATE VIEW IF NOT EXISTS v_communications_readable AS
        SELECT c.communication_id, c.title, c.sender, c.message_type,
               c.happened_at AS sent_at, c.captured_at,
               c.media_count, c.transcription_status, c.voice_note_status,
               c.room_id, c.event_id, c.source_record_id, c.palimpsest_id
        FROM communications c
        ORDER BY c.happened_at DESC, c.captured_at DESC
    """,
}


# Persistent views DBeaver should show (only ones over real product tables, so they
# survive the connection — unlike the compat views, which are connection-local TEMP).
PALIMPSEST_DBEAVER_VIEWS = {
    name: PALIMPSEST_READABLE_VIEWS[name]
    for name in ("v_palimpsest_join_map", "v_notes_readable", "v_media_readable", "v_communications_readable")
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
    "timeline",
    "readiness",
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
    SUITE_DATA_REGISTRY_TABLE["name"],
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
        _drop_table_if_present(conn, SUITE_DATA_REGISTRY_TABLE["name"])

    registry_columns = ",\n            ".join(SUITE_DATA_REGISTRY_TABLE["columns"])
    conn.execute(f'CREATE TABLE IF NOT EXISTS "{SUITE_DATA_REGISTRY_TABLE["name"]}"(\n            {registry_columns}\n        )')
    for _, sql in SUITE_DATA_REGISTRY_INDEXES:
        conn.execute(sql)
    columns = ",\n            ".join(PALIMPSEST_TABLE["columns"])
    conn.execute(f'CREATE TABLE IF NOT EXISTS "{PALIMPSEST_TABLE["name"]}"(\n            {columns}\n        )')
    for _, sql in PALIMPSEST_INDEXES:
        conn.execute(sql)
    for child_name in CHILD_TABLE_NAMES:
        child_columns = ",\n            ".join(child_table_columns(child_name))
        conn.execute(f'CREATE TABLE IF NOT EXISTS "{child_name}"(\n            {child_columns}\n        )')
    for _, sql in CHILD_TABLE_INDEXES:
        conn.execute(sql)
    child_typed_columns_present = all(
        any(str(row["name"]) == "row_type" for row in conn.execute(f'PRAGMA table_info("{table_name}")'))
        for table_name in CHILD_TABLE_NAMES
    )
    if child_typed_columns_present:
        for _, sql in CHILD_TYPED_INDEXES:
            conn.execute(sql)
    pg = suite_db.is_postgres()
    for sql in PALIMPSEST_COMPAT_VIEWS.values():
        # json_each/json_extract are translated to PG equivalents by the suite_db adapter.
        conn.execute(sql.replace("CREATE VIEW", "CREATE TEMP VIEW", 1))
    # Persistent readable views for DBeaver (survive the connection). Best-effort on
    # SQLite. On Postgres these are SKIPPED entirely: a failed CREATE inside a
    # transaction aborts the whole transaction (poisoning later statements), and the
    # app's queries don't need them. On Postgres, open the raw tables in a GUI — the
    # *_json columns are plain text JSON, readable as-is. (Flattened PG views are a
    # possible future enhancement using savepoints.)
    if pg:
        for view_name in PALIMPSEST_DBEAVER_VIEWS:
            conn.execute(f'DROP VIEW IF EXISTS "{view_name}"')
        return
    for sql in PALIMPSEST_DBEAVER_VIEWS.values():
        try:
            conn.execute(sql)
        except Exception:
            pass


def _drop_view_if_present(conn: sqlite3.Connection, name: str) -> None:
    row = conn.execute("SELECT type FROM sqlite_master WHERE name = ?", (name,)).fetchone()
    if row and row[0] == "view":
        conn.execute(f'DROP VIEW "{name}"')


def _drop_table_if_present(conn: sqlite3.Connection, name: str) -> None:
    row = conn.execute("SELECT type FROM sqlite_master WHERE name = ?", (name,)).fetchone()
    if row and row[0] == "table":
        conn.execute(f'DROP TABLE "{name}"')
