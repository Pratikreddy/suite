"""Maps child table lanes."""

from backend.children.shared import consumption_lane, source_lane
from backend.path_policy import PRATIKR_FRONTEND_ROOT

TABLE = "maps"

SPEC = {
    "table": TABLE,
    "label": "Maps",
    "parent_table": "palimpsest",
    "parent_kind": "map",
    "child_id_column": "map_id",
    "default_row_type": "map",
    "row_types": ("map", "marker", "region", "annotation", "source_artifact"),
    "locks": ("public-data adapter only",),
    "source_lanes": [
        source_lane("pratikr_public_data", label="Pratikr public data", mechanism="simple_adapter", provider="maps_annotations_json", storage="maps annotations JSON -> maps rows", current_path=str(PRATIKR_FRONTEND_ROOT / "public" / "data" / "maps-annotations.json"), target_home="data/children/maps"),
    ],
    "consumption_lanes": [
        consumption_lane("map_browser", label="Map browser", consumer="tools_ui"),
        consumption_lane("search", label="Search", consumer="search_ui"),
    ],
}
