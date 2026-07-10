"""Small request context passed to isolated API v2 route handlers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

from fastapi import Request
from pydantic import BaseModel

from .config import ApiConfig
from .manifest import RouteSpec
from .security import PrincipalContext


@dataclass(frozen=True)
class RequestContext:
    request: Request
    request_id: str
    route: RouteSpec
    config: ApiConfig
    principal: PrincipalContext | None
    body: BaseModel | None
    body_mapping: Mapping[str, Any]

    def connection(self) -> Any:
        connection = self.config.connection_factory()
        timeout_ms = max(100, int(self.config.request_timeout_seconds * 1000))
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT set_config('statement_timeout', %s, false),
                           set_config('idle_in_transaction_session_timeout', %s, false)
                    """,
                    (f"{timeout_ms}ms", f"{max(1000, timeout_ms * 2)}ms"),
                )
            connection.commit()
        except Exception:
            connection.rollback()
            connection.close()
            raise
        return connection


@dataclass(frozen=True)
class HandlerResult:
    data: Any
    status_code: int = 200
    headers: tuple[tuple[str, str], ...] = field(default_factory=tuple)
