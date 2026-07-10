"""Shared conversion from framework-neutral domain APIs to HTTP v2 results."""

from __future__ import annotations

from typing import Any, Mapping

from ..context import HandlerResult
from ..errors import ApiError


def domain_result(status: int, payload: Mapping[str, Any]) -> HandlerResult:
    if status >= 400 or payload.get("ok") is False:
        code = str(payload.get("error") or "domain_request_failed")
        if not code.replace("_", "").replace("-", "").isalnum():
            code = "domain_request_failed"
        safe_messages = {
            400: "request failed domain validation",
            403: "operation is not authorized",
            404: "requested resource was not found",
            409: "operation conflicts with current state",
            503: "domain service is unavailable",
        }
        raise ApiError(status, code, safe_messages.get(status, "operation failed"), audit=True)
    data: dict[str, Any] = {str(key): value for key, value in payload.items() if key != "ok"}
    return HandlerResult(data=data, status_code=status)
