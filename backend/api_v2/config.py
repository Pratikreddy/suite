"""Explicit API v2 runtime configuration; no permissive defaults."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Any, Mapping


@dataclass(frozen=True)
class ApiConfig:
    connection_factory: Callable[[], Any]
    allowed_origins: tuple[str, ...]
    request_body_limit: int = 1_048_576
    request_timeout_seconds: float = 15.0
    read_rate_limit: int = 120
    write_rate_limit: int = 30
    rate_window_seconds: int = 60
    session_ttl_seconds: int = 3600
    idempotency_ttl_seconds: int = 86_400
    # Rotated when the private owner-session contract gained explicit review
    # and spend scopes. Old append-only sessions remain valid evidence but are
    # never silently upgraded.
    cookie_name: str = "suite_session_v2"
    server_version: str = "suite-api-v2-1"
    extensions: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not callable(self.connection_factory):
            raise ValueError("connection_factory is required")
        if not self.allowed_origins:
            raise ValueError("at least one exact allowed origin is required")
        for origin in self.allowed_origins:
            if origin == "*" or not origin.startswith(("http://", "https://")):
                raise ValueError("allowed_origins must contain exact http(s) origins, never '*'")
            if origin.endswith("/"):
                raise ValueError("allowed origins cannot end with a slash")
        if not 1024 <= self.request_body_limit <= 10_485_760:
            raise ValueError("request_body_limit is outside the safe range")
        if not 0.1 <= self.request_timeout_seconds <= 120:
            raise ValueError("request timeout is outside the safe range")
        if min(self.read_rate_limit, self.write_rate_limit, self.rate_window_seconds) < 1:
            raise ValueError("rate limits must be positive")
