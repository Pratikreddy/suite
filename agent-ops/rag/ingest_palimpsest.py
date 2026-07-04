#!/usr/bin/env python3
"""Bulk-transfer Palimpsest father rows into sqlite-vec RAG collections.

This is a thin CLI over backend.api.read_api.rag_transfer_post so API, UI, and
scripted ingestion use the same father-row contract.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api import read_api as R  # noqa: E402


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ids(kind: str, limit: int, source_system: str = "") -> list[str]:
    where = ["status='active'"]
    values: list[str] = []
    if kind:
        where.append("kind = ?")
        values.append(kind)
    if source_system:
        where.append("source_system = ?")
        values.append(source_system)
    sql = (
        "SELECT palimpsest_id FROM palimpsest WHERE "
        + " AND ".join(where)
        + " ORDER BY COALESCE(captured_at, happened_at, updated_at, created_at) DESC"
    )
    if limit:
        sql += " LIMIT ?"
        values.append(str(limit))
    with R.db_connect() as conn:
        return [str(row["palimpsest_id"]) for row in conn.execute(sql, tuple(values)).fetchall()]


def main() -> int:
    parser = argparse.ArgumentParser(description="Transfer Palimpsest father rows to RAG sqlite-vec collections")
    parser.add_argument("--kind", default="tweet", help="father kind to ingest")
    parser.add_argument("--source-system", default="", help="optional source_system filter")
    parser.add_argument("--limit", type=int, default=0, help="0 means all matching rows")
    parser.add_argument("--batch-size", type=int, default=120)
    parser.add_argument("--media-limit", type=int, default=0, help="per-batch media image cap; 0 means text only")
    args = parser.parse_args()

    ids = _ids(args.kind, args.limit, args.source_system)
    print(json.dumps({"event": "start", "ts": _now(), "kind": args.kind, "source_system": args.source_system, "count": len(ids)}), flush=True)
    totals = {
        "requested": 0,
        "found": 0,
        "inserted_text": 0,
        "skipped_text": 0,
        "inserted_media": 0,
        "inserted_media_images": 0,
        "inserted_media_metadata": 0,
        "failed_media": 0,
    }
    for start in range(0, len(ids), max(1, args.batch_size)):
        batch = ids[start : start + max(1, args.batch_size)]
        code, payload = R.rag_transfer_post({"ids": batch, "media_limit": args.media_limit})
        event = {"event": "batch", "ts": _now(), "offset": start, "http_status": code, **payload}
        print(json.dumps(event, sort_keys=True), flush=True)
        if code >= 400:
            return 2
        totals["requested"] += int(payload.get("requested") or 0)
        totals["found"] += int(payload.get("found") or 0)
        totals["inserted_text"] += int(payload.get("inserted_text") or 0)
        totals["skipped_text"] += int(payload.get("skipped_text") or 0)
        totals["inserted_media"] += int(payload.get("inserted_media") or 0)
        totals["inserted_media_images"] += int(payload.get("inserted_media_images") or 0)
        totals["inserted_media_metadata"] += int(payload.get("inserted_media_metadata") or 0)
        totals["failed_media"] += len(payload.get("failed_media") or [])
    print(json.dumps({"event": "done", "ts": _now(), **totals}, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
