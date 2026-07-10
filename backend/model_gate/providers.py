"""Provider boundary with a deterministic no-network fake.

No paid/network implementation is included here.  A future adapter must be
injected explicitly and will still pass the service's spend, wallet, provider,
and network gates before ``run`` can be called.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Mapping, Protocol

from backend.db.ids import stable_uuid

from .contracts import (
    MAX_OUTPUT_BYTES,
    ModelGateRunRequest,
    ModelGateValidationError,
    SpendAuthorizationError,
    canonical_size,
    require_decimal,
    require_json_object,
    require_reference,
    require_text,
    require_timestamp,
)


@dataclass(frozen=True)
class ProviderPolicyAdapter:
    """Deliberately enabled runtime policy for one API provider."""

    name: str
    policy_prefix: str
    network: bool
    paid: bool
    test_only: bool = False

    def validate_request(self, request: ModelGateRunRequest) -> None:
        if not request.provider_policy_version.startswith(self.policy_prefix):
            raise SpendAuthorizationError(
                f"{self.name} call lacks the active provider policy version"
            )

    def validate_provider(self, request: ModelGateRunRequest, provider: "ModelProvider") -> None:
        if provider.name != self.name or provider.model_id != request.model_id:
            raise ModelGateValidationError(
                "injected provider identity does not match the run request"
            )
        if provider.network != self.network or provider.paid != self.paid:
            raise SpendAuthorizationError(
                f"{self.name} provider runtime flags do not match its enabled adapter"
            )
        self.validate_request(request)


ENABLED_PROVIDER_POLICIES: Mapping[str, ProviderPolicyAdapter] = {
    "fake": ProviderPolicyAdapter(
        name="fake",
        policy_prefix="test-no-network-v1",
        network=False,
        paid=False,
        test_only=True,
    ),
    "openrouter": ProviderPolicyAdapter(
        name="openrouter",
        policy_prefix="openrouter-only-",
        network=True,
        paid=True,
    ),
}


def provider_policy(provider_name: str) -> ProviderPolicyAdapter:
    try:
        return ENABLED_PROVIDER_POLICIES[provider_name]
    except KeyError as exc:
        raise SpendAuthorizationError(
            f"model provider adapter is not deliberately enabled: {provider_name}"
        ) from exc


@dataclass(frozen=True)
class ProviderResult:
    provider_request_id: str
    raw_output_ref: str
    raw_output: Mapping[str, Any]
    normalized_output_ref: str
    normalized_output: Mapping[str, Any]
    tokens_input: int
    tokens_output: int
    tokens_total: int
    token_details: Mapping[str, Any]
    cost_usd: Decimal
    latency_ms: int
    started_at: datetime
    completed_at: datetime

    def __post_init__(self) -> None:
        require_text(self.provider_request_id, "provider_request_id", limit=500)
        require_reference(self.raw_output_ref, "raw_output_ref")
        require_reference(self.normalized_output_ref, "normalized_output_ref")
        require_json_object(self.raw_output, "raw_output", limit=MAX_OUTPUT_BYTES)
        require_json_object(
            self.normalized_output,
            "normalized_output",
            limit=MAX_OUTPUT_BYTES,
        )
        for name in ("tokens_input", "tokens_output", "tokens_total", "latency_ms"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ModelGateValidationError(f"{name} must be a non-negative integer")
        # tokens_total is provider-authoritative.  Components are preserved as
        # details and deliberately are not added or substituted here.
        require_json_object(self.token_details, "token_details", limit=32_768)
        require_decimal(self.cost_usd, "cost_usd")
        started = require_timestamp(self.started_at, "started_at")
        completed = require_timestamp(self.completed_at, "completed_at")
        if completed < started:
            raise ModelGateValidationError("completed_at cannot be earlier than started_at")


class ProviderCallFailure(RuntimeError):
    """Provider failed after the run was authorized; enough detail is retained for a receipt."""

    def __init__(
        self,
        reason: str,
        *,
        failure_class: str = "provider",
        provider_request_id: str = "unavailable",
        raw_output_ref: str = "provider-error:unavailable",
        raw_output: Mapping[str, Any] | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
        latency_ms: int = 0,
    ) -> None:
        super().__init__(require_text(reason, "provider failure reason", limit=4000))
        self.failure_class = require_text(failure_class, "failure_class", limit=40).lower()
        self.provider_request_id = require_text(
            provider_request_id,
            "provider_request_id",
            limit=500,
        )
        self.raw_output_ref = require_reference(raw_output_ref, "raw_output_ref")
        self.raw_output = require_json_object(
            raw_output or {"error": reason},
            "failure raw_output",
            limit=MAX_OUTPUT_BYTES,
        )
        self.started_at = require_timestamp(started_at or datetime.now(UTC), "started_at")
        self.completed_at = require_timestamp(
            completed_at or self.started_at,
            "completed_at",
        )
        if not isinstance(latency_ms, int) or isinstance(latency_ms, bool) or latency_ms < 0:
            raise ModelGateValidationError("provider failure latency_ms must be non-negative")
        self.latency_ms = latency_ms


class ModelProvider(Protocol):
    name: str
    model_id: str
    network: bool
    paid: bool

    def run(self, request: ModelGateRunRequest) -> ProviderResult:
        """Return one bounded result or raise ``ProviderCallFailure``."""


@dataclass
class FakeProvider:
    """Deterministic test provider; never opens a socket and never costs money."""

    normalized_output: Mapping[str, Any]
    model_id: str = "fake/suite-model"
    raw_output: Mapping[str, Any] | None = None
    tokens_input: int = 11
    tokens_output: int = 7
    tokens_total: int = 23
    token_details: Mapping[str, Any] = field(
        default_factory=lambda: {"cached_tokens": 5, "reasoning_tokens": 2}
    )
    cost_usd: Decimal = Decimal("0")
    fail_reason: str = ""
    name: str = field(default="fake", init=False)
    network: bool = field(default=False, init=False)
    paid: bool = field(default=False, init=False)
    call_count: int = field(default=0, init=False)

    def run(self, request: ModelGateRunRequest) -> ProviderResult:
        self.call_count += 1
        started = datetime(2026, 7, 10, 0, 0, 0, tzinfo=UTC) + timedelta(
            milliseconds=self.call_count
        )
        provider_request_id = f"fake:{stable_uuid('model.fake.request', request.request_hash)}"
        if self.fail_reason:
            raise ProviderCallFailure(
                self.fail_reason,
                provider_request_id=provider_request_id,
                raw_output_ref=f"fake-error:{provider_request_id}",
                raw_output={"error": self.fail_reason},
                started_at=started,
                completed_at=started + timedelta(milliseconds=3),
                latency_ms=3,
            )
        normalized = require_json_object(
            self.normalized_output,
            "fake normalized_output",
            limit=MAX_OUTPUT_BYTES,
        )
        raw = require_json_object(
            self.raw_output or {"result": normalized},
            "fake raw_output",
            limit=MAX_OUTPUT_BYTES,
        )
        if canonical_size(raw) > MAX_OUTPUT_BYTES:
            raise ModelGateValidationError("fake raw output exceeds bound")
        return ProviderResult(
            provider_request_id=provider_request_id,
            raw_output_ref=f"fake-raw:{provider_request_id}",
            raw_output=raw,
            normalized_output_ref=f"fake-normalized:{provider_request_id}",
            normalized_output=normalized,
            tokens_input=self.tokens_input,
            tokens_output=self.tokens_output,
            tokens_total=self.tokens_total,
            token_details=dict(self.token_details),
            cost_usd=self.cost_usd,
            latency_ms=5,
            started_at=started,
            completed_at=started + timedelta(milliseconds=5),
        )
