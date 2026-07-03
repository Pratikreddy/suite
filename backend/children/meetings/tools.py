#!/usr/bin/env python3
"""Meeting child tools. Behavior delegates to the locked meeting bric."""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.children.contracts import compat_tools

MEETING_BRIC = ROOT / "backend" / "children" / "meetings" / "meeting_bric.py"

TOOLS = compat_tools("meetings")


def main() -> int:
    sys.argv = [str(MEETING_BRIC), *sys.argv[1:]]
    runpy.run_path(str(MEETING_BRIC), run_name="__main__")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
