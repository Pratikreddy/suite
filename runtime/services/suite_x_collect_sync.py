#!/usr/bin/env python3
"""Run the X collector and immediately materialize its rows into Suite."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
SERVICES = ROOT / "runtime" / "services"
if str(SERVICES) not in sys.path:
    sys.path.insert(0, str(SERVICES))

import suite_data_sync
import suite_read_api as R


def _json_or_tail(text: str) -> dict[str, Any]:
    try:
        payload = json.loads(text or "{}")
    except json.JSONDecodeError:
        return {"stdout_tail": (text or "")[-2000:]}
    return payload if isinstance(payload, dict) else {"payload": payload}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-posts", type=int, default=100)
    args = parser.parse_args(argv)

    env = os.environ.copy()
    env.update(R._twit_env())
    cmd = [str(R.TWIT_PYTHON), "-m", "twit", "collect", "fresh", "--max-posts", str(args.max_posts)]
    proc = subprocess.run(cmd, cwd=str(R.TWIT_ROOT), env=env, capture_output=True, text=True)
    collect = _json_or_tail(proc.stdout)
    result: dict[str, Any] = {
        "status": "collect_failed" if proc.returncode else "ok",
        "collect_returncode": proc.returncode,
        "collect_command": cmd,
        "collect": collect,
        "stderr_tail": (proc.stderr or "")[-2000:],
    }
    if proc.returncode == 0:
        result["sync"] = suite_data_sync.sync_table("x", dry_run=False)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if proc.returncode == 0 and result.get("sync", {}).get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
