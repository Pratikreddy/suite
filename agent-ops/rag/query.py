#!/usr/bin/env python3
"""Vector recall over the X corpus through sqlite-vec.

  /Users/p/Desktop/suite/runtime/venv/bin/python query.py "lightweight rag milvus"
  ... --inject   -> prints a prompt-ready context block
  ... --k 12     -> top-k results
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import TEXT_DIM, embed_texts, openai_key  # noqa: E402
from store import Collection  # noqa: E402

def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("query")
    parser.add_argument("--k", type=int, default=8)
    parser.add_argument("--inject", action="store_true", help="prompt-ready context block")
    args = parser.parse_args()

    collection = Collection("x_text", TEXT_DIM)
    if not collection.count():
        sys.exit("x_text collection is empty - run ingest_text.py first")
    vector = embed_texts([args.query], openai_key())[0]
    hits = collection.search(vector, top_k=args.k)

    if args.inject:
        print("<x_corpus_context>")
        for hit in hits:
            print(f"--- {hit['post_url']} ({hit['author']}, {hit['timestamp']}, score={hit['score']:.3f})")
            print(hit["text"])
            if hit.get("video_urls"):
                print("VIDEOS: " + " ".join(hit["video_urls"]))
            print()
        print("</x_corpus_context>")
    else:
        for hit in hits:
            first_line = next((l for l in hit["text"].splitlines()[4:] if l.strip()), "")
            print(f"{hit['score']:.3f}  {hit['post_url']}  backend={hit.get('backend')} vector={hit.get('vector_backend')}")
            print(f"       {hit['author']} | {hit['timestamp']} | replies={hit['reply_count']} "
                  f"imgs={len(hit.get('image_urls') or [])} vids={len(hit.get('video_urls') or [])}")
            print(f"       {first_line[:140]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
