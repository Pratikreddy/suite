#!/usr/bin/env python3
"""Compatibility shim for explicit meeting sync.

The old version of this script wrote directly through suite_read_api internals.
Meeting ingestion now goes through suite_data_sync.py so no read route or
one-off script can invent its own parent/child ID scheme.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "runtime" / "services") not in sys.path:
    sys.path.insert(0, str(ROOT / "runtime" / "services"))

import suite_data_sync


def sync(insert_only_missing: bool = True) -> dict:
    """Backward-compatible write entrypoint.

    Existing callers should move to suite_data_sync.py. This function is kept so a
    deliberate CLI --upsert can still perform the meeting sync through the manager.
    """
    return suite_data_sync.sync_table("meetings", dry_run=False)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", action="store_true", help="Read-only manager status")
    parser.add_argument("--dry-run", action="store_true", help="Read-only meeting sync preview")
    parser.add_argument("--upsert", action="store_true", help="Write meetings via suite_data_sync.py")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    if args.upsert:
        result = suite_data_sync.sync_table("meetings", dry_run=False)
    elif args.dry_run:
        result = suite_data_sync.sync_table("meetings", dry_run=True)
    else:
        result = suite_data_sync.status()
        result["shim"] = "sync_meetings_direct"
        result["writes"] = False

    print(json.dumps(result, indent=2, sort_keys=True) if args.json else result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
