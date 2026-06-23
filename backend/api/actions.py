"""Compatibility wrapper for current action dispatch."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVICES = ROOT / "runtime" / "services"
if str(SERVICES) not in sys.path:
    sys.path.insert(0, str(SERVICES))

from suite_read_api import action_post_payload  # noqa: F401
