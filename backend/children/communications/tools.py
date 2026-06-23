#!/usr/bin/env python3
"""Communications tools. The Matrix collector remains a daemon."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.children.shared import tool

LEGACY_MATRIX_COLLECT = ROOT / "palimpsest" / "tools" / "matrix_collect.py"

TOOLS = [
    tool(
        "matrix_collect",
        label="Matrix collector",
        table="communications",
        mechanism="daemon",
        status="active",
        action_path="",
        entrypoint="backend/children/communications/tools.py watch --materialize --transcribe",
        notes="No HTTP port; health is process/log based while Synapse lives on 8008.",
    ),
]


def main() -> int:
    sys.argv = [str(LEGACY_MATRIX_COLLECT), *sys.argv[1:]]
    runpy.run_path(str(LEGACY_MATRIX_COLLECT), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
