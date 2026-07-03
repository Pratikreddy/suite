"""YouTube child table lanes."""

from backend.children.shared import consumption_lane, source_lane
from backend.path_policy import PRATIKR_FRONTEND_ROOT

TABLE = "youtube"

SPEC = {
    "table": TABLE,
    "label": "YouTube",
    "parent_table": "palimpsest",
    "parent_kind": "youtube",
    "child_id_column": "youtube_id",
    "default_row_type": "video",
    "row_types": ("video", "channel", "transcript_segment", "source_artifact"),
    "locks": ("public-data adapter only",),
    "source_lanes": [
        source_lane("youtube", label="YouTube public data", mechanism="simple_adapter", provider="youtube_videos_json", storage="youtube-videos.json -> youtube rows", current_path=str(PRATIKR_FRONTEND_ROOT / "public" / "data" / "youtube-videos.json"), target_home="data/children/youtube"),
    ],
    "consumption_lanes": [
        consumption_lane("video_browser", label="Video browser", consumer="tools_ui"),
        consumption_lane("search", label="Search", consumer="search_ui"),
    ],
}
