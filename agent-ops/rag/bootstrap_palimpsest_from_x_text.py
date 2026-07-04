#!/usr/bin/env python3
"""Bootstrap father `palimpsest_text` from existing `x_text` vectors.

Use this only when fresh embedding calls are rate-limited. It maps X status IDs
from the existing tweet collection to Palimpsest father rows by
palimpsest.source_record_id, then writes those vectors into the real sqlite-vec
father collection with explicit provenance metadata.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
RAG_ROOT = ROOT / "agent-ops" / "rag"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(RAG_ROOT) not in sys.path:
    sys.path.insert(0, str(RAG_ROOT))

from backend.api import read_api as R  # noqa: E402
from common import EMBED_MODEL, TEXT_DIM  # noqa: E402
from store import Collection  # noqa: E402


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_x_text() -> list[tuple[list[float], dict[str, Any]]]:
    root = RAG_ROOT / "collections" / "x_text"
    vectors = np.load(root / "vectors.npy")
    metas: list[dict[str, Any]] = []
    with (root / "meta.jsonl").open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if not line.strip():
                continue
            payload = json.loads(line)
            if isinstance(payload, dict):
                metas.append(payload)
    if len(vectors) != len(metas):
        raise RuntimeError(f"x_text vector/meta mismatch: {len(vectors)} vectors vs {len(metas)} metadata rows")
    return [(vector.tolist(), meta) for vector, meta in zip(vectors, metas, strict=True)]


def _father_rows(status_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not status_ids:
        return {}
    rows: dict[str, dict[str, Any]] = {}
    chunk_size = 300
    with R.db_connect() as conn:
        for start in range(0, len(status_ids), chunk_size):
            chunk = status_ids[start : start + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            sql = (
                "SELECT palimpsest_id, kind, title, summary, status, source_system, source_record_id, source_path, "
                "happened_at, captured_at, privacy_level, body_preview, body_text, search_text, full_text, thread_text, "
                "metadata_json, annotation_json, word_count FROM palimpsest "
                f"WHERE status='active' AND kind='tweet' AND source_record_id IN ({placeholders})"
            )
            for row in conn.execute(sql, tuple(chunk)).fetchall():
                item = dict(row)
                rows[str(item.get("source_record_id") or "")] = item
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap palimpsest_text from existing x_text vectors")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    pairs = _load_x_text()
    if args.limit:
        pairs = pairs[: args.limit]
    status_ids = [str(meta.get("doc_id") or "") for _, meta in pairs if meta.get("doc_id")]
    father_by_status = _father_rows(status_ids)
    collection = Collection("palimpsest_text", TEXT_DIM)
    existing = collection.existing_keys()
    seen_doc_ids = set(existing)
    vectors: list[list[float]] = []
    docs: list[dict[str, Any]] = []
    for vector, meta in pairs:
        status_id = str(meta.get("doc_id") or "")
        row = father_by_status.get(status_id)
        if not row:
            continue
        doc = R._rag_doc_for_palimpsest_row(row)  # type: ignore[attr-defined]
        if not doc.get("doc_id") or doc["doc_id"] in seen_doc_ids:
            continue
        seen_doc_ids.add(doc["doc_id"])
        doc.update(
            {
                "embedding_model": EMBED_MODEL,
                "embedding_bootstrap_source": "x_text",
                "embedding_bootstrap_source_doc_id": status_id,
                "embedding_bootstrap_reason": "fresh Gemini embedding calls were rate-limited",
                "embedding_bootstrap_at": _now(),
                "source_post_url": meta.get("post_url") or "",
            }
        )
        vectors.append(vector)
        docs.append(doc)
    summary = {
        "event": "bootstrap_palimpsest_from_x_text",
        "ts": _now(),
        "input_vectors": len(pairs),
        "matched_father_rows": len(father_by_status),
        "existing_father_vectors": len(existing),
        "to_insert": len(docs),
        "collection": "palimpsest_text",
        "backend": "sqlite-vec",
        "model_provenance": EMBED_MODEL,
        "external_calls_made": False,
        "dry_run": args.dry_run,
    }
    print(json.dumps(summary, sort_keys=True), flush=True)
    if docs and not args.dry_run:
        collection.insert(vectors, docs)
        print(json.dumps({"event": "inserted", "ts": _now(), "inserted": len(docs), "collection_count": collection.count()}, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
