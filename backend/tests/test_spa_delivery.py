from __future__ import annotations

import http.client
import socket
import threading
import time
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from backend.api_v2.spa import _safe_relative, attach_spa


def _request(port: int, method: str, path: str) -> tuple[int, bytes, dict[str, str]]:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(method, path)
        response = connection.getresponse()
        body = response.read()
        return int(response.status), body, {
            name.lower(): value for name, value in response.getheaders()
        }
    finally:
        connection.close()


def test_spa_path_confinement_rejects_encoded_and_plain_traversal() -> None:
    assert _safe_relative(b"/src/main.js", "/src/main.js") == "src/main.js"
    assert _safe_relative(b"/deep/suite/view", "/deep/suite/view") == "deep/suite/view"
    for raw, decoded in (
        (b"/../secret", "/../secret"),
        (b"/%2e%2e/secret", "/../secret"),
        (b"/%252e%252e/secret", "/%2e%2e/secret"),
        (b"/bad\\path", "/bad\\path"),
        (b"/bad//path", "/bad//path"),
    ):
        assert _safe_relative(raw, decoded) is None


def test_one_web_origin_serves_health_assets_spa_and_safe_errors(tmp_path: Path) -> None:
    frontend = tmp_path / "frontend"
    (frontend / "src").mkdir(parents=True)
    (frontend / "index.html").write_text("<!doctype html><title>Suite</title>", encoding="utf-8")
    (frontend / "src" / "main.js").write_text("export const suite = true;", encoding="utf-8")
    app = FastAPI()

    @app.get("/v2/probe")
    async def probe() -> dict[str, object]:
        return {"ok": True, "source": "same-process-api"}

    attach_spa(app, frontend)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = int(listener.getsockname()[1])
    server = uvicorn.Server(
        uvicorn.Config(app, log_level="error", lifespan="off", access_log=False)
    )
    thread = threading.Thread(
        target=server.run,
        kwargs={"sockets": [listener]},
        daemon=True,
    )
    thread.start()
    deadline = time.monotonic() + 5
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.01)
    assert server.started
    try:
        status, body, headers = _request(port, "GET", "/")
        assert status == 200 and b"<title>Suite</title>" in body
        assert headers["cache-control"] == "no-store"
        assert headers["x-content-type-options"] == "nosniff"

        status, body, _ = _request(port, "GET", "/v2/probe")
        assert status == 200 and b"same-process-api" in body
        status, body, _ = _request(port, "GET", "/healthz")
        assert status == 200 and b'"service":"suite-web"' in body
        status, body, headers = _request(port, "GET", "/src/main.js")
        assert status == 200 and b"suite = true" in body
        assert headers["cache-control"] == "public, max-age=60"
        status, body, _ = _request(port, "GET", "/deep/suite/view")
        assert status == 200 and b"<title>Suite</title>" in body

        status, body, _ = _request(port, "GET", "/missing.js")
        assert status == 404 and b"asset_not_found" in body
        status, body, _ = _request(port, "GET", "/v2/not-registered")
        assert status == 404 and b"route_not_found" in body
        status, body, _ = _request(port, "GET", "/%252e%252e/secret")
        assert status == 400 and b"unsafe_path" in body

        status, body, headers = _request(port, "HEAD", "/")
        assert status == 200 and body == b""
        assert int(headers["content-length"]) > 0
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        assert not thread.is_alive()
