"""Charts child table lanes."""

from backend.children.shared import consumption_lane, source_lane
from backend.path_policy import PRATIKR_FRONTEND_ROOT

TABLE = "charts"

SPEC = {
    "table": TABLE,
    "label": "Charts",
    "parent_table": "palimpsest",
    "parent_kind": "chart",
    "child_id_column": "chart_id",
    "default_row_type": "chart",
    "row_types": ("chart", "datapoint", "annotation", "source_artifact"),
    "locks": ("public-data adapter only",),
    "source_lanes": [
        source_lane("pratikr_public_data", label="Pratikr public data", mechanism="simple_adapter", provider="charts_annotations_json", storage="charts annotations JSON -> charts rows", current_path=str(PRATIKR_FRONTEND_ROOT / "public" / "data" / "charts-annotations.json"), target_home="data/children/charts"),
    ],
    "consumption_lanes": [
        consumption_lane("chart_browser", label="Chart browser", consumer="tools_ui"),
        consumption_lane("search", label="Search", consumer="search_ui"),
    ],
}
