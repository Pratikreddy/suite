"""Gmail child table lanes."""

from backend.children.shared import consumption_lane, source_lane

TABLE = "gmail"

SPEC = {
    "table": TABLE,
    "label": "Gmail",
    "parent_table": "palimpsest",
    "parent_kind": "gmail",
    "child_id_column": "gmail_id",
    "default_row_type": "message",
    "row_types": ("message", "thread", "label", "sync_run", "cleanup_candidate"),
    "locks": (
        "read-only pull by default",
        "cleanup actions require explicit approval",
        "raw message bodies stay local/private",
    ),
    "source_lanes": [
        source_lane(
            "gmail_api",
            label="Gmail API",
            mechanism="api_poll",
            provider="gmail.googleapis.com",
            storage="Gmail message ids/full message records -> gmail child rows",
            current_path="data/children/google/runtime/gmail",
            target_home="data/children/google/runtime/gmail",
            data_points=["message_id", "thread_id", "label_ids", "history_id", "internal_date", "headers", "attachments"],
            tool_ids=["gmail_pull"],
        ),
        source_lane(
            "google_takeout_gmail",
            label="Gmail Takeout",
            mechanism="source_archive",
            provider="takeout.google.com",
            storage="MBOX/Takeout exports -> gmail child rows",
            current_path="external/manual-download",
            target_home="data/children/google/takeout/gmail",
            status="planned_full_source",
            notes="Best full-fidelity backfill path if API limits or history gaps appear.",
            data_points=["mbox_path", "message_id", "thread_headers", "file_sha256", "export_created_at"],
            tool_ids=["gmail_takeout_scan"],
        ),
    ],
    "consumption_lanes": [
        consumption_lane("mail_browser", label="Mail browser", consumer="tools_ui"),
        consumption_lane("cleanup_queue", label="Cleanup queue", consumer="operator_review"),
        consumption_lane("palimpsest_timeline", label="Timeline", consumer="palimpsest"),
    ],
}
