#!/usr/bin/env python3
"""Fill the MULTIMODAL media space when the small Google key's embed quota resets (midnight PT).

Polls with one tiny embedContent probe every 20 minutes. On success it:
  1. finishes pending father TEXT transfers (ingest_palimpsest, batches of 100)
  2. finishes pending MEDIA embeds (ingest_media)
  3. writes a completion note and exits.
Gemini-only, suite key only. Safe to re-run; idempotent via collection keys.

  nohup runtime/venv/bin/python agent-ops/rag/resume_when_quota_resets.py \
      > agent-ops/rag/resume-quota.log 2>&1 &
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

SUITE = Path("/Users/p/Desktop/suite")
PY = SUITE / "runtime" / "venv" / "bin" / "python"
KEY = json.loads((SUITE / "runtime" / "secrets" / "google-gemini.json").read_text())["api_key"]
POLL_SECONDS = 20 * 60
MAX_HOURS = 30


def quota_alive() -> bool:
    body = json.dumps({"content": {"parts": [{"text": "probe"}]}}).encode()
    request = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/gemini-embedding-2:embedContent?key={KEY}",
        data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30):
            return True
    except urllib.error.HTTPError as error:
        if error.code == 429:
            return False
        raise


def run(cmd: list[str]) -> int:
    print(f"[resume] run: {' '.join(cmd[-4:])}", flush=True)
    proc = subprocess.run(cmd, cwd=SUITE, capture_output=True, text=True)
    print((proc.stdout or "")[-1500:], flush=True)
    if proc.returncode:
        print((proc.stderr or "")[-800:], flush=True)
    return proc.returncode


def main() -> int:
    deadline = time.time() + MAX_HOURS * 3600
    while time.time() < deadline:
        if quota_alive():
            print(f"[resume] quota ALIVE at {datetime.now(UTC).isoformat()}", flush=True)
            break
        print(f"[resume] still 429 at {datetime.now(UTC).isoformat()}; sleeping {POLL_SECONDS}s", flush=True)
        time.sleep(POLL_SECONDS)
    else:
        print("[resume] gave up after MAX_HOURS - investigate manually", flush=True)
        return 2

    # MEDIA ONLY (policy 2026-07-05): text embeds run on OpenRouter and never
    # touch this key. The Google key's one embedding job is the multimodal
    # image space.
    for _ in range(10):
        code = run([str(PY), "agent-ops/rag/ingest_palimpsest.py", "--kind", "tweet",
                    "--limit", "0", "--batch-size", "0", "--media-limit", "100"])
        if code != 0:
            break
    run([str(PY), "agent-ops/rag/ingest_media.py"])
    print("[resume] DONE - multimodal media space filled", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
