"""Validated job requests, deterministic identities, and retry policy."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any, Mapping
from uuid import UUID

from backend.db.ids import stable_uuid


JOB_SCHEMA_VERSION = "suite-job-v1"
EVENT_SCHEMA_VERSION = "suite-job-event-v1"
OUTBOX_SCHEMA_VERSION = "suite-job-outbox-v1"
DEFAULT_TOPIC = "suite.actions.events"
PRODUCTION_CONSUMER_GROUP = "suite-action-consumer"

_TYPE_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,119}$")
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{7,199}$")
_LOCK_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{7,239}$")
_WORKER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]{2,159}$")


class JobValidationError(ValueError):
    pass


def canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )


def sha256_payload(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def _integer(value: Any, name: str, minimum: int, maximum: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise JobValidationError(f"{name} must be an integer") from exc
    if number < minimum or number > maximum:
        raise JobValidationError(f"{name} must be between {minimum} and {maximum}")
    return number


def validate_worker_id(value: Any) -> str:
    worker_id = str(value or "").strip()
    if not _WORKER_RE.fullmatch(worker_id):
        raise JobValidationError(f"invalid worker_id: {value!r}")
    return worker_id


@dataclass(frozen=True)
class JobRequest:
    idempotency_key: str
    job_type: str
    lane: str
    lock_scope: str
    payload: dict[str, Any]
    priority: int = 100
    max_attempts: int = 3
    base_backoff_ms: int = 1000
    max_backoff_ms: int = 60000
    timeout_seconds: int = 300
    replay_of_job_id: str = ""

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "JobRequest":
        if not isinstance(value, Mapping):
            raise JobValidationError("job request must be an object")
        idempotency_key = str(value.get("idempotency_key") or "").strip()
        job_type = str(value.get("job_type") or "").strip().lower()
        lane = str(value.get("lane") or "").strip().lower()
        if not _KEY_RE.fullmatch(idempotency_key):
            raise JobValidationError("invalid idempotency_key")
        if not _TYPE_RE.fullmatch(job_type):
            raise JobValidationError("invalid job_type")
        if not _TYPE_RE.fullmatch(lane):
            raise JobValidationError("invalid lane")
        payload = value.get("payload", {})
        if not isinstance(payload, Mapping):
            raise JobValidationError("payload must be an object")
        normalized_payload = {str(key): item for key, item in payload.items()}
        lock_scope = str(value.get("lock_scope") or f"lane:{lane}:job:{job_type}").strip()
        if not _LOCK_RE.fullmatch(lock_scope):
            raise JobValidationError("invalid lock_scope")
        replay_value = str(value.get("replay_of_job_id") or "").strip()
        if replay_value:
            try:
                replay_value = str(UUID(replay_value))
            except ValueError as exc:
                raise JobValidationError("replay_of_job_id must be a UUID") from exc
        base_backoff = _integer(value.get("base_backoff_ms", 1000), "base_backoff_ms", 10, 3_600_000)
        max_backoff = _integer(value.get("max_backoff_ms", 60_000), "max_backoff_ms", 10, 86_400_000)
        if max_backoff < base_backoff:
            raise JobValidationError("max_backoff_ms cannot be less than base_backoff_ms")
        return cls(
            idempotency_key=idempotency_key,
            job_type=job_type,
            lane=lane,
            lock_scope=lock_scope,
            payload=normalized_payload,
            priority=_integer(value.get("priority", 100), "priority", 0, 1000),
            max_attempts=_integer(value.get("max_attempts", 3), "max_attempts", 1, 10),
            base_backoff_ms=base_backoff,
            max_backoff_ms=max_backoff,
            timeout_seconds=_integer(value.get("timeout_seconds", 300), "timeout_seconds", 1, 86_400),
            replay_of_job_id=replay_value,
        )

    @property
    def job_id(self) -> UUID:
        return stable_uuid("jobs.job", self.idempotency_key)

    def request_payload(self) -> dict[str, Any]:
        return {
            "schema_version": JOB_SCHEMA_VERSION,
            "idempotency_key": self.idempotency_key,
            "job_type": self.job_type,
            "lane": self.lane,
            "lock_scope": self.lock_scope,
            "payload": self.payload,
            "priority": self.priority,
            "max_attempts": self.max_attempts,
            "base_backoff_ms": self.base_backoff_ms,
            "max_backoff_ms": self.max_backoff_ms,
            "timeout_seconds": self.timeout_seconds,
            "replay_of_job_id": self.replay_of_job_id,
        }

    @property
    def request_hash(self) -> str:
        return sha256_payload(self.request_payload())


def job_event_id(job_id: UUID | str, sequence: int, event_type: str) -> UUID:
    if sequence < 1 or not _TYPE_RE.fullmatch(event_type):
        raise JobValidationError("invalid job event identity")
    return stable_uuid("jobs.event", UUID(str(job_id)), sequence, event_type)


def job_outbox_id(event_id: UUID | str) -> UUID:
    return stable_uuid("jobs.outbox", UUID(str(event_id)))


def job_attempt_id(job_id: UUID | str, attempt_number: int) -> UUID:
    if attempt_number < 1:
        raise JobValidationError("attempt_number must be positive")
    return stable_uuid("jobs.attempt", UUID(str(job_id)), attempt_number)


def job_lease_token(job_id: UUID | str, attempt_number: int, worker_id: str) -> UUID:
    return stable_uuid(
        "jobs.lease",
        UUID(str(job_id)),
        attempt_number,
        validate_worker_id(worker_id),
    )


def retry_backoff_ms(job_id: UUID | str, attempt_number: int, base_ms: int, maximum_ms: int) -> int:
    """Deterministic exponential backoff without random process-local state."""

    if attempt_number < 1:
        raise JobValidationError("attempt_number must be positive")
    base = _integer(base_ms, "base_ms", 10, 3_600_000)
    maximum = _integer(maximum_ms, "maximum_ms", base, 86_400_000)
    exponential = min(maximum, base * (2 ** max(0, attempt_number - 1)))
    jitter_range = max(1, exponential // 10)
    digest = hashlib.sha256(f"{job_id}:{attempt_number}".encode()).digest()
    jitter = int.from_bytes(digest[:4], "big") % jitter_range
    return min(maximum, exponential + jitter)


def replay_idempotency_key(original_job_id: UUID | str, replay_key: str) -> str:
    key = str(replay_key or "").strip()
    if not _KEY_RE.fullmatch(key):
        raise JobValidationError("invalid replay key")
    digest = hashlib.sha256(f"{original_job_id}:{key}".encode()).hexdigest()[:24]
    return f"replay:{UUID(str(original_job_id)).hex}:{digest}"
