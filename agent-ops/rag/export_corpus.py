#!/usr/bin/env python3
"""Export the ENTIRE X corpus as one markdown file - every post, chronological,
with quote text, media refs, replies. One file any agent (or human) can read,
grep, or load whole into a context window.

  /Users/p/Desktop/suite/runtime/venv/bin/python export_corpus.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import build_documents  # noqa: E402

OUT = Path(__file__).resolve().parent / "x-corpus.md"


def main() -> int:
    documents = build_documents(max_replies=8, max_chars=4000)
    lines = [f"# X corpus - {len(documents)} posts, chronological", ""]
    for doc in documents:
        lines.append(f"## {doc['timestamp'] or '?'} | {doc['author']} | {doc['post_url']}")
        lines.append(doc["text"])
        if doc["video_urls"]:
            lines.append("VIDEO FILES: " + " ".join(doc["video_urls"]))
        lines.append("")
    OUT.write_text("\n".join(lines), encoding="utf-8")
    size_mb = OUT.stat().st_size / 1e6
    print(f"[export] {len(documents)} posts -> {OUT} ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
