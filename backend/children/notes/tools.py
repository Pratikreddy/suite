"""Notes tools."""

from backend.children.shared import tool

TOOLS = [
    tool("notes_ingest", label="Notes OCR", table="notes", mechanism="held_tool", status="held", action_path="", entrypoint="palimpsest/tools/notes_extract.py", notes="Registered but blocked until source rows exist."),
]
