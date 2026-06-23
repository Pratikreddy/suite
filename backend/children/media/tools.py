#!/usr/bin/env python3
"""Media child tools."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.children.shared import tool

LEGACY_MEDIA_INGEST = ROOT / "palimpsest" / "tools" / "media_ingest.py"

TOOLS = [
    tool(
        "media_ingest",
        label="Compress and store media",
        table="media",
        mechanism="full_tool",
        status="active",
        action_path="/api/palimpsest/actions/media/ingest",
        entrypoint="backend/children/media/tools.py --path <file>",
        notes="Used for screenshots/proofs and general media rows.",
    ),
]


def main() -> int:
    sys.argv = [str(LEGACY_MEDIA_INGEST), *sys.argv[1:]]
    runpy.run_path(str(LEGACY_MEDIA_INGEST), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
