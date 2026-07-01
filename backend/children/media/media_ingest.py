#!/usr/bin/env python3
"""Media ingest — compress one image into a single media store + append a source index.

The palimpsest spine is materialization-only (gate). This tool only writes a SOURCE:
it compresses the image into data/children/media/runtime/ and appends an entry to
data/children/media/runtime/media-index.jsonl. The read API materializes that index into the
palimpsest spine and the `media` satellite. Distinct from meetings — media is the
general compressed-image store (screenshots, photos, etc.).

Usage:
  python media_ingest.py --path "/Users/p/Desktop/Screenshot ....png"
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MEDIA_ROOT = ROOT / "data" / "children" / "media" / "runtime"
MEDIA_INDEX = MEDIA_ROOT / "media-index.jsonl"


def ingest(
    path: Path,
    media_root: Path,
    *,
    description: str = "",
    tags: list[str] | None = None,
    row_type: str = "media",
    source_lane_id: str = "media_library",
    source_provider: str = "media_ingest",
) -> dict:
    from PIL import Image, ImageOps
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    media_root.mkdir(parents=True, exist_ok=True)
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        width, height = im.size
        stored = media_root / f"{sha[:16]}.webp"
        # WebP q80 method6 = strong compression that stays crisp on screenshot text
        im.convert("RGB").save(stored, format="WEBP", quality=80, method=6)
    original_size = len(raw)
    stored_size = stored.stat().st_size
    entry = {
        "id": sha[:16],
        "title": path.name,
        "original_path": str(path),
        "stored_path": str(stored),
        "media_type": "image",
        "mime_type": "image/webp",
        "image_sha256": sha,
        "image_width": int(width),
        "image_height": int(height),
        "original_size_bytes": int(original_size),
        "stored_size_bytes": int(stored_size),
        "compressed": 1,
        "row_type": row_type,
        "source_lane_id": source_lane_id,
        "source_provider": source_provider,
        "happened_at": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(),
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }
    if description:
        entry["description"] = description
    if tags:
        entry["tags"] = tags
    indexed = set()
    if MEDIA_INDEX.exists():
        for line in MEDIA_INDEX.read_text(encoding="utf-8").splitlines():
            try:
                indexed.add(json.loads(line)["id"])
            except Exception:
                pass
    if entry["id"] not in indexed:
        with MEDIA_INDEX.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        entry["new"] = True
    else:
        entry["new"] = False
    return entry


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", required=True, type=Path)
    ap.add_argument("--media-root", type=Path, default=MEDIA_ROOT)
    ap.add_argument("--description", default="")
    ap.add_argument("--tag", action="append", default=[])
    ap.add_argument("--row-type", default="media")
    ap.add_argument("--source-lane-id", default="media_library")
    ap.add_argument("--source-provider", default="media_ingest")
    args = ap.parse_args()
    if not args.path.exists():
        print(json.dumps({"error": "path not found", "path": str(args.path)}))
        return 2
    entry = ingest(
        args.path,
        args.media_root,
        description=args.description,
        tags=args.tag,
        row_type=args.row_type,
        source_lane_id=args.source_lane_id,
        source_provider=args.source_provider,
    )
    o, s = entry["original_size_bytes"], entry["stored_size_bytes"]
    entry["saved_pct"] = round(100 * (o - s) / o, 1) if o else 0.0
    print(json.dumps(entry, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
