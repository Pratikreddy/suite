#!/usr/bin/env python3
"""AI chat tools: one local pull tool, plus held remote pull."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.children.shared import tool

LEGACY_ASSISTANT_USAGE_INDEX = ROOT / "palimpsest" / "tools" / "assistant_usage_index.py"

TOOLS = [
    tool(
        "aichats_pull",
        label="AI chat local pull",
        table="aichats",
        mechanism="full_tool",
        status="active",
        action_path="/api/palimpsest/actions/aichat/local-pull",
        entrypoint="backend/children/aichats/tools.py append",
        notes="One pull tool covers the four AI chat lanes and appends/upserts only changed rows.",
    ),
    tool(
        "aichats_dot47_pull",
        label=".47 AI chat pull",
        table="aichats",
        mechanism="held_tool",
        status="held",
        action_path="/api/palimpsest/actions/aichat/dot47-pull",
        entrypoint="",
        notes="Human-gated remote pull; local pull is the active path.",
    ),
]


def main() -> int:
    sys.argv = [str(LEGACY_ASSISTANT_USAGE_INDEX), *sys.argv[1:]]
    runpy.run_path(str(LEGACY_ASSISTANT_USAGE_INDEX), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
