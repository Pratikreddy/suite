#!/usr/bin/env python3
"""Generate an evidence report from Takeout download + network monitor logs."""

from __future__ import annotations

import argparse
import csv
import json
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any


DISK_WRITE_BASELINE_BPS = 102_012_837  # measured on /Volumes/pratik_data, 2026-07-04.


def to_float(value: Any, default: float = 0.0) -> float:
    try:
        if value in ("", None):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def to_int(value: Any, default: int = 0) -> int:
    try:
        if value in ("", None):
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def human_bytes(value: float) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(value)
    for unit in units:
        if abs(size) < 1000 or unit == units[-1]:
            return f"{size:.2f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1000
    return f"{size:.2f} TB"


def human_duration(seconds: float) -> str:
    seconds = max(0, int(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}h {minutes}m {secs}s"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8", errors="replace") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def pct(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    idx = min(len(values) - 1, max(0, round((len(values) - 1) * percentile)))
    return values[idx]


@dataclass
class Segment:
    start_ts: str
    end_ts: str
    seconds: float
    reason: str
    start_bytes: int
    end_bytes: int


def stall_segments(download_rows: list[dict[str, str]], *, min_seconds: float) -> list[Segment]:
    segments: list[Segment] = []
    open_start: dict[str, str] | None = None
    last_zero: dict[str, str] | None = None
    for row in download_rows:
        instant = to_float(row.get("instant_mbps"))
        total = to_int(row.get("total_bytes"))
        if total > 0 and instant <= 0.001:
            if open_start is None:
                open_start = row
            last_zero = row
        else:
            if open_start is not None and last_zero is not None:
                seconds = to_float(last_zero.get("elapsed_s")) - to_float(open_start.get("elapsed_s"))
                if seconds >= min_seconds:
                    segments.append(
                        Segment(
                            start_ts=open_start.get("timestamp_utc", ""),
                            end_ts=last_zero.get("timestamp_utc", ""),
                            seconds=seconds,
                            reason="file_growth_zero",
                            start_bytes=to_int(open_start.get("total_bytes")),
                            end_bytes=to_int(last_zero.get("total_bytes")),
                        )
                    )
            open_start = None
            last_zero = None
    if open_start is not None and last_zero is not None:
        seconds = to_float(last_zero.get("elapsed_s")) - to_float(open_start.get("elapsed_s"))
        if seconds >= min_seconds:
            segments.append(
                Segment(
                    start_ts=open_start.get("timestamp_utc", ""),
                    end_ts=last_zero.get("timestamp_utc", ""),
                    seconds=seconds,
                    reason="file_growth_zero",
                    start_bytes=to_int(open_start.get("total_bytes")),
                    end_bytes=to_int(last_zero.get("total_bytes")),
                )
            )
    return segments


def align_network_ratio(download_rows: list[dict[str, str]], network_rows: list[dict[str, str]]) -> dict[str, float]:
    if not download_rows or not network_rows:
        return {"samples": 0, "file_MBps_avg": 0.0, "net_rx_MBps_avg": 0.0, "net_to_file_ratio": 0.0}
    count = min(len(download_rows), len(network_rows), 240)
    d_tail = download_rows[-count:]
    n_tail = network_rows[-count:]
    file_values = [to_float(row.get("instant_mbps")) for row in d_tail]
    net_values = [to_float(row.get("rx_MBps")) for row in n_tail]
    file_avg = statistics.fmean(file_values) if file_values else 0.0
    net_avg = statistics.fmean(net_values) if net_values else 0.0
    return {
        "samples": float(count),
        "file_MBps_avg": file_avg,
        "net_rx_MBps_avg": net_avg,
        "net_to_file_ratio": net_avg / file_avg if file_avg > 0 else 0.0,
    }


def build_report(download_log: Path, network_log: Path, expected_bytes: int) -> dict[str, Any]:
    drows = rows(download_log)
    nrows = rows(network_log) if network_log else []
    data_rows = [row for row in drows if to_int(row.get("total_bytes")) > 0]
    last = drows[-1] if drows else {}
    first_data = data_rows[0] if data_rows else {}

    speeds = [to_float(row.get("instant_mbps")) for row in data_rows]
    nonzero_speeds = [value for value in speeds if value > 0.001]
    zero_samples = sum(1 for value in speeds if value <= 0.001)
    net_rx = [to_float(row.get("rx_MBps")) for row in nrows]
    pings = [to_float(row.get("ping_ms")) for row in nrows if row.get("ping_ms")]
    ping_losses = sum(to_int(row.get("ping_loss")) for row in nrows)
    stalls = stall_segments(data_rows, min_seconds=60)
    aligned = align_network_ratio(data_rows, nrows)

    total_bytes = to_int(last.get("total_bytes"))
    elapsed = to_float(last.get("elapsed_s"))
    active_elapsed = max(to_float(last.get("elapsed_s")) - to_float(first_data.get("elapsed_s")), 0.0)
    first_bytes = to_int(first_data.get("total_bytes"))
    active_delta = max(total_bytes - first_bytes, 0)
    active_avg_bps = active_delta / active_elapsed if active_elapsed > 0 else 0.0
    disk_util_pct = active_avg_bps / DISK_WRITE_BASELINE_BPS * 100 if DISK_WRITE_BASELINE_BPS else 0.0

    current_file_MBps = to_float(last.get("instant_mbps"))
    current_net_MBps = to_float(nrows[-1].get("rx_MBps")) if nrows else 0.0
    current_ping = to_float(nrows[-1].get("ping_ms")) if nrows and nrows[-1].get("ping_ms") else None

    if current_file_MBps <= 0.001 and current_net_MBps <= 0.25 and current_ping is not None:
        verdict = "upstream_idle_or_server_chrome_stall"
        reason = "file growth is zero, interface receive is near zero, ping still answers, and disk headroom is large"
    elif active_avg_bps < DISK_WRITE_BASELINE_BPS * 0.15:
        verdict = "upstream_throttled_not_disk_bound"
        reason = "active write pace is far below measured disk capability"
    elif ping_losses:
        verdict = "local_network_unstable"
        reason = "ping loss was observed during the transfer"
    else:
        verdict = "active_transfer"
        reason = "file is growing and no local disk bottleneck is visible"

    return {
        "verdict": verdict,
        "reason": reason,
        "download_log": str(download_log),
        "network_log": str(network_log) if network_log else "",
        "samples": len(data_rows),
        "total_bytes": total_bytes,
        "expected_bytes": expected_bytes,
        "remaining_bytes": max(expected_bytes - total_bytes, 0) if expected_bytes else None,
        "elapsed_s": elapsed,
        "active_elapsed_s": active_elapsed,
        "active_average_Bps": active_avg_bps,
        "disk_write_baseline_Bps": DISK_WRITE_BASELINE_BPS,
        "disk_utilization_pct": disk_util_pct,
        "speed_MBps": {
            "current": current_file_MBps,
            "avg_nonzero": statistics.fmean(nonzero_speeds) if nonzero_speeds else 0.0,
            "p50": pct(nonzero_speeds, 0.50),
            "p90": pct(nonzero_speeds, 0.90),
            "max": max(nonzero_speeds) if nonzero_speeds else 0.0,
            "zero_sample_count": zero_samples,
            "zero_sample_pct": (zero_samples / len(speeds) * 100) if speeds else 0.0,
        },
        "network": {
            "current_rx_MBps": current_net_MBps,
            "avg_rx_MBps": statistics.fmean(net_rx) if net_rx else 0.0,
            "p90_rx_MBps": pct(net_rx, 0.90),
            "max_rx_MBps": max(net_rx) if net_rx else 0.0,
            "current_ping_ms": current_ping,
            "avg_ping_ms": statistics.fmean(pings) if pings else None,
            "p90_ping_ms": pct(pings, 0.90),
            "ping_losses": ping_losses,
        },
        "aligned_last_window": aligned,
        "stall_segments": [segment.__dict__ for segment in stalls],
    }


def markdown(report: dict[str, Any]) -> str:
    speed = report["speed_MBps"]
    network = report["network"]
    stalls = report["stall_segments"]
    lines = [
        "# Takeout Throttle Evidence Report",
        "",
        f"Verdict: `{report['verdict']}`",
        "",
        report["reason"],
        "",
        "## Current Transfer",
        "",
        f"- Downloaded: {human_bytes(report['total_bytes'])}",
        f"- Expected archive: {human_bytes(report['expected_bytes'])}",
        f"- Remaining: {human_bytes(report['remaining_bytes'] or 0)}",
        f"- Elapsed: {human_duration(report['elapsed_s'])}",
        f"- Active average: {human_bytes(report['active_average_Bps'])}/s",
        f"- Disk baseline write: {human_bytes(report['disk_write_baseline_Bps'])}/s",
        f"- Disk utilization at active average: {report['disk_utilization_pct']:.1f}%",
        "",
        "## File Growth Speed",
        "",
        f"- Current: {speed['current']:.3f} MB/s",
        f"- Nonzero average: {speed['avg_nonzero']:.3f} MB/s",
        f"- p50: {speed['p50']:.3f} MB/s",
        f"- p90: {speed['p90']:.3f} MB/s",
        f"- Max: {speed['max']:.3f} MB/s",
        f"- Zero-speed samples: {speed['zero_sample_count']} ({speed['zero_sample_pct']:.1f}%)",
        "",
        "## Network Signal",
        "",
        f"- Current RX: {network['current_rx_MBps']:.3f} MB/s",
        f"- Average RX: {network['avg_rx_MBps']:.3f} MB/s",
        f"- p90 RX: {network['p90_rx_MBps']:.3f} MB/s",
        f"- Max RX: {network['max_rx_MBps']:.3f} MB/s",
        f"- Current ping: {network['current_ping_ms'] if network['current_ping_ms'] is not None else 'loss'} ms",
        f"- Average ping: {network['avg_ping_ms']:.1f} ms" if network["avg_ping_ms"] is not None else "- Average ping: unknown",
        f"- p90 ping: {network['p90_ping_ms']:.1f} ms",
        f"- Ping losses: {network['ping_losses']}",
        "",
        "## Stall Segments",
        "",
    ]
    if stalls:
        for segment in stalls[-20:]:
            lines.append(
                f"- {segment['start_ts']} to {segment['end_ts']} "
                f"({human_duration(segment['seconds'])}), bytes unchanged at {human_bytes(segment['end_bytes'])}"
            )
    else:
        lines.append("- No >=60s zero-growth segments found.")
    lines += [
        "",
        "## Interpretation",
        "",
        "This report distinguishes local disk limits from upstream throttling by comparing measured disk write capacity, Chrome partial-file growth, interface receive rate, and ping health. If disk capacity is far above file growth while ping still works and receive traffic collapses, the local drive is not the bottleneck.",
    ]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--download-log", required=True, type=Path)
    parser.add_argument("--network-log", default="", type=Path)
    parser.add_argument("--expected-bytes", type=int, default=0)
    parser.add_argument("--json-out", type=Path, default=None)
    parser.add_argument("--md-out", type=Path, default=None)
    args = parser.parse_args()

    report = build_report(args.download_log, args.network_log, args.expected_bytes)
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    text = markdown(report)
    if args.md_out:
        args.md_out.parent.mkdir(parents=True, exist_ok=True)
        args.md_out.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
