"""X/Twitter child table lanes."""

from backend.children.shared import consumption_lane, source_lane

TABLE = "x"

SPEC = {
    "table": TABLE,
    "label": "X posts",
    "parent_table": "palimpsest",
    "parent_kind": "tweet",
    "child_id_column": "x_id",
    "default_row_type": "post",
    "row_types": (
        "source",
        "sync_run",
        "post",
        "comment",
        "thread_context",
        "image",
        "video",
        "github_repo",
        "repo_snapshot",
        "external_page",
        "page_snapshot",
        "screenshot",
        "media_ref",
        "author",
        "metric",
    ),
    "locks": ("existing X extractor behavior locked", "append/upsert only"),
    "source_lanes": [
        source_lane("x_scraper", label="X scraper", mechanism="full_tool", provider="twit_db", storage="twit SQLite posts/comments -> x child rows", current_path="data/children/x/runtime/db/twit.db", target_home="data/children/x/runtime"),
        source_lane(
            "x_fx_recapture",
            label="X lite recapture (fxtwitter HTTP)",
            mechanism="http_api",
            provider="fxtwitter",
            storage="twit post_versions source=fx_recapture (orig images, mp4 videos, quoted posts) + media files <status>.imageN/.videoN",
            current_path="data/children/x/runtime/db/twit.db",
            target_home="data/children/x/runtime/media",
            notes="2026-07-04 browser-free replacement for the Chrome recapture path; tool at agent-ops/onetime/x_recapture_lite.py; campaign 2026-07-04-lite covered 1537/1540 posts.",
        ),
    ],
    "consumption_lanes": [
        consumption_lane("palimpsest_timeline", label="Timeline", consumer="palimpsest"),
        consumption_lane("post_browser", label="Post browser", consumer="tools_ui"),
        consumption_lane("newspaper", label="Newspaper", consumer="newspaper_ui"),
    ],
}
