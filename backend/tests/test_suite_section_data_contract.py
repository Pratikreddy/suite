#!/usr/bin/env python3
"""Regression checks for the Suite section data contract.

These checks protect the Palimpsest/Suite UI from showing empty/deferred data
when compact live counts are available, and from crashing on father-table
registry requests.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api import read_api  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: Any = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {name}")
    else:
        FAIL += 1
        print(f"FAIL  {name}: {detail}")


def test_compact_live_counts_data_model() -> None:
    # Bare compact mode is contract-only (counts deferred so a diagnostic
    # browser tab cannot perturb child tables); counts=1 opts back in.
    status, payload = read_api.build_response("/api/data-model", {"compact": ["1"], "counts": ["1"]})
    tables = {str(row.get("name") or ""): row for row in payload.get("tables", []) if isinstance(row, dict)}
    pal = tables.get("palimpsest") or {}
    check("data-model route ok", status == 200, status)
    check("compact data-model keeps all tables", len(tables) >= 14, sorted(tables))
    check("palimpsest has live row count", isinstance(pal.get("row_count"), int) and pal.get("row_count") > 0, pal)
    bare_status, bare_payload = read_api.build_response("/api/data-model", {"compact": ["1"]})
    bare_pal = {str(r.get("name") or ""): r for r in bare_payload.get("tables", []) if isinstance(r, dict)}.get("palimpsest") or {}
    check("bare compact defers counts", bare_status == 200 and bare_pal.get("row_count") is None, bare_pal.get("row_count"))
    check("palimpsest source is father", pal.get("source_label") == read_api.PRODUCT_SOURCE_LABEL, pal.get("source_label"))
    check("child table has internal source", (tables.get("aichats") or {}).get("source_label") == read_api.CHILD_SOURCE_LABEL, (tables.get("aichats") or {}).get("source_label"))


def test_status_counts_mode_for_suite_ui() -> None:
    payload = read_api.status_payload({"counts": ["1"]})
    dm = payload.get("data_model") if isinstance(payload.get("data_model"), dict) else {}
    tables = {str(row.get("name") or ""): row for row in dm.get("tables", []) if isinstance(row, dict)}
    check("status counts mode is compact", dm.get("compact") is True, dm)
    check("status counts mode is not count-deferred", dm.get("counts_deferred") is not True, dm)
    check("status counts mode reports live palimpsest count", isinstance((tables.get("palimpsest") or {}).get("row_count"), int), tables.get("palimpsest"))
    check("status latency advertises live counts", payload.get("latency", {}).get("live_counts") is True, payload.get("latency"))


def test_registry_palimpsest_father_request() -> None:
    payload = read_api.registry_api_payload({"table": ["palimpsest"]})
    check("registry palimpsest returns father", payload.get("father_table_requested") is True, payload)
    check("registry palimpsest has no child crash rows", payload.get("children") == [], payload.get("children"))
    check("registry palimpsest keeps father contract", bool(payload.get("father")), payload)


if __name__ == "__main__":
    test_compact_live_counts_data_model()
    test_status_counts_mode_for_suite_ui()
    test_registry_palimpsest_father_request()
    print(f"\n{PASS} passed, {FAIL} failed")
    raise SystemExit(1 if FAIL else 0)
