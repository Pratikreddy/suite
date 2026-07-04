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

MATRIX_COLLECT = ROOT / "backend" / "children" / "communications" / "matrix_collect.py"
MATRIX_RAG_BOT = ROOT / "backend" / "children" / "communications" / "matrix_rag_bot.py"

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
    tool(
        "matrix_whis_rag",
        label="Matrix Whis RAG replies",
        table="communications",
        mechanism="daemon",
        status="ready",
        action_path="",
        entrypoint="backend/children/communications/matrix_rag_bot.py watch --kind tweet --reply-mode addressed --send --start-from-now",
        notes="Whis-style Matrix responder. Uses Palimpsest/RAG retrieval with tweet father rows as the default kind; starts from the current Matrix cursor and answers normal text only in the configured/single communications room.",
    ),
]


def main() -> int:
    sys.argv = [str(MATRIX_COLLECT), *sys.argv[1:]]
    runpy.run_path(str(MATRIX_COLLECT), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
