"""Communications child table lanes."""

from backend.children.shared import consumption_lane, source_lane

TABLE = "communications"

SPEC = {
    "table": TABLE,
    "label": "Whis",
    "parent_table": "palimpsest",
    "parent_kind": "communication",
    "child_id_column": "communication_id",
    "default_row_type": "message",
    "row_types": (
        "source",
        "sync_run",
        "room",
        "conversation",
        "message",
        "media_ref",
        "sender",
        "event",
        "whis_reply",
        "whis_command",
        "whis_tool_event",
    ),
    "locks": ("Matrix event history locked", "collector is daemon, not HTTP port", "storage moved with compatibility links preserved"),
    "source_lanes": [
        source_lane("whis", label="Whis", mechanism="daemon", provider="matrix_whis", storage="Whis Matrix events and replies -> communications", current_path="data/children/communications/runtime", target_home="data/children/communications/runtime"),
    ],
    "consumption_lanes": [],
}
