#!/usr/bin/env python3
"""Media ingest — compress one image into a single media store + append a source index.

The palimpsest spine is materialization-only (gate). This tool only writes a SOURCE:
it compresses the image into data/children/media/runtime/ and appends an entry to
data/children/media/runtime/media-index.jsonl. The read API materializes that index into the
palimpsest spine and the `media` satellite. Distinct from meetings — media is the
general compressed-image store (screenshots, photos, etc.).

Usage:
  python media_ingest.py --path "data/children/media/inbox/Screenshot ....png"
"""
from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.path_policy import MEDIA_INBOX

MEDIA_ROOT = ROOT / "data" / "children" / "media" / "runtime"
MEDIA_INDEX = MEDIA_ROOT / "media-index.jsonl"
MAC_SCREENSHOT_RE = re.compile(
    r"^(?:Screenshot|Screen Shot)\s+\d{4}-\d{2}-\d{2}\s+at\s+"
    r"\d{1,2}\.\d{2}\.\d{2}(?:\s?(?:AM|PM))?(?:\s*\(\d+\))?\.(?:png|jpg|jpeg|webp)$",
    re.IGNORECASE,
)
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".heic", ".tif", ".tiff"}


def archive_original(path: Path, media_root: Path, media_id: str) -> str:
    archive_root = media_root / "originals" / "screenshots"
    archive_root.mkdir(parents=True, exist_ok=True)
    suffix = path.suffix.lower() or ".img"
    target = archive_root / f"{media_id}{suffix}"
    if path.resolve() == target.resolve():
        return str(target)
    if target.exists():
        target = archive_root / f"{media_id}-{int(datetime.now(timezone.utc).timestamp())}{suffix}"
    shutil.move(str(path), str(target))
    return str(target)


def ingest(
    path: Path,
    media_root: Path,
    *,
    description: str = "",
    tags: list[str] | None = None,
    row_type: str = "desktop_screenshot",
    source_lane_id: str = "screenshots",
    source_provider: str = "media_ingest",
    quality: int = 92,
    lossless: bool = False,
    clear_source: bool = False,
) -> dict:
    from PIL import Image, ImageOps
    raw = path.read_bytes()
    source_mtime = path.stat().st_mtime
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
    archived_original_path = ""
    if clear_source:
        archived_original_path = archive_original(path, media_root, sha[:16])
    entry = {
        "id": sha[:16],
        "title": path.name,
        "original_path": str(path),
        "archived_original_path": archived_original_path,
        "source_cleared": bool(archived_original_path),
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
        "happened_at": datetime.fromtimestamp(source_mtime, tz=timezone.utc).isoformat(),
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


def indexed_ids(index_path: Path = MEDIA_INDEX) -> set[str]:
    indexed: set[str] = set()
    if not index_path.exists():
        return indexed
    for line in index_path.read_text(encoding="utf-8").splitlines():
        try:
            item = json.loads(line)
        except Exception:
            continue
        media_id = str(item.get("id") or "").strip()
        if media_id:
            indexed.add(media_id)
    return indexed


def looks_like_mac_screenshot(path: Path) -> bool:
    if path.suffix.lower() not in IMAGE_SUFFIXES:
        return False
    return bool(MAC_SCREENSHOT_RE.match(path.name))


def iter_screenshot_paths(roots: list[Path], *, recursive: bool = False) -> list[Path]:
    seen: set[Path] = set()
    paths: list[Path] = []
    for root in roots:
        root = root.expanduser()
        if root.is_file():
            candidates = [root]
        elif root.is_dir():
            iterator = root.rglob("*") if recursive else root.iterdir()
            candidates = [item for item in iterator if item.is_file()]
        else:
            continue
        for candidate in candidates:
            try:
                resolved = candidate.resolve()
            except OSError:
                resolved = candidate
            if resolved in seen or not looks_like_mac_screenshot(candidate):
                continue
            seen.add(resolved)
            paths.append(candidate)
    return sorted(paths, key=lambda item: (item.stat().st_mtime if item.exists() else 0, str(item)))


def ingest_screenshots(
    roots: list[Path],
    media_root: Path,
    *,
    recursive: bool = False,
    quality: int = 100,
    lossless: bool = True,
    clear_source: bool = False,
) -> dict:
    paths = iter_screenshot_paths(roots, recursive=recursive)
    existing_ids = indexed_ids()
    results = []
    new_count = 0
    existing_count = 0
    failed = []
    for path in paths:
        try:
            raw = path.read_bytes()
            media_id = hashlib.sha256(raw).hexdigest()[:16]
            if media_id in existing_ids:
                cleared_path = ""
                if clear_source and path.exists():
                    cleared_path = archive_original(path, media_root, media_id)
                existing_count += 1
                results.append({
                    "path": str(path),
                    "id": media_id,
                    "new": False,
                    "skipped": "already_indexed",
                    "source_cleared": bool(cleared_path),
                    "archived_original_path": cleared_path,
                })
                continue
            entry = ingest(
                path,
                media_root,
                tags=["screenshot", "macos"],
                row_type="desktop_screenshot",
                source_lane_id="screenshots",
                source_provider="macos_screenshot_batch",
                quality=quality,
                lossless=lossless,
                clear_source=clear_source,
            )
            existing_ids.add(str(entry.get("id") or media_id))
            new_count += 1 if entry.get("new") else 0
            existing_count += 0 if entry.get("new") else 1
            results.append(entry)
        except Exception as exc:
            failed.append({"path": str(path), "error": str(exc)})
    return {
        "status": "ok" if not failed else ("partial" if new_count or existing_count else "failed"),
        "mode": "macos_screenshot_batch",
        "source_lane_id": "screenshots",
        "row_type": "desktop_screenshot",
        "roots": [str(root.expanduser()) for root in roots],
        "recursive": recursive,
        "lossless": lossless,
        "quality": 100 if lossless else quality,
        "clear_source": clear_source,
        "found": len(paths),
        "new": new_count,
        "existing": existing_count,
        "failed": len(failed),
        "failures": failed[:20],
        "results": results[:200],
        "media_index": str(MEDIA_INDEX),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", type=Path)
    ap.add_argument("--batch-screenshots", action="store_true")
    ap.add_argument("--root", action="append", type=Path, default=[])
    ap.add_argument("--recursive", action="store_true")
    ap.add_argument("--media-root", type=Path, default=MEDIA_ROOT)
    ap.add_argument("--description", default="")
    ap.add_argument("--tag", action="append", default=[])
    ap.add_argument("--row-type", default="desktop_screenshot")
    ap.add_argument("--source-lane-id", default="screenshots")
    ap.add_argument("--source-provider", default="media_ingest")
    ap.add_argument("--quality", type=int, default=92)
    ap.add_argument("--lossless", action="store_true")
    ap.add_argument("--clear-source", action="store_true")
    args = ap.parse_args()
    if args.batch_screenshots:
        roots = args.root or [MEDIA_INBOX]
        result = ingest_screenshots(
            roots,
            args.media_root,
            recursive=args.recursive,
            quality=args.quality,
            lossless=True if not args.lossless else args.lossless,
            clear_source=args.clear_source,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["status"] in {"ok", "partial"} else 1
    if not args.path:
        print(json.dumps({"error": "path is required unless --batch-screenshots is used"}))
        return 2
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
        clear_source=args.clear_source,
    )
    o, s = entry["original_size_bytes"], entry["stored_size_bytes"]
    entry["saved_pct"] = round(100 * (o - s) / o, 1) if o else 0.0
    print(json.dumps(entry, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
