"""Single code config surface for Suite backend paths and service ports."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime"
DATA_ROOT = ROOT / "data"

PORTS = {
    "read_api": int(os.environ.get("SUITE_READ_API_PORT", "8790")),
    "palimpsest_ui": int(os.environ.get("SUITE_PALIMPSEST_PORT", "8788")),
    "metabase": int(os.environ.get("METABASE_PORT", "3030")),
    "postgres": int(os.environ.get("SUITE_PG_PORT", "5433")),
    "matrix_synapse": int(os.environ.get("SUITE_MATRIX_PORT", "8008")),
}


def runtime_db_config() -> dict[str, Any]:
    path = RUNTIME / "suite-db.json"
    if not path.exists():
        return {"engine": "sqlite", "path": "runtime/db/suite-v1.5.sqlite3"}
    return json.loads(path.read_text(encoding="utf-8"))


def child_data_home(child: str) -> Path:
    return DATA_ROOT / "children" / child
