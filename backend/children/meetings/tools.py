#!/usr/bin/env python3
"""Meeting child tools. Behavior delegates to the locked meeting bric."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.children.shared import tool

LEGACY_MEETING_BRIC = ROOT / "palimpsest" / "meeting-extractor" / "scripts" / "meeting_bric.py"

TOOLS = [
    tool(
        "meeting_extract",
        label="Meeting Extractor",
        table="meetings",
        mechanism="full_tool",
        status="locked_active",
        action_path="/api/palimpsest/actions/meeting/start",
        entrypoint="backend/children/meetings/tools.py ingest",
        notes="Locked behavior; this wrapper only moves the entrypoint into the child folder.",
    ),
    tool(
        "meeting_scan_desktop",
        label="Scan Desktop recording",
        table="meetings",
        mechanism="full_tool",
        status="locked_active",
        action_path="/api/palimpsest/actions/meeting/scan-desktop",
        entrypoint="backend/children/meetings/tools.py ingest --latest-desktop",
        notes="Locked behavior; no storage move is performed by this cleanup.",
    ),
]


def main() -> int:
    sys.argv = [str(LEGACY_MEETING_BRIC), *sys.argv[1:]]
    runpy.run_path(str(LEGACY_MEETING_BRIC), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
