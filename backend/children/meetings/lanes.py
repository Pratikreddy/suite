"""Meeting child table lanes."""

from backend.children.shared import consumption_lane, source_lane

TABLE = "meetings"

SPEC = {
    "table": TABLE,
    "label": "Meetings",
    "parent_table": "palimpsest",
    "parent_kind": "meeting",
    "child_id_column": "meeting_id",
    "default_row_type": "meeting",
    "row_types": ("source", "sync_run", "meeting", "transcript_segment", "speaker", "media_artifact", "summary", "action_item"),
    "locks": ("meeting extractor behavior locked", "existing videos/transcripts locked", "no storage move without explicit approval"),
    "source_lanes": [
        source_lane("meeting_bric", label="Meeting extractor", mechanism="full_tool", provider="meeting_bric", storage="manifest + transcript + compressed proxy + screenshots -> meetings", current_path="palimpsest/meeting-extractor/library", target_home="data/children/meetings/library"),
        source_lane("screen_recordings", label="Screen recordings", mechanism="source_drop", provider="desktop_files", storage="raw recordings selected by tool", current_path="/Users/p/Desktop", target_home="data/children/meetings/inbox"),
        source_lane("transcripts", label="Transcripts", mechanism="adapter", provider="meeting_bric", storage="text transcript artifacts linked by manifest", current_path="palimpsest/meeting-extractor/library/*/transcripts*", target_home="data/children/meetings/transcripts"),
    ],
    "consumption_lanes": [
        consumption_lane("meeting_library", label="Meeting library", consumer="tools_ui"),
        consumption_lane("transcript_viewer", label="Transcript viewer", consumer="tools_ui"),
        consumption_lane("palimpsest_timeline", label="Timeline", consumer="palimpsest"),
    ],
}
