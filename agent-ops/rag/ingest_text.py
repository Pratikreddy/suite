#!/usr/bin/env python3
"""Embed every X post (post + quote + alts + top replies) into the x_text collection.

Idempotent: skips doc_ids already in the collection. Run with the suite venv:
  /Users/p/Desktop/suite/runtime/venv/bin/python ingest_text.py [--limit N]
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import TEXT_DIM, build_documents, embed_texts, openai_key  # noqa: E402
from store import Collection  # noqa: E402

BATCH = 96


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    key = openai_key()
    collection = Collection("x_text", TEXT_DIM)
    have = collection.existing_keys()
    documents = [d for d in build_documents() if d["doc_id"] not in have]
    if args.limit:
        documents = documents[: args.limit]
    print(f"[ingest] existing={len(have)} new={len(documents)}", flush=True)

    total_new = 0
    for start in range(0, len(documents), BATCH):
        chunk = documents[start : start + BATCH]
        vectors = embed_texts([d["text"] for d in chunk], key)
        collection.insert(vectors, chunk)
        total_new += len(chunk)
        print(f"[ingest] embedded {total_new}/{len(documents)}", flush=True)
        time.sleep(0.3)
    print(f"[ingest] done. collection x_text count={collection.count()}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
