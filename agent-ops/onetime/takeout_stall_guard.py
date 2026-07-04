#!/usr/bin/env python3
"""Watch a Takeout download monitor TSV and alert when growth stalls.

This does not control Chrome and does not modify download files. It is a
separate guard around `takeout_download_monitor.py`: if the observed byte count
does not increase for N seconds, write a status file and optionally post a macOS
notification so the browser download can be resumed before hours are lost.
"""

from __future__ import annotations

import argparse
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_last_row(log_path: Path) -> tuple[str, int, float, str] | None:
    if not log_path.exists():
        return None
    lines = [line for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    if not lines:
        return None
    fields = lines[-1].split("\t")
    if len(fields) < 15:
        return None
    updated_at = fields[0]
    total_bytes = int(float(fields[4] or 0))
    instant_speed_mb = float(fields[7] or 0)
    largest_file = fields[13] if len(fields) > 13 else ""
    return updated_at, total_bytes, instant_speed_mb, largest_file


def notify(title: str, message: str) -> None:
    script = f'display notification {message!r} with title {title!r}'
    subprocess.run(["osascript", "-e", script], check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", required=True, type=Path)
    parser.add_argument("--status", required=True, type=Path)
    parser.add_argument("--stall-seconds", type=int, default=300)
    parser.add_argument("--interval", type=int, default=30)
    parser.add_argument("--notify", action="store_true")
    parser.add_argument("--notify-every", type=int, default=900)
    args = parser.parse_args()

    last_bytes: int | None = None
    last_growth = time.time()
    last_alert = 0.0

    while True:
        row = parse_last_row(args.log)
        now = time.time()
        if row is None:
            state = "waiting_for_monitor"
            detail = "monitor log has no parseable rows yet"
        else:
            updated_at, total_bytes, instant_speed_mb, largest_file = row
            if last_bytes is None or total_bytes > last_bytes:
                last_growth = now
                last_bytes = total_bytes
            stalled_for = int(now - last_growth)
            if stalled_for >= args.stall_seconds:
                state = "stalled"
                detail = (
                    f"no byte growth for {stalled_for}s; latest={total_bytes} bytes; "
                    f"instant={instant_speed_mb:.3f} MB/s; file={largest_file}"
                )
                if args.notify and now - last_alert >= args.notify_every:
                    notify("Takeout download stalled", detail[:180])
                    last_alert = now
            else:
                state = "active"
                detail = (
                    f"latest={total_bytes} bytes; instant={instant_speed_mb:.3f} MB/s; "
                    f"last_growth={stalled_for}s ago; monitor_updated={updated_at}"
                )
        args.status.parent.mkdir(parents=True, exist_ok=True)
        args.status.write_text(f"updated_at: {utc_now()}\nstate: {state}\n{detail}\n", encoding="utf-8")
        time.sleep(max(5, args.interval))


if __name__ == "__main__":
    raise SystemExit(main())
