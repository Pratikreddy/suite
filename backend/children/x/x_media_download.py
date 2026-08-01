#!/usr/bin/env python3
"""Download X media under the main+quote+self-thread retention policy.

Default policy:
- main post media is kept;
- quoted-post media attached to that main post is kept;
- same-author thread/reply continuation media is kept;
- other-author reply media is not downloaded by default.

Files land in data/children/x/runtime/media using canonical names:
  <status_id>.video<n>.mp4
  <status_id>.image<n>.<ext>
  <status_id>.qvideo<n>.mp4
  <status_id>.qimage<n>.<ext>
  thread_<parent_status_id>_<comment_status_id>.video<n>.mp4
  thread_<parent_status_id>_<comment_status_id>.image<n>.<ext>
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.children.x.media_policy import run_download  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="max missing media files this run (0 = all)")
    parser.add_argument("--max-gb", type=float, default=12.0, help="stop after this many GB downloaded")
    parser.add_argument("--status-ids", default="", help="comma-separated parent/main status ids to download")
    parser.add_argument("--videos-only", action="store_true")
    args = parser.parse_args()
    status_ids = [status.strip() for status in args.status_ids.split(",") if status.strip()]
    run_download(limit=args.limit, max_gb=args.max_gb, status_ids=status_ids, videos_only=bool(args.videos_only))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
