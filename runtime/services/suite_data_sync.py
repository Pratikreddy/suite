#!/usr/bin/env python3
"""Compatibility entrypoint for the Suite sync manager.

The real implementation lives in backend/sync/manager.py. This path stays so
old launchers, Matrix materialization, and existing commands do not break.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.sync.manager import (  # noqa: F401
    aichat_pull_sync,
    inventory,
    main,
    status,
    sync_all,
    sync_table,
)


if __name__ == "__main__":
    raise SystemExit(main())
