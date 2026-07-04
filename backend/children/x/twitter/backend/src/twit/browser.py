from __future__ import annotations

import os
import signal
import subprocess
import time
from pathlib import Path
from urllib.parse import urlparse

from .config import TwitConfig
from .scraper import cdp_reachable


def open_browser(config: TwitConfig, dry_run: bool = False, headless: bool = False) -> dict[str, object]:
    command = [
        str(config.chrome_path),
        "--remote-debugging-port=9222",
        f"--user-data-dir={config.chrome_profile}",
    ]
    if headless:
        # Same saved profile (login cookies included) but zero visible window.
        # headless=new is real Chrome rendering, not the legacy stripped mode.
        command += [
            "--headless=new",
            "--window-size=1440,2600",
            "--no-first-run",
            "--hide-crash-restore-bubble",
            "--disable-session-crashed-bubble",
        ]
    command.append(config.profile_url)
    pid_path = config.logs_dir / "chrome-cdp.pid"
    log_path = config.logs_dir / "chrome-cdp.log"
    if dry_run:
        return {"dry_run": True, "command": command, "pid_path": str(pid_path), "log_path": str(log_path)}
    config.logs_dir.mkdir(parents=True, exist_ok=True)
    if cdp_reachable(config.cdp_url):
        return {"ok": True, "already_running": True, "cdp_url": config.cdp_url}
    output = log_path.open("a", encoding="utf-8")
    process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT)
    output.close()
    pid_path.write_text(f"{process.pid}\n", encoding="utf-8")
    for _attempt in range(30):
        if cdp_reachable(config.cdp_url):
            return {"ok": True, "pid": process.pid, "cdp_url": config.cdp_url}
        time.sleep(1)
    return {"ok": False, "pid": process.pid, "cdp_url": config.cdp_url, "error": "CDP did not become reachable"}


def close_browser(config: TwitConfig, dry_run: bool = False) -> dict[str, object]:
    pid_path = config.logs_dir / "chrome-cdp.pid"
    pids = set()
    if pid_path.exists():
        try:
            pids.add(int(pid_path.read_text(encoding="utf-8").strip()))
        except ValueError:
            pass
    pids.update(_matching_pids(config))
    if dry_run:
        return {"dry_run": True, "pids": sorted(pids)}
    closed = []
    for pid in sorted(pids):
        try:
            os.kill(pid, signal.SIGTERM)
            closed.append(pid)
        except ProcessLookupError:
            pass
    return {"ok": True, "closed_pids": closed}


def _matching_pids(config: TwitConfig) -> set[int]:
    parsed = urlparse(config.cdp_url)
    port = parsed.port or 9222
    try:
        completed = subprocess.run(
            ["ps", "axo", "pid=,command="],
            text=True,
            capture_output=True,
            check=False,
        )
    except Exception:
        return set()
    matches = set()
    profile = str(config.chrome_profile)
    for line in completed.stdout.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        pid_text, _, command = stripped.partition(" ")
        if f"remote-debugging-port={port}" in command or profile in command:
            try:
                matches.add(int(pid_text))
            except ValueError:
                continue
    return matches
