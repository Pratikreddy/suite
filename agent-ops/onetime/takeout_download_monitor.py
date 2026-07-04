#!/usr/bin/env python3
"""Monitor a Takeout download folder and record size/speed/ETA samples."""

from __future__ import annotations

import argparse
import datetime as dt
import os
import signal
import sys
import time
from pathlib import Path


ACTIVE_SUFFIXES = (".crdownload", ".download", ".part", ".tmp")


def utc_now() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def human_bytes(value: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(value)
    for unit in units:
        if abs(size) < 1000 or unit == units[-1]:
            return f"{size:.2f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1000
    return f"{size:.2f} TB"


def human_duration(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "unknown"
    seconds = int(seconds)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def scan(directory: Path) -> list[tuple[Path, int]]:
    rows: list[tuple[Path, int]] = []
    for root, _, files in os.walk(directory):
        for name in files:
            path = Path(root) / name
            try:
                rows.append((path, path.stat().st_size))
            except FileNotFoundError:
                continue
    return rows


def write_status(
    status_path: Path,
    directory: Path,
    log_path: Path,
    start_epoch: float,
    expected_bytes: int,
    expected_label: str,
    files: list[tuple[Path, int]],
    previous_sizes: dict[str, int],
    total_bytes: int,
    delta_bytes: int,
    interval_s: float,
    avg_bps: float,
) -> None:
    active = [
        (path, size)
        for path, size in files
        if path.name.endswith(ACTIVE_SUFFIXES) or size != previous_sizes.get(str(path), size)
    ]
    complete = [item for item in files if item not in active]
    inst_bps = delta_bytes / interval_s if interval_s > 0 else 0.0
    eta = None
    remaining = None
    if expected_bytes > total_bytes and avg_bps > 0:
        remaining = expected_bytes - total_bytes
        eta = remaining / avg_bps

    top = sorted(files, key=lambda item: item[1], reverse=True)[:8]
    lines = [
        f"updated_at: {utc_now()}",
        f"watching: {directory}",
        f"log: {log_path}",
        f"elapsed: {human_duration(time.time() - start_epoch)}",
        f"expected_label: {expected_label or 'not_set'}",
        f"expected_bytes: {expected_bytes or 0} ({human_bytes(expected_bytes) if expected_bytes else 'unknown'})",
        f"total_bytes_seen: {total_bytes} ({human_bytes(total_bytes)})",
        f"remaining_to_expected: {remaining if remaining is not None else ''} ({human_bytes(remaining) if remaining is not None else 'unknown'})",
        f"instant_speed: {human_bytes(inst_bps)}/s",
        f"average_speed: {human_bytes(avg_bps)}/s",
        f"eta_to_expected: {human_duration(eta)}",
        f"file_count: {len(files)}",
        f"active_or_growing_files: {len(active)}",
        f"complete_or_idle_files: {len(complete)}",
        "",
        "largest_files:",
    ]
    if top:
        for path, size in top:
            marker = "active" if any(path == active_path for active_path, _ in active) else "idle"
            lines.append(f"- {human_bytes(size)}\t{marker}\t{path.name}")
    else:
        lines.append("- none yet")
    status_path.write_text("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--status", required=True)
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--expected-bytes", type=int, default=0)
    parser.add_argument("--expected-label", default="")
    args = parser.parse_args()

    directory = Path(args.directory)
    log_path = Path(args.log)
    status_path = Path(args.status)
    directory.mkdir(parents=True, exist_ok=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    status_path.parent.mkdir(parents=True, exist_ok=True)

    stop = False

    def handle_stop(_signum: int, _frame: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, handle_stop)
    signal.signal(signal.SIGINT, handle_stop)

    start_epoch = time.time()
    previous_total = 0
    previous_epoch = start_epoch
    previous_sizes: dict[str, int] = {}

    if not log_path.exists() or log_path.stat().st_size == 0:
        log_path.write_text(
            "\t".join(
                [
                    "timestamp_utc",
                    "elapsed_s",
                    "file_count",
                    "active_or_growing_count",
                    "total_bytes",
                    "delta_bytes",
                    "interval_s",
                    "instant_mbps",
                    "average_mbps",
                    "expected_label",
                    "expected_bytes",
                    "remaining_bytes",
                    "eta_s",
                    "largest_file",
                    "largest_file_bytes",
                ]
            )
            + "\n"
        )

    while not stop:
        now = time.time()
        files = scan(directory)
        total = sum(size for _, size in files)
        interval_s = max(now - previous_epoch, 0.001)
        delta = max(total - previous_total, 0)
        avg_bps = total / max(now - start_epoch, 0.001)
        inst_bps = delta / interval_s
        active_count = sum(
            1
            for path, size in files
            if path.name.endswith(ACTIVE_SUFFIXES) or size != previous_sizes.get(str(path), size)
        )
        remaining = ""
        eta = ""
        if args.expected_bytes > total and avg_bps > 0:
            remaining_int = args.expected_bytes - total
            remaining = str(remaining_int)
            eta = f"{remaining_int / avg_bps:.1f}"
        largest_path = ""
        largest_bytes = 0
        if files:
            largest_path_obj, largest_bytes = max(files, key=lambda item: item[1])
            largest_path = largest_path_obj.name

        with log_path.open("a") as handle:
            handle.write(
                "\t".join(
                    [
                        utc_now(),
                        f"{now - start_epoch:.1f}",
                        str(len(files)),
                        str(active_count),
                        str(total),
                        str(delta),
                        f"{interval_s:.3f}",
                        f"{inst_bps / 1_000_000:.3f}",
                        f"{avg_bps / 1_000_000:.3f}",
                        args.expected_label,
                        str(args.expected_bytes),
                        remaining,
                        eta,
                        largest_path,
                        str(largest_bytes),
                    ]
                )
                + "\n"
            )

        write_status(
            status_path,
            directory,
            log_path,
            start_epoch,
            args.expected_bytes,
            args.expected_label,
            files,
            previous_sizes,
            total,
            delta,
            interval_s,
            avg_bps,
        )
        previous_total = total
        previous_epoch = now
        previous_sizes = {str(path): size for path, size in files}
        time.sleep(args.interval)

    return 0


if __name__ == "__main__":
    sys.exit(main())
