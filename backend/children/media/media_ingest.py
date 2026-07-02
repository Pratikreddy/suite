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
import mimetypes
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
    quality: int = 92,
    lossless: bool = False,
) -> dict:
    from PIL import Image, ImageOps
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    media_root.mkdir(parents=True, exist_ok=True)
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im)
        width, height = im.size
        stored = media_root / f"{sha[:16]}.webp"
        # Proof screenshots default to light compression. Use lossless for QA
        # evidence where text and pixel fidelity matter more than maximum shrink.
        out = im.convert("RGBA" if "A" in im.getbands() else "RGB")
        save_kwargs = {"format": "WEBP", "method": 6}
        if lossless:
            save_kwargs.update({"lossless": True, "quality": 100})
        else:
            save_kwargs.update({"quality": max(1, min(100, int(quality)))})
        out.save(stored, **save_kwargs)
    original_size = len(raw)
    stored_size = stored.stat().st_size
    mime_type = "image/webp"
    compressed = 1
    compression_mode = "lossless_webp" if lossless else "webp"
    compression_quality = 100 if lossless else max(1, min(100, int(quality)))
    if lossless and stored_size > original_size:
        fallback_suffix = path.suffix.lower() or ".img"
        fallback = media_root / f"{sha[:16]}{fallback_suffix}"
        fallback.write_bytes(raw)
        try:
            stored.unlink()
        except FileNotFoundError:
            pass
        stored = fallback
        stored_size = stored.stat().st_size
        mime_type = mimetypes.guess_type(fallback.name)[0] or "application/octet-stream"
        compressed = 0
        compression_mode = "original_lossless"
    entry = {
        "id": sha[:16],
        "title": path.name,
        "original_path": str(path),
        "stored_path": str(stored),
        "media_type": "image",
        "mime_type": mime_type,
        "image_sha256": sha,
        "image_width": int(width),
        "image_height": int(height),
        "original_size_bytes": int(original_size),
        "stored_size_bytes": int(stored_size),
        "compressed": compressed,
        "row_type": row_type,
        "source_lane_id": source_lane_id,
        "source_provider": source_provider,
        "happened_at": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(),
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "compression_mode": compression_mode,
        "compression_quality": compression_quality,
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
    ap.add_argument("--quality", type=int, default=92)
    ap.add_argument("--lossless", action="store_true")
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
        quality=args.quality,
        lossless=args.lossless,
    )
    o, s = entry["original_size_bytes"], entry["stored_size_bytes"]
    entry["saved_pct"] = round(100 * (o - s) / o, 1) if o else 0.0
    print(json.dumps(entry, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
