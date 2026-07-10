"""Strict, bounded contracts for model-gate requests and review transitions."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath
from typing import Any, Literal, Mapping, Sequence
from urllib.parse import urlparse


PrivacyLevel = Literal["private", "internal", "public_safe"]
ReviewState = Literal[
    "accepted",
    "rejected",
    "semantic_duplicate",
    "stale",
]

PRIVACY_RANK = {"private": 0, "internal": 1, "public_safe": 2}
MAX_SOURCE_PACKET_BYTES = 65_536
MAX_PROMPT_BYTES = 65_536
MAX_SCHEMA_BYTES = 32_768
MAX_OUTPUT_BYTES = 262_144

_NAME_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,79}$")
_SLOT_RE = re.compile(r"^[a-z][a-z0-9_.:/-]{1,159}$")
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{7,199}$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_MODEL_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9][A-Za-z0-9._:/-]{1,199}$")
_ACTOR_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:@/-]{0,159}$")


class ModelGateValidationError(ValueError):
    """A caller supplied an unsafe, incomplete, or inconsistent gate value."""


class SpendAuthorizationError(ModelGateValidationError):
    """A provider call was attempted without all explicit cost/network gates."""


class ModelGateConflictError(RuntimeError):
    """Idempotency, version, duplicate, or review state conflicts."""


class ModelGateDatabaseError(RuntimeError):
    """PostgreSQL could not safely complete a model-gate operation."""


def _canonical(value: Any) -> Any:
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise TypeError("canonical datetime must be timezone-aware")
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, Decimal):
        return format(value, "f")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _canonical(value[key]) for key in sorted(value, key=str)}
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_canonical(item) for item in value]
    raise TypeError(f"unsupported canonical value: {type(value).__name__}")


def canonical_json(value: Any) -> str:
    return json.dumps(
        _canonical(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def canonical_size(value: Any) -> int:
    return len(canonical_json(value).encode("utf-8"))


def require_text(value: Any, name: str, *, limit: int = 500) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ModelGateValidationError(f"{name} must be a non-empty string")
    text = value.strip()
    if "\x00" in text or len(text) > limit:
        raise ModelGateValidationError(f"{name} is unsafe or exceeds {limit} characters")
    return text


def require_name(value: Any, name: str) -> str:
    text = require_text(value, name, limit=80).lower()
    if not _NAME_RE.fullmatch(text):
        raise ModelGateValidationError(f"{name} has an invalid stable name")
    return text


def require_slot(value: Any, name: str) -> str:
    text = require_text(value, name, limit=160).lower()
    if not _SLOT_RE.fullmatch(text):
        raise ModelGateValidationError(f"{name} has an invalid stable slot")
    return text


def require_key(value: Any, name: str) -> str:
    text = require_text(value, name, limit=200)
    if not _KEY_RE.fullmatch(text):
        raise ModelGateValidationError(
            f"{name} must use 8-200 letters, digits, dot, underscore, colon, slash, or dash"
        )
    return text


def require_sha(value: Any, name: str) -> str:
    text = require_text(value, name, limit=64).lower()
    if not _SHA_RE.fullmatch(text):
        raise ModelGateValidationError(f"{name} must be lowercase SHA-256")
    return text


def require_uuid(value: Any, name: str) -> uuid.UUID:
    try:
        parsed = uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ModelGateValidationError(f"{name} must be a UUID") from exc
    if parsed.int == 0:
        raise ModelGateValidationError(f"{name} cannot be zero")
    return parsed


def require_timestamp(value: Any, name: str) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError as exc:
            raise ModelGateValidationError(f"{name} must be ISO-8601") from exc
    else:
        raise ModelGateValidationError(f"{name} must be ISO-8601")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ModelGateValidationError(f"{name} must include a timezone")
    return parsed.astimezone(UTC)


def require_decimal(value: Any, name: str) -> Decimal:
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ModelGateValidationError(f"{name} must be decimal money") from exc
    if not parsed.is_finite() or parsed < 0:
        raise ModelGateValidationError(f"{name} must be finite and non-negative")
    return parsed.quantize(Decimal("0.00000001"))


def require_json_object(value: Any, name: str, *, limit: int) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ModelGateValidationError(f"{name} must be a JSON object")
    result = dict(value)
    try:
        size = canonical_size(result)
    except (TypeError, ValueError) as exc:
        raise ModelGateValidationError(f"{name} contains non-JSON values") from exc
    if size > limit:
        raise ModelGateValidationError(f"{name} exceeds {limit} canonical UTF-8 bytes")
    return result


def require_reference(value: Any, name: str) -> str:
    reference = require_text(value, name, limit=1000)
    lowered = reference.lower()
    if reference.startswith(("/", "~")) or lowered.startswith("file:") or "\\" in reference:
        raise ModelGateValidationError(f"{name} must be a logical/private-store reference, not a path")
    parsed = urlparse(reference)
    if not parsed.scheme and "/" in reference:
        relative = PurePosixPath(reference)
        if any(part in {"", ".", ".."} for part in relative.parts):
            raise ModelGateValidationError(f"{name} is not a safe relative reference")
    return reference


@dataclass(frozen=True)
class ModelGateRunRequest:
    request_idempotency_key: str
    source_palimpsest_id: uuid.UUID
    gate_kind: str
    output_slot: str
    source_packet_ref: str
    source_packet: Mapping[str, Any]
    source_packet_hash: str
    provider: str
    model_id: str
    prompt_version: str
    prompt_text: str
    prompt_hash: str
    output_schema_id: str
    output_schema_version: int
    output_schema: Mapping[str, Any]
    output_schema_hash: str
    privacy_level: PrivacyLevel
    provider_policy_version: str
    expected_max_cost_usd: Decimal = Decimal("0")
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, body: Mapping[str, Any]) -> "ModelGateRunRequest":
        if not isinstance(body, Mapping):
            raise ModelGateValidationError("model-gate run body must be an object")
        packet = require_json_object(
            body.get("source_packet"),
            "source_packet",
            limit=MAX_SOURCE_PACKET_BYTES,
        )
        packet_hash = require_sha(body.get("source_packet_hash"), "source_packet_hash")
        if sha256_json(packet) != packet_hash:
            raise ModelGateValidationError("source_packet_hash does not match the exact bounded packet")
        prompt = require_text(body.get("prompt_text"), "prompt_text", limit=MAX_PROMPT_BYTES)
        if len(prompt.encode("utf-8")) > MAX_PROMPT_BYTES:
            raise ModelGateValidationError(f"prompt_text exceeds {MAX_PROMPT_BYTES} UTF-8 bytes")
        prompt_hash = require_sha(body.get("prompt_hash"), "prompt_hash")
        if hashlib.sha256(prompt.encode("utf-8")).hexdigest() != prompt_hash:
            raise ModelGateValidationError("prompt_hash does not match prompt_text")
        schema = require_json_object(
            body.get("output_schema"),
            "output_schema",
            limit=MAX_SCHEMA_BYTES,
        )
        schema_hash = require_sha(body.get("output_schema_hash"), "output_schema_hash")
        if sha256_json(schema) != schema_hash:
            raise ModelGateValidationError("output_schema_hash does not match output_schema")
        model_id = require_text(body.get("model_id"), "model_id", limit=240)
        if not _MODEL_RE.fullmatch(model_id):
            raise ModelGateValidationError("model_id must be a full provider/model identifier")
        provider = require_name(body.get("provider"), "provider")
        if model_id.split("/", 1)[0].lower() != provider and provider != "openrouter":
            raise ModelGateValidationError("model_id provider prefix does not match provider")
        schema_version = body.get("output_schema_version")
        if not isinstance(schema_version, int) or isinstance(schema_version, bool) or schema_version < 1:
            raise ModelGateValidationError("output_schema_version must be a positive integer")
        privacy = require_text(body.get("privacy_level"), "privacy_level", limit=20).lower()
        if privacy not in PRIVACY_RANK:
            raise ModelGateValidationError(f"invalid privacy_level: {privacy}")
        metadata = require_json_object(body.get("metadata", {}), "metadata", limit=32_768)
        return cls(
            request_idempotency_key=require_key(
                body.get("request_idempotency_key"),
                "request_idempotency_key",
            ),
            source_palimpsest_id=require_uuid(
                body.get("source_palimpsest_id"),
                "source_palimpsest_id",
            ),
            gate_kind=require_name(body.get("gate_kind"), "gate_kind"),
            output_slot=require_slot(body.get("output_slot"), "output_slot"),
            source_packet_ref=require_reference(body.get("source_packet_ref"), "source_packet_ref"),
            source_packet=packet,
            source_packet_hash=packet_hash,
            provider=provider,
            model_id=model_id,
            prompt_version=require_slot(body.get("prompt_version"), "prompt_version"),
            prompt_text=prompt,
            prompt_hash=prompt_hash,
            output_schema_id=require_name(body.get("output_schema_id"), "output_schema_id"),
            output_schema_version=schema_version,
            output_schema=schema,
            output_schema_hash=schema_hash,
            privacy_level=privacy,  # type: ignore[arg-type]
            provider_policy_version=require_slot(
                body.get("provider_policy_version"),
                "provider_policy_version",
            ),
            expected_max_cost_usd=require_decimal(
                body.get("expected_max_cost_usd", "0"),
                "expected_max_cost_usd",
            ),
            metadata=metadata,
        )

    def durable_request_payload(self) -> dict[str, Any]:
        return {
            "contract_version": 1,
            "request_idempotency_key": self.request_idempotency_key,
            "source_palimpsest_id": self.source_palimpsest_id,
            "gate_kind": self.gate_kind,
            "output_slot": self.output_slot,
            "source_packet_ref": self.source_packet_ref,
            "source_packet_hash": self.source_packet_hash,
            "provider": self.provider,
            "model_id": self.model_id,
            "prompt_version": self.prompt_version,
            "prompt_hash": self.prompt_hash,
            "output_schema_id": self.output_schema_id,
            "output_schema_version": self.output_schema_version,
            "output_schema_hash": self.output_schema_hash,
            "privacy_level": self.privacy_level,
            "provider_policy_version": self.provider_policy_version,
            "expected_max_cost_usd": self.expected_max_cost_usd,
            "metadata": self.metadata,
        }

    @property
    def request_hash(self) -> str:
        return sha256_json(self.durable_request_payload())


@dataclass(frozen=True)
class SpendAuthorization:
    approved: bool = False
    authorization_ref: str = ""
    provider: str = ""
    model_id: str = ""
    max_cost_usd: Decimal = Decimal("0")
    expires_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.approved:
            require_reference(self.authorization_ref, "authorization_ref")
            require_name(self.provider, "authorization provider")
            if not _MODEL_RE.fullmatch(self.model_id):
                raise ModelGateValidationError("authorization model_id is invalid")
            require_decimal(self.max_cost_usd, "authorization max_cost_usd")
            if self.expires_at is None:
                raise ModelGateValidationError("approved authorization requires expires_at")
            require_timestamp(self.expires_at, "authorization expires_at")


@dataclass(frozen=True)
class WalletGate:
    allowed: bool = False
    wallet_ref: str = ""
    provider: str = ""
    available_usd: Decimal = Decimal("0")
    per_call_limit_usd: Decimal = Decimal("0")
    checked_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.allowed:
            require_reference(self.wallet_ref, "wallet_ref")
            require_name(self.provider, "wallet provider")
            require_decimal(self.available_usd, "available_usd")
            require_decimal(self.per_call_limit_usd, "per_call_limit_usd")
            if self.checked_at is None:
                raise ModelGateValidationError("allowed wallet gate requires checked_at")
            require_timestamp(self.checked_at, "wallet checked_at")


@dataclass(frozen=True)
class ReviewRequest:
    receipt_id: uuid.UUID
    review_idempotency_key: str
    to_state: ReviewState
    reviewer: str
    reason: str
    trust_state: str
    duplicate_of_receipt_id: uuid.UUID | None = None
    observed_source_packet_hash: str = ""
    observed_source_packet_ref: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_mapping(cls, body: Mapping[str, Any]) -> "ReviewRequest":
        if not isinstance(body, Mapping):
            raise ModelGateValidationError("review body must be an object")
        state = require_text(body.get("to_state"), "to_state", limit=40).lower()
        if state not in {"accepted", "rejected", "semantic_duplicate", "stale"}:
            raise ModelGateValidationError(f"unsupported review state: {state}")
        reviewer = require_text(body.get("reviewer"), "reviewer", limit=160)
        if not _ACTOR_RE.fullmatch(reviewer):
            raise ModelGateValidationError("reviewer contains unsupported characters")
        duplicate = body.get("duplicate_of_receipt_id")
        observed_hash = str(body.get("observed_source_packet_hash") or "").strip().lower()
        observed_ref = str(body.get("observed_source_packet_ref") or "").strip()
        if state == "semantic_duplicate" and not duplicate:
            raise ModelGateValidationError("semantic_duplicate requires duplicate_of_receipt_id")
        if state == "stale":
            require_sha(observed_hash, "observed_source_packet_hash")
            require_reference(observed_ref, "observed_source_packet_ref")
        metadata = require_json_object(body.get("metadata", {}), "review metadata", limit=32_768)
        trust_state = require_name(body.get("trust_state"), "trust_state")
        expected_trust = {
            "accepted": "accepted",
            "rejected": "rejected",
            "semantic_duplicate": "reviewed",
            "stale": "stale",
        }[state]
        if trust_state != expected_trust:
            raise ModelGateValidationError(
                f"review state {state} requires trust_state {expected_trust}"
            )
        return cls(
            receipt_id=require_uuid(body.get("receipt_id"), "receipt_id"),
            review_idempotency_key=require_key(
                body.get("review_idempotency_key"),
                "review_idempotency_key",
            ),
            to_state=state,  # type: ignore[arg-type]
            reviewer=reviewer,
            reason=require_text(body.get("reason"), "reason", limit=4000),
            trust_state=trust_state,
            duplicate_of_receipt_id=(
                require_uuid(duplicate, "duplicate_of_receipt_id") if duplicate else None
            ),
            observed_source_packet_hash=observed_hash,
            observed_source_packet_ref=observed_ref,
            metadata=metadata,
        )

    def durable_payload(self) -> dict[str, Any]:
        return {
            "contract_version": 1,
            "receipt_id": self.receipt_id,
            "to_state": self.to_state,
            "reviewer": self.reviewer,
            "reason": self.reason,
            "trust_state": self.trust_state,
            "duplicate_of_receipt_id": self.duplicate_of_receipt_id,
            "observed_source_packet_hash": self.observed_source_packet_hash or None,
            "observed_source_packet_ref": self.observed_source_packet_ref or None,
            "metadata": self.metadata,
        }

    @property
    def request_hash(self) -> str:
        return sha256_json(self.durable_payload())
