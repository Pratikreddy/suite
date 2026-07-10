"""Bounded providers that never persist cursors or secrets outside PostgreSQL."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from backend.projection.contracts import sha256_json

from .contracts import CollectorBatch, CollectorContractError, ProviderError, bounded_limit


class FixtureProvider:
    """Deterministic bounded provider for tests and explicit in-process sources."""

    def __init__(
        self,
        records: Sequence[Mapping[str, Any]],
        *,
        provider_name: str = "fixture",
        configuration_key: str = "fixture:default",
        configured: bool = True,
        failure: str = "",
    ) -> None:
        self._records = tuple(dict(row) for row in records)
        self.provider_name = provider_name
        self.configuration_key = configuration_key
        self.configured = configured
        self.failure = failure
        self.configuration_fingerprint = sha256_json(
            {
                "provider": provider_name,
                "configuration_key": configuration_key,
                "contract_version": 1,
            }
        )
        self.calls = 0

    def collect(self, cursor: Mapping[str, Any], limit: int) -> CollectorBatch:
        self.calls += 1
        bounded_limit(limit)
        if not self.configured:
            raise ProviderError("provider is unconfigured")
        if self.failure:
            raise ProviderError(self.failure)
        offset_raw = cursor.get("offset", 0)
        if not isinstance(offset_raw, int) or isinstance(offset_raw, bool) or offset_raw < 0:
            raise CollectorContractError("checkpoint offset must be a non-negative integer")
        if offset_raw > len(self._records):
            raise ProviderError(
                "checkpoint offset exceeds source length; source rewind requires explicit repair"
            )
        offset = offset_raw
        selected = self._records[offset : offset + limit]
        next_offset = offset + len(selected)
        return CollectorBatch(
            records=selected,
            next_cursor={"offset": next_offset},
            provider_metadata={"bounded": True, "available": len(self._records)},
        )


class FakeProvider(FixtureProvider):
    """Credential-lane test double with the same provider contract as external APIs."""

    def __init__(
        self,
        records: Sequence[Mapping[str, Any]],
        *,
        provider_name: str,
        configuration_key: str,
        failure: str = "",
    ) -> None:
        super().__init__(
            records,
            provider_name=provider_name,
            configuration_key=configuration_key,
            configured=True,
            failure=failure,
        )


class UnconfiguredProvider(FixtureProvider):
    def __init__(self, *, provider_name: str, configuration_key: str) -> None:
        super().__init__(
            (),
            provider_name=provider_name,
            configuration_key=configuration_key,
            configured=False,
        )


class LocalJsonProvider:
    """Read one bounded JSON/JSONL source without writing a file cursor."""

    def __init__(
        self,
        path: Path,
        *,
        provider_name: str,
        configuration_key: str,
    ) -> None:
        self._path = path.expanduser()
        self.provider_name = provider_name
        self.configuration_key = configuration_key
        self.configured = self._path.is_file()
        self.configuration_fingerprint = sha256_json(
            {
                "provider": provider_name,
                "configuration_key": configuration_key,
                "format": "jsonl" if self._path.suffix.lower() == ".jsonl" else "json",
                "contract_version": 1,
            }
        )

    def _rows(self) -> tuple[Mapping[str, Any], ...]:
        try:
            text = self._path.read_text(encoding="utf-8")
        except OSError as exc:
            raise ProviderError(f"local source read failed: {exc.strerror or type(exc).__name__}") from exc
        try:
            if self._path.suffix.lower() == ".jsonl":
                rows = [json.loads(line) for line in text.splitlines() if line.strip()]
            else:
                payload = json.loads(text)
                rows = payload if isinstance(payload, list) else payload.get("records", [])
        except (json.JSONDecodeError, AttributeError) as exc:
            raise ProviderError("local source is not valid JSON/JSONL") from exc
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ProviderError("local source records must be objects")
        return tuple(rows)

    def collect(self, cursor: Mapping[str, Any], limit: int) -> CollectorBatch:
        if not self.configured:
            raise ProviderError("local source is unconfigured")
        records = self._rows()
        return FixtureProvider(
            records,
            provider_name=self.provider_name,
            configuration_key=self.configuration_key,
        ).collect(cursor, limit)
