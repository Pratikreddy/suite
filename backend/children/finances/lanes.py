"""Finance child table lanes."""

from backend.children.shared import consumption_lane, source_lane

TABLE = "finances"

UNIONBANK_DATA_POINTS = (
    "Union Bank PDFs are parsed locally with LiteParse v2",
    "statement_id links transactions back to the source statement",
    "txn_key groups repeated extracts without dropping any occurrence",
    "extraction_tool is always liteparse_v2 for new finance extraction",
    "validation summaries compare parser quality without blocking import",
)

PHONEPE_DATA_POINTS = (
    "PhonePe PDFs are parsed locally with LiteParse v2",
    "PhonePe rows stay source-tagged and are not silently merged into Union Bank",
    "transaction keys keep all rows linkable while preserving source provenance",
)

UNIONBANK_BACKFILL_POINTS = (
    "Historical Union Bank rows are imported as stored backfill only",
    "No OpenAI scraping or extraction action is registered in Suite",
    "backfill rows stay source-tagged so LiteParse rows remain separately auditable",
)

SPEC = {
    "table": TABLE,
    "label": "Finances",
    "parent_table": "palimpsest",
    "parent_kind": "finance",
    "child_id_column": "finance_id",
    "default_row_type": "transaction",
    "row_types": (
        "source",
        "sync_run",
        "validation_run",
        "statement",
        "transaction",
        "page",
        "quality_alert",
        "manual_group",
    ),
    "locks": (
        "LiteParse-only active extraction",
        "all parsed transactions retained",
        "mother owns finance_id and palimpsest_id rules",
        "no stored PDF passwords or local password settings",
        "no finance table column bloat",
    ),
    "field_groups": [
        {
            "label": "Mother + father IDs",
            "columns": (
                "finance_id",
                "palimpsest_id",
                "statement_id",
                "txn_key",
                "source_record_id",
                "source_event_id",
            ),
            "meaning": "Mother registers finance child IDs and father join IDs. Finance rows do not invent IDs outside registry rules.",
        },
        {
            "label": "Ledger display",
            "columns": (
                "finance_date",
                "description_text",
                "amount_signed_paise",
                "balance_after_paise",
                "currency",
                "bank_ref",
            ),
            "meaning": "Compact ledger fields for scanning, default tables, and private search.",
        },
        {
            "label": "LiteParse provenance",
            "columns": (
                "source_kind",
                "extraction_tool",
                "canonical_priority",
                "quality_state",
                "source_lane_id",
                "source_artifact_path",
                "metadata_json",
            ),
            "meaning": "Shows which LiteParse lane produced the row and keeps detailed extraction evidence in metadata.",
        },
    ],
    "source_lanes": [
        source_lane(
            "unionbank_liteparse",
            label="Union Bank LiteParse",
            mechanism="full_tool",
            provider="liteparse_v2",
            storage="PDF text parse + validation summary + transactions -> finances",
            current_path="/Users/p/Desktop/main/statements/unionbank_service",
            target_home="data/children/finances/unionbank-liteparse",
            data_points=UNIONBANK_DATA_POINTS,
            tool_ids=("finance_liteparse_validate", "finance_extract", "finance_sync"),
        ),
        source_lane(
            "unionbank_backfill",
            label="Union Bank stored backfill",
            mechanism="sqlite_adapter",
            provider="stored_historical_extract",
            storage="stored historical rows in provider SQLite -> finances",
            current_path="/Users/p/Desktop/main/statements/unionbank_service/data/app.db",
            target_home="data/children/finances/unionbank-backfill",
            data_points=UNIONBANK_BACKFILL_POINTS,
            tool_ids=("finance_sync",),
        ),
        source_lane(
            "phonepe_liteparse",
            label="PhonePe LiteParse",
            mechanism="sqlite_adapter",
            provider="liteparse_v2",
            storage="stored PhonePe LiteParse rows -> finances",
            current_path="/Users/p/Desktop/main/statements/unionbank_service/data/app.db",
            target_home="data/children/finances/phonepe-liteparse",
            data_points=PHONEPE_DATA_POINTS,
            tool_ids=("finance_sync",),
        ),
    ],
    "consumption_lanes": [
        consumption_lane("finance_tool", label="Finance tool", consumer="tools_ui"),
        consumption_lane("ledger_browser", label="Ledger browser", consumer="tools_ui"),
        consumption_lane("extraction_quality", label="Extraction quality", consumer="tools_ui"),
        consumption_lane("palimpsest_search", label="Private search", consumer="palimpsest"),
    ],
}
