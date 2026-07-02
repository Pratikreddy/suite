#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import socket
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import PORTS  # noqa: E402

GATE_PATH = ROOT / "suite-data-gate.json"
DEFAULT_OUTPUT = ROOT / "runtime" / "logs" / "portchecker.jsonl"


def gate_ports() -> dict[str, int]:
    payload = json.loads(GATE_PATH.read_text())
    ports = payload.get("ports", {})
    read_api = int(ports.get("read_api", PORTS["read_api"]))
    result = {
        "read-api": read_api,
        "switchboard": read_api,
        "palimpsest-ui": int(ports.get("palimpsest_ui", PORTS["palimpsest_ui"])),
        "postgres": int(os.environ.get("SUITE_PG_PORT") or PORTS["postgres"]),
    }
    if os.environ.get("SUITE_METABASE_ENABLED") == "1":
        result["metabase"] = int(os.environ.get("METABASE_PORT") or PORTS["metabase"])
    if os.environ.get("SUITE_MATRIX_ENABLED") == "1":
        result["matrix-synapse"] = int(os.environ.get("SUITE_MATRIX_PORT") or PORTS["matrix_synapse"])
    return result


def tcp_listening(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def http_ok(url: str, timeout: float) -> bool:
    try:
        with urlopen(url, timeout=timeout) as response:
            return 200 <= int(response.status) < 500
    except (OSError, URLError):
        return False


def sample(host: str, matrix_host: str, timeout: float) -> dict[str, object]:
    ports = gate_ports()
    services: list[dict[str, object]] = []
    for service, port in ports.items():
        service_host = matrix_host if service == "matrix-synapse" else host
        listening = tcp_listening(service_host, port, timeout)
        row: dict[str, object] = {
            "service": service,
            "host": service_host,
            "port": port,
            "tcp_listening": listening,
        }
        if service == "read-api":
            url = f"http://{service_host}:{port}/api/health"
            row["health_url"] = url
            row["http_ok"] = http_ok(url, timeout)
        elif service == "switchboard":
            url = f"http://{service_host}:{port}/switchboard"
            row["health_url"] = url
            row["http_ok"] = http_ok(url, timeout)
        elif service == "metabase":
            url = f"http://{service_host}:{port}/api/health"
            row["health_url"] = url
            row["http_ok"] = http_ok(url, timeout)
        elif service == "matrix-synapse":
            url = f"http://{service_host}:{port}/health"
            row["health_url"] = url
            row["http_ok"] = http_ok(url, timeout)
        services.append(row)
    return {
        "schema_version": "suite-portchecker-v1",
        "sampled_at": datetime.now(UTC).isoformat(),
        "services": services,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Poll Suite service ports")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--matrix-host", default=os.environ.get("SUITE_MATRIX_HOST") or "100.81.48.106")
    parser.add_argument("--interval", type=float, default=15.0)
    parser.add_argument("--timeout", type=float, default=1.0)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    print(f"Suite portchecker writing samples to {args.output}", flush=True)
    while True:
        payload = sample(args.host, args.matrix_host, args.timeout)
        with args.output.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, sort_keys=True) + "\n")
        parts = []
        for row in payload["services"]:  # type: ignore[index]
            if row["service"] == "read-api":
                state = "up" if row["tcp_listening"] and row.get("http_ok") else "down"
            else:
                state = "up" if row["tcp_listening"] else "down"
            parts.append(f"{row['service']}:{state}")
        status = ", ".join(parts)
        print(f"{payload['sampled_at']} {status}", flush=True)
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
