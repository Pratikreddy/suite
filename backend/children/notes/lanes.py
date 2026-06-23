"""Notes child table lanes."""

from backend.children.shared import consumption_lane, source_lane

TABLE = "notes"

SPEC = {
    "table": TABLE,
    "label": "Notes",
    "parent_table": "palimpsest",
    "parent_kind": "note",
    "child_id_column": "note_id",
    "default_row_type": "note",
    "row_types": ("note", "image", "ocr_text", "source_artifact"),
    "locks": ("held until real source rows exist",),
    "source_lanes": [
        source_lane("notes_ocr", label="Notes OCR", mechanism="held_tool", provider="notes_extract", storage="image -> OCR text -> notes rows", current_path="runtime/notes-ocr-preview.html", target_home="data/children/notes", status="held", notes="Preview exists; no source rows are active yet."),
    ],
    "consumption_lanes": [
        consumption_lane("note_browser", label="Note browser", consumer="tools_ui", status="held"),
        consumption_lane("ocr_search", label="OCR search", consumer="search_ui", status="held"),
    ],
}
