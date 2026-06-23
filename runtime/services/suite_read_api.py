#!/usr/bin/env python3
"""Compatibility entrypoint for the Suite read API.

The real implementation lives in backend/api/read_api.py. This path remains so
start.sh, old imports, and existing scripts keep working.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVICES = ROOT / "runtime" / "services"
for path in (ROOT, SERVICES):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from backend.api import read_api as _impl

for _name in dir(_impl):
    if _name.startswith("__"):
        continue
    globals()[_name] = getattr(_impl, _name)

main = _impl.main


if __name__ == "__main__":
    main()
