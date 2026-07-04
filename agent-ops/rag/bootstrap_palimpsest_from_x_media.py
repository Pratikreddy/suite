#!/usr/bin/env python3
"""Bootstrap father `palimpsest_media` from existing `x_media` vectors."""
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
X_MEDIA_DIR = ROOT / "data" / "children" / "x" / "runtime" / "media"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(RAG_ROOT) not in sys.path:
    sys.path.insert(0, str(RAG_ROOT))

from backend.api import read_api as R  # noqa: E402
from common import EMBED_MODEL, MEDIA_DIM  # noqa: E402
from store import Collection  # noqa: E402


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_x_media() -> list[tuple[list[float], dict[str, Any]]]:
    root = RAG_ROOT / "collections" / "x_media"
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
        raise RuntimeError(f"x_media vector/meta mismatch: {len(vectors)} vectors vs {len(metas)} metadata rows")
    return [(vector.tolist(), meta) for vector, meta in zip(vectors, metas, strict=True)]


def _father_rows(status_ids: list[str]) -> dict[str, dict[str, Any]]:
    if not status_ids:
        return {}
    placeholders = ",".join("?" for _ in status_ids)
    sql = (
        "SELECT palimpsest_id, kind, title, summary, status, source_system, source_record_id, source_path, "
        "happened_at, captured_at, privacy_level, body_preview, body_text, search_text, full_text, thread_text, "
        "metadata_json, annotation_json, word_count FROM palimpsest "
        f"WHERE status='active' AND kind='tweet' AND source_record_id IN ({placeholders})"
    )
    with R.db_connect() as conn:
        return {str(row["source_record_id"]): dict(row) for row in conn.execute(sql, tuple(status_ids)).fetchall()}


def main() -> int:
    parser = argparse.ArgumentParser(description="Bootstrap palimpsest_media from existing x_media vectors")
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    pairs = _load_x_media()
    if args.limit:
        pairs = pairs[: args.limit]
    status_ids = list(dict.fromkeys(str(meta.get("doc_id") or "") for _, meta in pairs if meta.get("doc_id")))
    father_by_status = _father_rows(status_ids)
    collection = Collection("palimpsest_media", MEDIA_DIM)
    existing = collection.existing_keys()
    seen_doc_ids = set(existing)
    vectors: list[list[float]] = []
    docs: list[dict[str, Any]] = []
    for vector, meta in pairs:
        status_id = str(meta.get("doc_id") or "")
        row = father_by_status.get(status_id)
        if not row:
            continue
        father_doc = R._rag_doc_for_palimpsest_row(row)  # type: ignore[attr-defined]
        file_name = str(meta.get("file") or "")
        doc_id = f"{father_doc.get('palimpsest_id')}:media:bootstrap:{file_name}"
        if not file_name or doc_id in seen_doc_ids:
            continue
        seen_doc_ids.add(doc_id)
        path = X_MEDIA_DIR / file_name
        text = "\n".join(
            part
            for part in (
                f"Palimpsest ID: {father_doc.get('palimpsest_id')}",
                f"Title: {father_doc.get('title')}",
                f"Summary: {father_doc.get('summary')}",
                f"Source: {father_doc.get('source_system')} {father_doc.get('source_record_id')}",
                f"Media file: {file_name}",
                f"Path: {path}",
                f"Post URL: {meta.get('post_url') or father_doc.get('source_url') or ''}",
            )
            if part
        )
        docs.append(
            {
                "doc_id": doc_id,
                "palimpsest_id": str(father_doc.get("palimpsest_id") or ""),
                "kind": str(father_doc.get("kind") or ""),
                "title": str(father_doc.get("title") or ""),
                "summary": str(father_doc.get("summary") or ""),
                "timestamp": str(father_doc.get("timestamp") or ""),
                "source_system": str(father_doc.get("source_system") or ""),
                "source_record_id": str(father_doc.get("source_record_id") or ""),
                "source_url": str(meta.get("post_url") or father_doc.get("source_url") or ""),
                "file": file_name,
                "path": str(path),
                "bytes": int(meta.get("bytes") or 0),
                "media_kind": str(meta.get("kind") or "image"),
                "embedding_type": "image",
                "text": text,
                "embedding_model": EMBED_MODEL,
                "embedding_bootstrap_source": "x_media",
                "embedding_bootstrap_reason": "fresh Gemini embedding calls were rate-limited",
                "embedding_bootstrap_at": _now(),
            }
        )
        vectors.append(vector)
    summary = {
        "event": "bootstrap_palimpsest_from_x_media",
        "ts": _now(),
        "input_vectors": len(pairs),
        "matched_father_rows": len(father_by_status),
        "existing_father_media_vectors": len(existing),
        "to_insert": len(docs),
        "collection": "palimpsest_media",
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
