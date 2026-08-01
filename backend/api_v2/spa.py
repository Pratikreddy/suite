"""Safe same-origin delivery for the modular Suite single-page application."""

from __future__ import annotations

import mimetypes
import re
import uuid
from pathlib import Path
from typing import Callable
from urllib.parse import unquote

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response


_BAD_PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")


def _headers(*, html: bool = False) -> dict[str, str]:
    return {
        "Cache-Control": "no-store" if html else "public, max-age=60",
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    }


def _error(status: int, code: str, message: str) -> JSONResponse:
    request_id = str(uuid.uuid4())
    return JSONResponse(
        status_code=status,
        content={
            "ok": False,
            "error": {"code": code, "message": message, "request_id": request_id},
            "request_id": request_id,
        },
        headers={"X-Request-ID": request_id, **_headers(html=True)},
    )


def _safe_relative(raw_path: bytes, decoded_path: str) -> str | None:
    """Return a confined POSIX relative path or ``None`` for an unsafe target."""

    raw = raw_path.decode("ascii", "surrogateescape")
    if len(raw) > 16_384 or _BAD_PERCENT.search(raw) or "\\" in raw or "\x00" in raw:
        return None
    decoded = decoded_path
    for _ in range(3):
        try:
            next_value = unquote(decoded, errors="strict")
        except UnicodeError:
            return None
        if next_value == decoded:
            break
        decoded = next_value
    if "\\" in decoded or "\x00" in decoded or "//" in decoded:
        return None
    parts = tuple(part for part in decoded.lstrip("/").split("/") if part)
    if any(part in {".", ".."} for part in parts):
        return None
    return "/".join(parts)


def attach_spa(
    app: FastAPI,
    root: Path,
    *,
    session_headers: Callable[[Request], tuple[tuple[str, str], ...]] | None = None,
) -> None:
    """Attach health/static/SPA fallback routes after the closed ``/v2`` API."""

    static_root = root.expanduser().resolve()
    index = static_root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"modular UI index is missing: {index}")

    @app.api_route("/healthz", methods=["GET", "HEAD"], include_in_schema=False)
    async def frontend_health(request: Request) -> Response:
        payload = b'{"status":"ok","service":"suite-web","source":"frontend/app"}'
        return Response(
            content=b"" if request.method == "HEAD" else payload,
            status_code=200,
            media_type="application/json",
            headers={**_headers(html=True), "Content-Length": str(len(payload))},
        )

    @app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
    @app.api_route("/{asset_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def static_or_spa(request: Request, asset_path: str = "") -> Response:
        raw_path = request.scope.get("raw_path", b"")
        raw_bytes = raw_path if isinstance(raw_path, bytes) else str(raw_path).encode("ascii", "ignore")
        relative = _safe_relative(raw_bytes, request.url.path)
        if relative is None:
            return _error(400, "unsafe_path", "request path is malformed or unsafe")
        if relative == "v2" or relative.startswith("v2/"):
            return _error(404, "route_not_found", "API route is not registered")

        candidate = (static_root / relative).resolve() if relative else index
        try:
            candidate.relative_to(static_root)
        except ValueError:
            return _error(403, "path_forbidden", "request path is outside the frontend root")
        if candidate.is_dir():
            candidate = candidate / "index.html"
        html_fallback = False
        if not candidate.is_file():
            if Path(relative).suffix:
                return _error(404, "asset_not_found", "frontend asset was not found")
            candidate = index
            html_fallback = True
        content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        response = FileResponse(
            candidate,
            media_type=content_type,
            headers=_headers(html=html_fallback or candidate == index),
        )
        if candidate == index and session_headers:
            for name, value in session_headers(request):
                response.headers.append(name, value)
        if request.method == "HEAD":
            response.body = b""
        return response
