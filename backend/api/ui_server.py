#!/usr/bin/env python3
from __future__ import annotations

import argparse
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import PORTS  # noqa: E402

HTML = ROOT / "frontend" / "suite.html"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        if self.path in {"/", "/palimpsest-fast"} or self.path.startswith(("/?", "/palimpsest-fast?")):
            self._html()
            return
        self.send_response(302)
        self.send_header("Location", "/")
        self.end_headers()

    def _html(self) -> None:
        if not HTML.exists():
            self.send_error(404, "Palimpsest fast HTML is missing")
            return
        body = HTML.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve Palimpsest fast HTML UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=PORTS["palimpsest_ui"])
    args = parser.parse_args()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"Palimpsest fast UI on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
