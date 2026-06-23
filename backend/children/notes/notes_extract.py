#!/usr/bin/env python3
"""Notes OCR — simple, local, pluggable.

Scan a folder of scanned/handwritten note images, extract text with a LOCAL
engine (no data leaves the machine), and emit a self-contained side-by-side
HTML preview so the extraction quality can be judged at a glance.

Engines (pluggable — same `extract_text` contract):
  - "vision"  : macOS on-device Apple Vision (default; private, free)
  - "dots_ocr": dots.ocr 1.7B VLM  (not installed yet — the tweet "clear winner")
  - "deepseek": DeepSeek-OCR       (the "AI one later", explicitly NOT OpenAI)

Usage:
  python notes_extract.py preview --folder "/Users/p/Downloads/saffron notes" --engine vision
  python notes_extract.py json    --folder "..." --engine vision
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import sys
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff", ".webp"}


def extract_text(image_path: Path, engine: str = "vision") -> dict:
    """Return {text, lines, avg_conf, engine} for one image."""
    if engine == "vision":
        from ocrmac import ocrmac
        res = ocrmac.OCR(str(image_path), recognition_level="accurate").recognize()
        text = "\n".join(t for t, _conf, _box in res)
        avg = (sum(c for _t, c, _b in res) / len(res)) if res else 0.0
        return {"text": text, "lines": len(res), "avg_conf": round(avg, 3), "engine": engine}
    if engine in {"dots_ocr", "deepseek"}:
        raise NotImplementedError(
            f"engine '{engine}' not installed yet. dots.ocr (rednote-hilab/dots.ocr) and "
            f"DeepSeek-OCR are VLMs that need torch+transformers+weights on Apple Silicon. "
            f"Wire them here behind the same contract once installed."
        )
    raise ValueError(f"unknown engine: {engine}")


def _thumb_data_uri(image_path: Path, max_px: int = 360) -> str:
    """Downscaled base64 JPEG so the HTML preview is self-contained."""
    from PIL import Image, ImageOps
    with Image.open(image_path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((max_px, max_px))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=70)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def scan_folder(folder: Path, engine: str) -> list[dict]:
    images = sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_EXTS)
    out = []
    for i, img in enumerate(images, 1):
        rec = {"name": img.name, "path": str(img), "size_kb": img.stat().st_size // 1024}
        try:
            rec.update(extract_text(img, engine))
        except Exception as exc:  # noqa: BLE001 — surface per-image failure, keep going
            rec.update({"text": "", "lines": 0, "avg_conf": 0.0, "engine": engine, "error": str(exc)})
        print(f"[{i}/{len(images)}] {img.name}: {rec.get('lines',0)} lines, conf {rec.get('avg_conf',0)}", file=sys.stderr)
        out.append(rec)
    return out


def _conf_color(conf: float) -> str:
    return "#22c55e" if conf >= 0.8 else "#eab308" if conf >= 0.6 else "#ef4444"


def write_preview_html(folder: Path, results: list[dict], engine: str, out_path: Path) -> None:
    from html import escape
    rows = []
    for r in results:
        conf = float(r.get("avg_conf") or 0)
        thumb = _thumb_data_uri(Path(r["path"])) if Path(r["path"]).exists() else ""
        text = escape(r.get("text") or r.get("error") or "(no text)")
        rows.append(f"""
        <div class="card">
          <img src="{thumb}" alt="{escape(r['name'])}">
          <div class="side">
            <div class="meta"><b>{escape(r['name'])}</b>
              <span class="badge" style="background:{_conf_color(conf)}22;color:{_conf_color(conf)};border-color:{_conf_color(conf)}66">
                {r.get('lines',0)} lines · conf {conf:.2f}</span>
              <span class="dim">{r.get('size_kb',0)} KB</span>
            </div>
            <pre>{text}</pre>
          </div>
        </div>""")
    done = sum(1 for r in results if r.get("text"))
    avg = (sum(float(r.get("avg_conf") or 0) for r in results) / len(results)) if results else 0
    html = f"""<!doctype html><meta charset="utf-8"><title>Notes OCR preview</title>
<style>
  :root{{color-scheme:dark}} body{{margin:0;background:#0b0f0d;color:#e5e7eb;
    font:14px/1.5 ui-sans-serif,system-ui,-apple-system,sans-serif;padding:22px}}
  h1{{margin:0 0 4px}} .sub{{color:#9aa4b2;margin-bottom:18px}}
  .card{{display:grid;grid-template-columns:360px 1fr;gap:16px;background:#121a14;
    border:1px solid #223;border-radius:10px;padding:14px;margin:0 0 14px;align-items:start}}
  .card img{{width:360px;border-radius:8px;border:1px solid #223}}
  .meta{{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:8px}}
  .badge{{font-size:11px;font-weight:700;padding:1px 8px;border-radius:999px;border:1px solid}}
  .dim{{color:#9aa4b2;font-size:12px}}
  pre{{white-space:pre-wrap;background:#0d130f;border:1px solid #223;border-radius:8px;
    padding:11px;margin:0;max-height:340px;overflow:auto;font:13px/1.45 ui-monospace,Menlo,monospace}}
  @media(max-width:760px){{.card{{grid-template-columns:1fr}}.card img{{width:100%}}}}
</style>
<h1>Notes OCR preview — engine: {escape(engine)}</h1>
<div class="sub">{escape(folder.name)} · {len(results)} images · {done} with text · avg confidence {avg:.2f}
 · local, on-device (nothing sent anywhere)</div>
{''.join(rows)}"""
    out_path.write_text(html, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["preview", "json"])
    ap.add_argument("--folder", required=True, type=Path)
    ap.add_argument("--engine", default="vision")
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parents[2] / "runtime" / "notes-ocr-preview.html")
    args = ap.parse_args()
    if not args.folder.exists():
        print(f"folder not found: {args.folder}", file=sys.stderr)
        return 2
    results = scan_folder(args.folder, args.engine)
    if args.mode == "json":
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        write_preview_html(args.folder, results, args.engine, args.out)
        print(str(args.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
