#!/usr/bin/env python3
"""x_media collection: embed downloaded X images with gemini-embedding-2.

Same 3072-dim space as x_text (multimodal model), so hybrid recall can merge
by score directly. One row per image file on disk
(data/children/x/runtime/media/<status>.imageN/.qimageN.<ext>); metadata joins
back to the post via doc_id=status. Idempotent by file name.

  /Users/p/Desktop/suite/runtime/venv/bin/python ingest_media.py [--limit N]

v1 scope: post + quoted images. Video poster frames and per-image annotation
text can be appended later as extra rows in the same collection.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import MEDIA_DIM, embed_image, gemini_key  # noqa: E402
from store import Collection  # noqa: E402

MEDIA_DIR = Path("/Users/p/Desktop/suite/data/children/x/runtime/media")
MIME = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp", "gif": "image/gif"}
MAX_BYTES = 15 * 1024 * 1024  # inline_data request cap safety


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--sleep", type=float, default=0.7, help="pause between calls (free-tier RPM safety)")
    args = parser.parse_args()

    key = gemini_key()
    collection = Collection("x_media", MEDIA_DIM)
    have = collection.existing_keys("file")
    files = sorted(
        p for p in MEDIA_DIR.iterdir()
        if p.suffix.lstrip(".").lower() in MIME
        and (".image" in p.name or ".qimage" in p.name)
        and p.name not in have
    )
    if args.limit:
        files = files[: args.limit]
    print(f"[media-embed] existing={len(have)} new={len(files)}", flush=True)

    done = failed = 0
    batch_vectors: list[list[float]] = []
    batch_meta: list[dict] = []
    for path in files:
        data = path.read_bytes()
        if len(data) > MAX_BYTES:
            print(f"[media-embed] skip oversized {path.name} ({len(data)/1e6:.1f}MB)", flush=True)
            continue
        status = path.name.split(".", 1)[0]
        try:
            vector = embed_image(data, MIME[path.suffix.lstrip(".").lower()], key)
        except Exception as error:  # noqa: BLE001 - keep going, report at end
            failed += 1
            print(f"[media-embed] FAIL {path.name}: {str(error)[:140]}", flush=True)
            if failed >= 10 and done == 0:
                print("[media-embed] ABORT: first 10 all failed - config problem, not data", flush=True)
                return 2
            continue
        batch_vectors.append(vector)
        batch_meta.append({
            "file": path.name,
            "doc_id": status,
            "kind": "qimage" if ".qimage" in path.name else "image",
            "post_url": f"https://x.com/i/status/{status}",
            "bytes": len(data),
        })
        done += 1
        if len(batch_vectors) >= 25:
            collection.insert(batch_vectors, batch_meta)
            batch_vectors, batch_meta = [], []
            print(f"[media-embed] {done}/{len(files)} embedded", flush=True)
        time.sleep(args.sleep)
    if batch_vectors:
        collection.insert(batch_vectors, batch_meta)
    print(f"[media-embed] done={done} failed={failed} collection_count={collection.count()}", flush=True)
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
