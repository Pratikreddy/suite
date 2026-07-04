#!/usr/bin/env python3
"""Tiny local dashboard for the active Takeout download monitor."""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import socket
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse


ACTIVE_SUFFIXES = (".crdownload", ".download", ".part", ".tmp")


HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Takeout Transfer</title>
  <style>
    :root {
      color-scheme: light;
      --bg: #f5f7f8;
      --panel: #ffffff;
      --text: #17202a;
      --muted: #667085;
      --line: #d7dde2;
      --accent: #146c94;
      --warn: #b45309;
      --ok: #0f7a4f;
      --bad: #b42318;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      letter-spacing: 0;
    }
    .wrap {
      max-width: 1180px;
      margin: 0 auto;
      padding: 18px;
    }
    header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      padding: 12px 0 18px;
      border-bottom: 1px solid var(--line);
    }
    h1 {
      margin: 0;
      font-size: 24px;
      line-height: 1.1;
      font-weight: 700;
    }
    .sub {
      margin-top: 6px;
      color: var(--muted);
      font-size: 13px;
      overflow-wrap: anywhere;
    }
    .badge {
      min-width: 180px;
      text-align: center;
      border: 1px solid var(--line);
      border-radius: 8px;
      background: var(--panel);
      padding: 10px 12px;
      font-weight: 700;
    }
    .badge.idle { color: var(--warn); }
    .badge.live { color: var(--ok); }
    .badge.stale { color: var(--bad); }
    .grid {
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 10px;
      margin: 16px 0;
    }
    .card {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 12px;
      min-height: 92px;
    }
    .label {
      color: var(--muted);
      font-size: 12px;
      text-transform: uppercase;
      font-weight: 700;
    }
    .value {
      margin-top: 8px;
      font-size: 22px;
      line-height: 1.15;
      font-weight: 700;
      overflow-wrap: anywhere;
    }
    .small {
      margin-top: 5px;
      color: var(--muted);
      font-size: 12px;
      overflow-wrap: anywhere;
    }
    .wide {
      grid-column: span 2;
    }
    .bar {
      height: 12px;
      border-radius: 8px;
      overflow: hidden;
      background: #e7eaee;
      margin-top: 10px;
      border: 1px solid #d2d8df;
    }
    .fill {
      height: 100%;
      width: 0%;
      background: var(--accent);
      transition: width 240ms ease;
    }
    table {
      width: 100%;
      border-collapse: collapse;
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      overflow: hidden;
    }
    th, td {
      padding: 9px 10px;
      border-bottom: 1px solid var(--line);
      text-align: left;
      font-size: 13px;
      vertical-align: top;
    }
    th {
      color: var(--muted);
      text-transform: uppercase;
      font-size: 11px;
      letter-spacing: 0;
      background: #fbfcfd;
    }
    tr:last-child td { border-bottom: 0; }
    .path {
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 12px;
      overflow-wrap: anywhere;
    }
    .notice {
      margin: 12px 0;
      padding: 12px;
      border-radius: 8px;
      border: 1px solid var(--line);
      background: #fffdf5;
      color: #6b3d00;
      font-weight: 600;
    }
    .notice.live {
      background: #f0fff8;
      color: #075f3a;
    }
    .charts {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 10px;
      margin: 16px 0;
    }
    .chart-card {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 8px;
      padding: 12px;
    }
    .chart-title {
      color: var(--muted);
      font-size: 12px;
      text-transform: uppercase;
      font-weight: 700;
      margin-bottom: 8px;
    }
    canvas {
      display: block;
      width: 100%;
      height: 180px;
      border: 1px solid #e5e9ee;
      background: #fbfcfd;
      border-radius: 6px;
    }
    @media (max-width: 850px) {
      header { flex-direction: column; }
      .badge { width: 100%; }
      .grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
      .wide { grid-column: span 2; }
    }
    @media (max-width: 520px) {
      .grid { grid-template-columns: 1fr; }
      .wide { grid-column: span 1; }
      .value { font-size: 19px; }
    }
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div>
        <h1>Takeout Transfer</h1>
        <div class="sub" id="watching"></div>
      </div>
      <div class="badge idle" id="state">Waiting</div>
    </header>

    <div class="notice" id="notice">Loading monitor state...</div>

    <section class="grid">
      <div class="card">
        <div class="label">Bytes Seen</div>
        <div class="value" id="bytes">0 B</div>
        <div class="small" id="files">0 files</div>
      </div>
      <div class="card">
        <div class="label">Instant Speed</div>
        <div class="value" id="instant">0 B/s</div>
        <div class="small">last sample interval</div>
      </div>
      <div class="card">
        <div class="label">Average Speed</div>
        <div class="value" id="average">0 B/s</div>
        <div class="small" id="elapsed">elapsed unknown</div>
      </div>
      <div class="card">
        <div class="label">Package ETA</div>
        <div class="value" id="eta">unknown</div>
        <div class="small" id="remaining">remaining unknown</div>
      </div>
      <div class="card">
        <div class="label">Full Archive ETA</div>
        <div class="value" id="fullEta">unknown</div>
        <div class="small" id="fullRemaining">remaining unknown</div>
      </div>
      <div class="card">
        <div class="label">Bottleneck</div>
        <div class="value" id="bottleneck">unknown</div>
        <div class="small" id="bottleneckDetail">disk baseline: 102 MB/s write</div>
      </div>
      <div class="card">
        <div class="label">Network Check</div>
        <div class="value">38.11 Mbps</div>
        <div class="small">Apple test while transfer ran: 4.76 MB/s down · latency 112 ms · low responsiveness</div>
      </div>
      <div class="card">
        <div class="label">Live Interface RX</div>
        <div class="value" id="netRx">starting</div>
        <div class="small" id="netTx">en0 sampler starting</div>
      </div>
      <div class="card">
        <div class="label">Live Ping</div>
        <div class="value" id="ping">starting</div>
        <div class="small" id="netErrors">interface errors unknown</div>
      </div>
      <div class="card wide">
        <div class="label">Package Progress Target</div>
        <div class="value" id="progressText">0%</div>
        <div class="bar"><div class="fill" id="fill"></div></div>
        <div class="small" id="target"></div>
      </div>
      <div class="card wide">
        <div class="label">Last Update</div>
        <div class="value" id="updated">unknown</div>
        <div class="small" id="logPath"></div>
      </div>
    </section>

    <section class="charts">
      <div class="chart-card">
        <div class="chart-title">Chrome File Write Speed MB/s</div>
        <canvas id="downloadChart" width="560" height="180"></canvas>
      </div>
      <div class="chart-card">
        <div class="chart-title">Network RX vs File Write MB/s</div>
        <canvas id="networkChart" width="560" height="180"></canvas>
      </div>
      <div class="chart-card">
        <div class="chart-title">Ping Latency ms</div>
        <canvas id="pingChart" width="560" height="180"></canvas>
      </div>
      <div class="chart-card">
        <div class="chart-title">Package Progress</div>
        <canvas id="progressChart" width="560" height="180"></canvas>
      </div>
    </section>

    <table>
      <thead>
        <tr>
          <th>File</th>
          <th>Size</th>
          <th>State</th>
          <th>Modified</th>
        </tr>
      </thead>
      <tbody id="fileRows">
        <tr><td colspan="4">No files yet.</td></tr>
      </tbody>
    </table>
  </div>

  <script>
    const fmt = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });
    function humanBytes(n) {
      n = Number(n || 0);
      const units = ["B", "KB", "MB", "GB", "TB"];
      let i = 0;
      while (Math.abs(n) >= 1000 && i < units.length - 1) { n /= 1000; i++; }
      return (i === 0 ? Math.round(n) : fmt.format(n)) + " " + units[i];
    }
    function humanDuration(sec) {
      if (sec === null || sec === undefined || sec === "" || Number(sec) < 0 || !Number.isFinite(Number(sec))) return "unknown";
      sec = Math.round(Number(sec));
      const h = Math.floor(sec / 3600);
      const m = Math.floor((sec % 3600) / 60);
      const s = sec % 60;
      if (h) return `${h}h ${m}m ${s}s`;
      if (m) return `${m}m ${s}s`;
      return `${s}s`;
    }
    function setText(id, text) { document.getElementById(id).textContent = text; }
    function drawChart(canvasId, series, options = {}) {
      const canvas = document.getElementById(canvasId);
      const ctx = canvas.getContext("2d");
      const w = canvas.width;
      const h = canvas.height;
      ctx.clearRect(0, 0, w, h);
      ctx.fillStyle = "#fbfcfd";
      ctx.fillRect(0, 0, w, h);
      ctx.strokeStyle = "#d7dde2";
      ctx.lineWidth = 1;
      for (let i = 1; i <= 3; i++) {
        const y = Math.round((h - 28) * i / 4) + 8;
        ctx.beginPath();
        ctx.moveTo(38, y);
        ctx.lineTo(w - 8, y);
        ctx.stroke();
      }
      const all = series.flatMap(item => item.values).filter(v => Number.isFinite(v));
      const maxValue = Math.max(options.minMax || 0, ...all, 1);
      ctx.fillStyle = "#667085";
      ctx.font = "11px -apple-system, BlinkMacSystemFont, sans-serif";
      ctx.fillText("0", 8, h - 18);
      ctx.fillText(maxValue.toFixed(maxValue >= 10 ? 0 : 1), 8, 18);
      const plotW = w - 48;
      const plotH = h - 34;
      const colors = ["#146c94", "#0f7a4f", "#b45309", "#7c3aed"];
      series.forEach((item, idx) => {
        const values = item.values.filter(v => Number.isFinite(v));
        if (values.length < 2) return;
        ctx.strokeStyle = colors[idx % colors.length];
        ctx.lineWidth = 2;
        ctx.beginPath();
        values.forEach((value, i) => {
          const x = 38 + (plotW * i / Math.max(values.length - 1, 1));
          const y = 8 + plotH - (plotH * value / maxValue);
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        });
        ctx.stroke();
        ctx.fillStyle = colors[idx % colors.length];
        ctx.fillText(item.label, 44 + idx * 145, h - 5);
      });
    }
    async function drawHistory() {
      const res = await fetch("/api/history", { cache: "no-store" });
      const data = await res.json();
      const download = data.download.map(row => Number(row.instant_MBps || 0));
      const netRx = data.network.map(row => Number(row.rx_MBps || 0));
      const ping = data.network.map(row => Number(row.ping_ms || 0)).filter(v => v > 0);
      const progress = data.download.map(row => Number(row.package_percent || 0));
      drawChart("downloadChart", [{ label: "file MB/s", values: download }]);
      drawChart("networkChart", [
        { label: "network RX MB/s", values: netRx },
        { label: "file MB/s", values: download.slice(-netRx.length) },
      ]);
      drawChart("pingChart", [{ label: "ping ms", values: ping }]);
      drawChart("progressChart", [{ label: "package %", values: progress }], { minMax: 100 });
    }
    async function tick() {
      try {
        const res = await fetch("/api/status", { cache: "no-store" });
        const data = await res.json();
        setText("watching", data.directory);
        setText("bytes", humanBytes(data.total_bytes));
        setText("files", `${data.file_count} file${data.file_count === 1 ? "" : "s"} · ${data.active_count} active/growing`);
        setText("instant", humanBytes(data.instant_bps) + "/s");
        setText("average", humanBytes(data.average_bps) + "/s");
        setText("elapsed", "elapsed " + humanDuration(data.elapsed_s));
        setText("eta", humanDuration(data.eta_s));
        setText("remaining", data.remaining_bytes === null ? "remaining unknown" : humanBytes(data.remaining_bytes) + " remaining");
        setText("fullEta", humanDuration(data.full_eta_s));
        setText("fullRemaining", data.full_remaining_bytes === null ? "remaining unknown" : humanBytes(data.full_remaining_bytes) + " remaining at active pace");
        const diskBps = 102012837;
        const paceBps = data.average_bps || data.instant_bps || 0;
        if (paceBps > 0 && paceBps < diskBps * 0.5) {
          setText("bottleneck", "Google/network");
          setText("bottleneckDetail", `disk baseline ${humanBytes(diskBps)}/s write · active pace ${humanBytes(paceBps)}/s`);
        } else if (paceBps > 0) {
          setText("bottleneck", "near disk pace");
          setText("bottleneckDetail", `disk baseline ${humanBytes(diskBps)}/s write · active pace ${humanBytes(paceBps)}/s`);
        } else {
          setText("bottleneck", "waiting");
          setText("bottleneckDetail", `disk baseline ${humanBytes(diskBps)}/s write`);
        }
        setText("updated", data.updated_at || "unknown");
        setText("logPath", data.log_path);
        setText("target", data.expected_bytes ? humanBytes(data.expected_bytes) + " current package target from Chrome history" : "no target");
        if (data.network) {
          setText("netRx", humanBytes(data.network.rx_bps) + "/s");
          setText("netTx", `${data.network.interface} TX ${humanBytes(data.network.tx_bps)}/s`);
          setText("ping", data.network.ping_ms === null ? "loss" : Number(data.network.ping_ms).toFixed(1) + " ms");
          setText("netErrors", `input errors ${data.network.input_errors} · output errors ${data.network.output_errors}`);
        }
        const pct = data.expected_bytes ? Math.min(100, (data.total_bytes / data.expected_bytes) * 100) : 0;
        document.getElementById("fill").style.width = pct + "%";
        setText("progressText", fmt.format(pct) + "%");

        const state = document.getElementById("state");
        const notice = document.getElementById("notice");
        state.className = "badge " + data.state_class;
        state.textContent = data.state_label;
        notice.className = "notice " + (data.total_bytes > 0 ? "live" : "");
        notice.textContent = data.notice;

        const body = document.getElementById("fileRows");
        if (!data.files.length) {
          body.innerHTML = '<tr><td colspan="4">No files have landed in this folder yet. Click the first Google Takeout download package in Chrome, then save it into the folder shown at the top of this page.</td></tr>';
        } else {
          body.innerHTML = data.files.map(file => `
            <tr>
              <td class="path">${file.name}</td>
              <td>${humanBytes(file.bytes)}</td>
              <td>${file.state}</td>
              <td>${file.mtime}</td>
            </tr>
          `).join("");
        }
      } catch (err) {
        const state = document.getElementById("state");
        state.className = "badge stale";
        state.textContent = "Dashboard error";
        document.getElementById("notice").textContent = String(err);
      }
    }
    tick();
    drawHistory();
    setInterval(tick, 1000);
    setInterval(drawHistory, 5000);
  </script>
</body>
</html>
"""


def now_utc() -> str:
    return dt.datetime.now(dt.UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def latest_log_row(log_path: Path) -> dict[str, str]:
    rows = log_rows(log_path)
    return rows[-1] if rows else {}


def log_rows(log_path: Path) -> list[dict[str, str]]:
    if not log_path or not log_path.exists() or log_path.is_dir():
        return []
    rows: list[dict[str, str]] = []
    with log_path.open(newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        for row in reader:
            rows.append(row)
    return rows


def latest_network_row(log_path: Path) -> dict[str, str]:
    rows = log_rows(log_path)
    return rows[-1] if rows else {}


def scan_files(directory: Path) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for root, _, names in os.walk(directory):
        for name in names:
            if name.startswith("._"):
                continue
            path = Path(root) / name
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            rel = path.relative_to(directory)
            active = name.endswith(ACTIVE_SUFFIXES)
            rows.append(
                {
                    "name": str(rel),
                    "bytes": stat.st_size,
                    "state": "active" if active else "present",
                    "mtime": dt.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
    return sorted(rows, key=lambda item: int(item["bytes"]), reverse=True)


def to_float(value: object, default: float = 0.0) -> float:
    try:
        if value in (None, ""):
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def to_int(value: object, default: int = 0) -> int:
    try:
        if value in (None, ""):
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


class Handler(BaseHTTPRequestHandler):
    directory: Path
    log_path: Path
    network_log_path: Path
    expected_bytes: int
    full_expected_bytes: int

    def log_message(self, _fmt: str, *_args: object) -> None:
        return

    def send_json(self, payload: object) -> None:
        encoded = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            encoded = HTML.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(encoded)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(encoded)
            return
        if parsed.path == "/api/status":
            rows = log_rows(self.log_path)
            row = rows[-1] if rows else {}
            network_row = latest_network_row(self.network_log_path)
            files = scan_files(self.directory)
            total = sum(int(item["bytes"]) for item in files)
            expected = self.expected_bytes or to_int(row.get("expected_bytes"), 0)
            remaining = expected - total if expected and expected > total else None
            instant_mbps = to_float(row.get("instant_mbps"))
            positive_rows = [item for item in rows if to_int(item.get("total_bytes")) > 0]
            active_average_mbps = 0.0
            if positive_rows:
                first_positive = positive_rows[0]
                first_index = rows.index(first_positive)
                baseline = rows[first_index - 1] if first_index > 0 else first_positive
                active_elapsed = max(to_float(row.get("elapsed_s")) - to_float(baseline.get("elapsed_s")), 0.001)
                active_delta = max(total - to_int(baseline.get("total_bytes")), 0)
                active_average_mbps = active_delta / active_elapsed / 1_000_000
            rolling_mbps = instant_mbps
            if len(positive_rows) >= 2:
                window = positive_rows[-12:]
                baseline = window[0]
                window_elapsed = max(to_float(row.get("elapsed_s")) - to_float(baseline.get("elapsed_s")), 0.001)
                window_delta = max(total - to_int(baseline.get("total_bytes")), 0)
                rolling_mbps = window_delta / window_elapsed / 1_000_000
            eta_speed_mbps = rolling_mbps or active_average_mbps or instant_mbps
            eta = remaining / (eta_speed_mbps * 1_000_000) if remaining is not None and eta_speed_mbps > 0 else None
            full_expected = self.full_expected_bytes or expected
            full_remaining = full_expected - total if full_expected and full_expected > total else None
            full_eta = (
                full_remaining / (eta_speed_mbps * 1_000_000)
                if full_remaining is not None and eta_speed_mbps > 0
                else None
            )
            active_count = sum(1 for item in files if item["state"] == "active")
            network_rx_mbps = to_float(network_row.get("rx_MBps")) if network_row else 0.0
            ping_alive = bool(network_row and network_row.get("ping_ms", "") != "")
            if total > 0 and instant_mbps <= 0.001 and network_rx_mbps <= 0.25 and ping_alive:
                state_label = "Upstream idle/stalled"
                state_class = "stale"
                notice = (
                    "Chrome has a partial Takeout file, but file growth is zero and network receive is near zero "
                    "while ping still answers. Disk is not the bottleneck; check Chrome Downloads for pause/fail/resume."
                )
            elif total > 0:
                state_label = "Receiving data"
                state_class = "live"
                notice = "Data is landing in the package folder. Package ETA is for the current 53.69 GB file; full archive ETA is for the 746.71 GB export at the same active pace."
            else:
                state_label = "Waiting for file"
                state_class = "idle"
                notice = (
                    "No file has landed in package-01 yet. Open the Google Takeout archive page in Chrome, "
                    "click the first Download package, and choose this folder when Chrome asks where to save: "
                    + str(self.directory)
                )
            payload = {
                "updated_at": now_utc(),
                "directory": str(self.directory),
                "log_path": str(self.log_path),
                "elapsed_s": to_float(row.get("elapsed_s")),
                "file_count": len(files),
                "active_count": active_count,
                "total_bytes": total,
                "instant_bps": instant_mbps * 1_000_000,
                "average_bps": active_average_mbps * 1_000_000,
                "expected_bytes": expected,
                "remaining_bytes": remaining,
                "eta_s": eta,
                "full_expected_bytes": full_expected,
                "full_remaining_bytes": full_remaining,
                "full_eta_s": full_eta,
                "network": {
                    "interface": network_row.get("interface", ""),
                    "rx_bps": to_float(network_row.get("rx_MBps")) * 1_000_000,
                    "tx_bps": to_float(network_row.get("tx_MBps")) * 1_000_000,
                    "rx_Mbps": to_float(network_row.get("rx_Mbps")),
                    "tx_Mbps": to_float(network_row.get("tx_Mbps")),
                    "ping_ms": None if network_row.get("ping_ms", "") == "" else to_float(network_row.get("ping_ms")),
                    "ping_loss": to_int(network_row.get("ping_loss")),
                    "input_errors": to_int(network_row.get("input_errors")),
                    "output_errors": to_int(network_row.get("output_errors")),
                }
                if network_row
                else None,
                "state_label": state_label,
                "state_class": state_class,
                "notice": notice,
                "files": files[:20],
            }
            self.send_json(payload)
            return
        if parsed.path == "/api/history":
            download_rows = log_rows(self.log_path)[-240:]
            network_rows = log_rows(self.network_log_path)[-240:] if self.network_log_path else []
            expected = self.expected_bytes
            download = []
            for item in download_rows:
                total_bytes = to_int(item.get("total_bytes"))
                download.append(
                    {
                        "timestamp_utc": item.get("timestamp_utc", ""),
                        "elapsed_s": to_float(item.get("elapsed_s")),
                        "instant_MBps": to_float(item.get("instant_mbps")),
                        "total_bytes": total_bytes,
                        "package_percent": (total_bytes / expected * 100) if expected else 0,
                    }
                )
            network = []
            for item in network_rows:
                network.append(
                    {
                        "timestamp_utc": item.get("timestamp_utc", ""),
                        "elapsed_s": to_float(item.get("elapsed_s")),
                        "rx_MBps": to_float(item.get("rx_MBps")),
                        "tx_MBps": to_float(item.get("tx_MBps")),
                        "ping_ms": to_float(item.get("ping_ms")) if item.get("ping_ms", "") != "" else None,
                    }
                )
            self.send_json({"download": download, "network": network})
            return
        self.send_response(404)
        self.end_headers()


def pick_port(preferred: int) -> int:
    for port in range(preferred, preferred + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    raise RuntimeError("no free local port found")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--network-log", default="")
    parser.add_argument("--expected-bytes", type=int, default=0)
    parser.add_argument("--full-expected-bytes", type=int, default=0)
    parser.add_argument("--port", type=int, default=8796)
    parser.add_argument("--url-file", default="")
    args = parser.parse_args()

    Handler.directory = Path(args.directory)
    Handler.log_path = Path(args.log)
    Handler.network_log_path = Path(args.network_log) if args.network_log else Path("")
    Handler.expected_bytes = args.expected_bytes
    Handler.full_expected_bytes = args.full_expected_bytes
    port = pick_port(args.port)
    url = f"http://127.0.0.1:{port}/"
    if args.url_file:
        Path(args.url_file).write_text(url + "\n")
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(url, flush=True)
    server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
