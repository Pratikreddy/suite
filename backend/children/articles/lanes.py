"""Articles child table lanes."""

from backend.children.shared import consumption_lane, source_lane
from backend.path_policy import PRATIKR_FRONTEND_ROOT

TABLE = "articles"

SPEC = {
    "table": TABLE,
    "label": "Articles",
    "parent_table": "palimpsest",
    "parent_kind": "article",
    "child_id_column": "article_id",
    "default_row_type": "article",
    "row_types": ("article", "section", "source_artifact", "annotation"),
    "locks": ("public-data adapter only",),
    "source_lanes": [
        source_lane("pratikr_public_data", label="Pratikr articles", mechanism="simple_adapter", provider="articles_ts", storage="articles.ts/public feed -> articles rows", current_path=str(PRATIKR_FRONTEND_ROOT / "src" / "lib" / "articles.ts"), target_home="data/children/articles"),
        source_lane("public_suite_feed", label="Public Suite feed", mechanism="simple_adapter", provider="public_suite_feed_json", storage="public suite feed JSON -> articles rows", current_path=str(PRATIKR_FRONTEND_ROOT / "public" / "data" / "public-suite-feed.json"), target_home="data/children/articles/feed"),
    ],
    "consumption_lanes": [
        consumption_lane("article_browser", label="Article browser", consumer="tools_ui"),
        consumption_lane("newspaper", label="Newspaper", consumer="newspaper_ui"),
        consumption_lane("search", label="Search", consumer="search_ui"),
    ],
}
