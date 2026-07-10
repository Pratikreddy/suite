"""Safe HTTP error types and envelopes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class ApiError(Exception):
    status_code: int
    code: str
    message: str
    audit: bool = False
    severity: str = "warning"

    def __post_init__(self) -> None:
        super().__init__(self.message)


def success_envelope(data: Any, request_id: str) -> dict[str, Any]:
    return {"ok": True, "data": data, "request_id": request_id}


def error_envelope(code: str, message: str, request_id: str) -> dict[str, Any]:
    return {
        "ok": False,
        "error": {"code": code, "message": message, "request_id": request_id},
    }
