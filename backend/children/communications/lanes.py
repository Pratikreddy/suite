"""Communications child table lanes."""

from backend.children.shared import consumption_lane, source_lane

TABLE = "communications"

SPEC = {
    "table": TABLE,
    "label": "Communications",
    "parent_table": "palimpsest",
    "parent_kind": "communication",
    "child_id_column": "communication_id",
    "default_row_type": "message",
    "row_types": ("source", "sync_run", "room", "conversation", "message", "media_ref", "sender", "event"),
    "locks": ("Matrix event history locked", "collector is daemon, not HTTP port", "storage moved with compatibility links preserved"),
    "source_lanes": [
        source_lane("matrix_element", label="Matrix/Element", mechanism="daemon", provider="matrix_collect", storage="matrix-events.jsonl -> communications", current_path="data/children/communications/runtime/matrix-events.jsonl", target_home="data/children/communications/runtime"),
        source_lane("media_refs", label="Matrix media refs", mechanism="adapter", provider="matrix_collect", storage="Matrix media files linked to media table", current_path="data/children/communications/runtime/media", target_home="data/children/communications/runtime/media"),
    ],
    "consumption_lanes": [
        consumption_lane("conversation_browser", label="Conversation browser", consumer="tools_ui"),
        consumption_lane("palimpsest_timeline", label="Timeline", consumer="palimpsest"),
    ],
}
