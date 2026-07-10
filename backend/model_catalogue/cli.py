"""Local administrative importer for the supplied provider catalogue report."""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime
from pathlib import Path

from backend.db.connection import connect

from .service import import_openrouter_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="suite-model-catalogue")
    parser.add_argument("report", type=Path)
    parser.add_argument("--checked-at", required=True)
    args = parser.parse_args(argv)
    checked_at = datetime.fromisoformat(args.checked_at.replace("Z", "+00:00"))
    dsn = os.environ.get("SUITE_DATABASE_URL", "").strip()
    if not dsn:
        raise SystemExit("SUITE_DATABASE_URL is required")
    connection = connect(dsn)
    try:
        result = import_openrouter_report(connection, args.report, checked_at=checked_at)
    finally:
        connection.close()
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
