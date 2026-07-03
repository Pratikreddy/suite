"""Media child table lanes."""

from backend.children.shared import consumption_lane, source_lane

TABLE = "media"

SPEC = {
    "table": TABLE,
    "label": "Media",
    "parent_table": "palimpsest",
    "parent_kind": "media",
    "child_id_column": "media_id",
    "default_row_type": "media",
    "row_types": ("media", "derivative", "compression_event", "source_artifact", "desktop_screenshot"),
    "locks": ("existing media index locked", "append-only screenshot/media ingest"),
    "source_lanes": [
        source_lane("media_library", label="Media library", mechanism="full_tool", provider="media_ingest", storage="image/audio artifacts + media-index.jsonl -> media rows", current_path="data/children/media/runtime", target_home="data/children/media/runtime"),
        source_lane("screenshots", label="Screenshots", mechanism="full_tool", provider="media_ingest", storage="proof/inbox screenshots + media-index.jsonl -> media rows", current_path="agent-ops/proof and data/children/media/inbox", target_home="data/children/media/runtime"),
    ],
    "consumption_lanes": [
        consumption_lane("media_browser", label="Media browser", consumer="tools_ui"),
        consumption_lane("proof_evidence", label="Proof evidence", consumer="agent_ops"),
        consumption_lane("palimpsest_timeline", label="Timeline", consumer="palimpsest"),
    ],
}
