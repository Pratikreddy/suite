from __future__ import annotations

import hashlib
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from backend.model_gate.contracts import (
    ModelGateRunRequest,
    ModelGateValidationError,
    SpendAuthorization,
    SpendAuthorizationError,
    WalletGate,
    sha256_json,
)
from backend.model_gate.providers import FakeProvider, ProviderResult
from backend.model_gate.schemas import FATHER_PROJECTION_SCHEMA_V1, validate_normalized_output
from backend.model_gate.service import _guard_provider


def request_body() -> dict[str, object]:
    packet = {"text": "bounded source"}
    prompt = "Return a safe Father projection."
    return {
        "request_idempotency_key": "unit-model-gate-0001",
        "source_palimpsest_id": "11111111-1111-5111-8111-111111111111",
        "gate_kind": "annotation",
        "output_slot": "summary.primary",
        "source_packet_ref": "packet:unit-1",
        "source_packet": packet,
        "source_packet_hash": sha256_json(packet),
        "provider": "fake",
        "model_id": "fake/suite-model",
        "prompt_version": "annotation-v1",
        "prompt_text": prompt,
        "prompt_hash": hashlib.sha256(prompt.encode()).hexdigest(),
        "output_schema_id": "suite.father_projection",
        "output_schema_version": 1,
        "output_schema": FATHER_PROJECTION_SCHEMA_V1,
        "output_schema_hash": sha256_json(FATHER_PROJECTION_SCHEMA_V1),
        "privacy_level": "internal",
        "provider_policy_version": "test-no-network-v1",
        "expected_max_cost_usd": "0",
        "metadata": {"surface": "unit"},
    }


def normalized_output() -> dict[str, object]:
    return {
        "title": "Bounded output",
        "summary": "Accepted summary only.",
        "body_text": "Full model output remains in the receipt.",
        "tags": ["model-gate"],
        "links": [],
        "metadata": {"detail": "child-only"},
        "annotation": {"claim": "child-only"},
    }


def test_exact_hashes_and_schema_validate() -> None:
    request = ModelGateRunRequest.from_mapping(request_body())
    output = validate_normalized_output(request, normalized_output())
    assert output.summary == "Accepted summary only."
    assert request.expected_max_cost_usd == Decimal("0.00000000")


def test_packet_prompt_and_schema_hash_mismatch_fail_closed() -> None:
    for field in ("source_packet_hash", "prompt_hash", "output_schema_hash"):
        body = request_body()
        body[field] = "0" * 64
        with pytest.raises(ModelGateValidationError, match="does not match"):
            ModelGateRunRequest.from_mapping(body)


def test_absolute_refs_and_unbounded_packet_are_rejected() -> None:
    body = request_body()
    body["source_packet_ref"] = "/Users/p/Desktop/private.json"
    with pytest.raises(ModelGateValidationError, match="not a path"):
        ModelGateRunRequest.from_mapping(body)

    body = request_body()
    body["source_packet"] = {"text": "x" * 70_000}
    body["source_packet_hash"] = sha256_json(body["source_packet"])
    with pytest.raises(ModelGateValidationError, match="65536"):
        ModelGateRunRequest.from_mapping(body)


def test_provider_total_is_preserved_not_recomputed() -> None:
    provider = FakeProvider(
        normalized_output(),
        tokens_input=10,
        tokens_output=5,
        tokens_total=22,
        token_details={"cached_tokens": 4, "reasoning_tokens": 3},
    )
    result: ProviderResult = provider.run(ModelGateRunRequest.from_mapping(request_body()))
    assert result.tokens_total == 22
    assert result.tokens_total != result.tokens_input + result.tokens_output


def test_normalized_schema_rejects_unknown_or_missing_fields() -> None:
    request = ModelGateRunRequest.from_mapping(request_body())
    malformed = normalized_output()
    malformed.pop("summary")
    malformed["raw_secret"] = "must never reach Father"
    with pytest.raises(ModelGateValidationError, match="keys mismatch"):
        validate_normalized_output(request, malformed)


def test_network_provider_is_disabled_even_with_valid_spend_gates_until_explicitly_enabled() -> None:
    body = request_body()
    body.update(
        provider="openrouter",
        model_id="deepseek/deepseek-v4",
        provider_policy_version="openrouter-only-v1",
        expected_max_cost_usd="0.01",
    )
    request = ModelGateRunRequest.from_mapping(body)

    class NetworkProvider:
        name = "openrouter"
        model_id = "deepseek/deepseek-v4"
        network = True
        paid = True

        def run(self, request: ModelGateRunRequest) -> ProviderResult:  # pragma: no cover
            raise AssertionError("network provider must not be called")

    now = datetime.now(UTC)
    authorization = SpendAuthorization(
        approved=True,
        authorization_ref="approval:test",
        provider="openrouter",
        model_id="deepseek/deepseek-v4",
        max_cost_usd=Decimal("0.02"),
        expires_at=now + timedelta(minutes=5),
    )
    wallet = WalletGate(
        allowed=True,
        wallet_ref="wallet:test",
        provider="openrouter",
        available_usd=Decimal("1"),
        per_call_limit_usd=Decimal("0.02"),
        checked_at=now,
    )
    with pytest.raises(SpendAuthorizationError, match="disabled by default"):
        _guard_provider(
            request,
            NetworkProvider(),
            authorization=authorization,
            wallet=wallet,
            allow_network=False,
        )
