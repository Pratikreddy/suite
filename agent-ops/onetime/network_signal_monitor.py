#!/usr/bin/env python3
"""Log lightweight network signals during a long transfer."""

from __future__ import annotations

import argparse
import datetime as dt
import re
import signal
import subprocess
import sys
import time
from pathlib import Path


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


def default_interface() -> str:
    result = subprocess.run(["route", "get", "default"], text=True, capture_output=True, check=False)
    for line in result.stdout.splitlines():
        if "interface:" in line:
            return line.split("interface:", 1)[1].strip()
    return "en0"


def interface_counters(interface: str) -> tuple[int, int, int, int]:
    result = subprocess.run(["netstat", "-ibn", "-I", interface], text=True, capture_output=True, check=False)
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 11 and parts[0] == interface and parts[2].startswith("<Link"):
            return int(parts[6]), int(parts[9]), int(parts[5]), int(parts[8])
    raise RuntimeError(f"could not read counters for {interface}")


def ping_ms(host: str) -> tuple[float | None, int]:
    result = subprocess.run(
        ["ping", "-c", "1", "-W", "1000", host],
        text=True,
        capture_output=True,
        check=False,
        timeout=3,
    )
    if result.returncode != 0:
        return None, 1
    match = re.search(r"time=([0-9.]+) ms", result.stdout)
    if not match:
        return None, 1
    return float(match.group(1)), 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--interface", default="")
    parser.add_argument("--log", required=True)
    parser.add_argument("--status", required=True)
    parser.add_argument("--interval", type=float, default=5.0)
    parser.add_argument("--ping-host", default="8.8.8.8")
    args = parser.parse_args()

    interface = args.interface or default_interface()
    log_path = Path(args.log)
    status_path = Path(args.status)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    status_path.parent.mkdir(parents=True, exist_ok=True)

    if not log_path.exists() or log_path.stat().st_size == 0:
        log_path.write_text(
            "\t".join(
                [
                    "timestamp_utc",
                    "elapsed_s",
                    "interface",
                    "rx_bytes",
                    "tx_bytes",
                    "rx_delta_bytes",
                    "tx_delta_bytes",
                    "interval_s",
                    "rx_MBps",
                    "tx_MBps",
                    "rx_Mbps",
                    "tx_Mbps",
                    "input_errors",
                    "output_errors",
                    "ping_host",
                    "ping_ms",
                    "ping_loss",
                ]
            )
            + "\n"
        )

    stop = False

    def handle_stop(_signum: int, _frame: object) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGTERM, handle_stop)
    signal.signal(signal.SIGINT, handle_stop)

    start = time.time()
    previous_time = start
    previous_rx, previous_tx, previous_ierr, previous_oerr = interface_counters(interface)

    while not stop:
        now = time.time()
        interval_s = max(now - previous_time, 0.001)
        rx, tx, ierr, oerr = interface_counters(interface)
        rx_delta = max(rx - previous_rx, 0)
        tx_delta = max(tx - previous_tx, 0)
        ping_value, ping_loss = ping_ms(args.ping_host)
        rx_MBps = rx_delta / interval_s / 1_000_000
        tx_MBps = tx_delta / interval_s / 1_000_000
        rx_Mbps = rx_MBps * 8
        tx_Mbps = tx_MBps * 8

        with log_path.open("a") as handle:
            handle.write(
                "\t".join(
                    [
                        utc_now(),
                        f"{now - start:.1f}",
                        interface,
                        str(rx),
                        str(tx),
                        str(rx_delta),
                        str(tx_delta),
                        f"{interval_s:.3f}",
                        f"{rx_MBps:.3f}",
                        f"{tx_MBps:.3f}",
                        f"{rx_Mbps:.3f}",
                        f"{tx_Mbps:.3f}",
                        str(ierr),
                        str(oerr),
                        args.ping_host,
                        "" if ping_value is None else f"{ping_value:.3f}",
                        str(ping_loss),
                    ]
                )
                + "\n"
            )

        status_path.write_text(
            "\n".join(
                [
                    f"updated_at: {utc_now()}",
                    f"interface: {interface}",
                    f"rx_speed: {human_bytes(rx_delta / interval_s)}/s ({rx_Mbps:.2f} Mbps)",
                    f"tx_speed: {human_bytes(tx_delta / interval_s)}/s ({tx_Mbps:.2f} Mbps)",
                    f"ping_host: {args.ping_host}",
                    f"ping_ms: {ping_value if ping_value is not None else 'loss'}",
                    f"input_errors: {ierr}",
                    f"output_errors: {oerr}",
                    f"log: {log_path}",
                ]
            )
            + "\n"
        )

        previous_rx, previous_tx = rx, tx
        previous_ierr, previous_oerr = ierr, oerr
        previous_time = now
        time.sleep(args.interval)

    return 0


if __name__ == "__main__":
    sys.exit(main())
