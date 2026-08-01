from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from backend.agentops.api import write_api_payload as write_agentops
from backend.db.connection import connect
from backend.db.migrate import apply_migrations, verify_database
from backend.db.scratch import temporary_scratch_database
from backend.model_gate.api import (
    review_api_payload,
    run_api_payload,
    status_api_payload,
    validate_api_payload,
)
from backend.model_gate.contracts import sha256_json
from backend.model_gate.providers import FakeProvider
from backend.model_gate.schemas import FATHER_PROJECTION_SCHEMA_V1
from backend.model_gate.service import _child_identity, _father_projection
from backend.model_gate.schemas import validate_normalized_output
from backend.model_gate.contracts import ModelGateRunRequest
from backend.projection import project_child


pytestmark = pytest.mark.skipif(
    not os.environ.get("SUITE_TEST_ADMIN_DSN"),
    reason="SUITE_TEST_ADMIN_DSN is required for model-gate scratch tests",
)


def agentops_source() -> dict[str, object]:
    return {
        "logical_key": "suite.model-gate.source",
        "idempotency_key": "model-gate-source-0001",
        "entry_type": "instruction",
        "title": "Model gate source",
        "content_markdown": "This exact source Father is the bounded model input origin.",
        "instructions_markdown": "Model output is not truth until accepted.",
        "status": "active",
        "owner_id": "suite-manager",
        "privacy_level": "internal",
        "effective_at": "2026-07-10T00:00:00Z",
        "proofs": [],
        "relationships": [],
        "tags": ["model-gate"],
        "metadata": {"test": True},
    }


def output(summary: str = "Accepted compact summary.", *, secret: str = "RAW-CANDIDATE-SECRET") -> dict[str, object]:
    return {
        "title": "Model-gated result",
        "summary": summary,
        "body_text": f"{secret}: full body remains admin-only.",
        "tags": ["enrichment"],
        "links": [{"kind": "model-detail", "value": secret}],
        "metadata": {"private_model_detail": secret},
        "annotation": {"private_claim": secret},
    }


def run_body(
    source_id: str,
    *,
    idempotency: str = "model-run-0001",
    packet_text: str = "source packet v1",
    privacy: str = "internal",
) -> dict[str, object]:
    packet = {"source_palimpsest_id": source_id, "text": packet_text}
    prompt = "Return the allowlisted Suite Father projection."
    return {
        "request_idempotency_key": idempotency,
        "source_palimpsest_id": source_id,
        "gate_kind": "annotation",
        "output_slot": "summary.primary",
        "source_packet_ref": f"packet:{idempotency}",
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
        "privacy_level": privacy,
        "provider_policy_version": "test-no-network-v1",
        "expected_max_cost_usd": "0",
        "metadata": {"test": "scratch"},
    }


def review_body(receipt_id: str, key: str, state: str, **extra: object) -> dict[str, object]:
    trust = {
        "accepted": "accepted",
        "rejected": "rejected",
        "semantic_duplicate": "reviewed",
        "stale": "stale",
    }[state]
    body: dict[str, object] = {
        "receipt_id": receipt_id,
        "review_idempotency_key": key,
        "to_state": state,
        "reviewer": "suite-reviewer",
        "reason": f"scratch review: {state}",
        "trust_state": trust,
        "metadata": {"test": True},
    }
    body.update(extra)
    return body


def test_full_fake_provider_lifecycle_and_database_gate(tmp_path: Path) -> None:
    admin_dsn = os.environ["SUITE_TEST_ADMIN_DSN"]
    with temporary_scratch_database(admin_dsn) as (_, dsn):
        applied = apply_migrations(dsn)
        assert applied["current_version"] >= 5
        assert verify_database(dsn)["status"] == "ok"
        connection = connect(dsn)
        try:
            status, source_result = write_agentops(connection, agentops_source())
            assert status == 201
            source_id = source_result["entry"]["palimpsest_id"]

            body = run_body(source_id)
            status, validation = validate_api_payload(connection, body)
            assert status == 200
            assert validation["provider_called"] is False
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM model_gate_receipts")
                assert cursor.fetchone()[0] == 0
            connection.rollback()

            provider = FakeProvider(
                output(),
                tokens_input=10,
                tokens_output=5,
                tokens_total=22,
                token_details={"cached_tokens": 4, "reasoning_tokens": 3},
                cost_usd=Decimal("0.00123000"),
            )
            status, candidate = run_api_payload(connection, body, provider)
            assert status == 201
            assert provider.call_count == 1
            receipt = candidate["receipt"]
            assert receipt["initial_state"] == "candidate"
            assert receipt["tokens_total"] == 22
            assert receipt["tokens_total"] != receipt["tokens_input"] + receipt["tokens_output"]
            assert receipt["cost_usd"] == Decimal("0.00123000")
            assert receipt["privacy_level"] == "internal"

            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT count(*) FROM palimpsest WHERE palimpsest_id = %s",
                    (receipt["palimpsest_id"],),
                )
                assert cursor.fetchone()[0] == 0
            connection.rollback()

            status, replay = run_api_payload(connection, body, provider)
            assert status == 200
            assert replay["idempotent_replay"] is True
            assert provider.call_count == 1
            assert replay["receipt"]["model_receipt_id"] == receipt["model_receipt_id"]

            # Direct projection of a mere candidate is rejected by the deferred
            # PostgreSQL Father constraint, even if a caller bypasses review code.
            output_contract = validate_normalized_output(
                ModelGateRunRequest.from_mapping(body),
                receipt["normalized_output"],
            )
            project_child(
                connection,
                _child_identity(receipt),
                _father_projection(receipt, output_contract, state="active"),
            )
            with pytest.raises(Exception, match="requires an accepted receipt"):
                connection.commit()
            connection.rollback()

            status, accepted = review_api_payload(
                connection,
                review_body(str(receipt["model_receipt_id"]), "review-accept-0001", "accepted"),
            )
            assert status == 201
            assert accepted["projection_status"] == "inserted"

            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT title, summary, body_text, state::text, metadata, annotation,
                           to_jsonb(palimpsest)::text
                    FROM palimpsest WHERE palimpsest_id = %s
                    """,
                    (receipt["palimpsest_id"],),
                )
                father = cursor.fetchone()
                assert father[1] == "Accepted compact summary."
                assert father[2] == father[1]
                assert father[3] == "active"
                assert father[4]["model_gate_summary"]["receipt_id"] == str(
                    receipt["model_receipt_id"]
                )
                assert father[5]["model_gate"]["trust_state"] == "accepted"
                assert "RAW-CANDIDATE-SECRET" not in father[6]
            connection.rollback()

            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE palimpsest SET body_text = 'RAW-CANDIDATE-SECRET' "
                    "WHERE palimpsest_id = %s",
                    (receipt["palimpsest_id"],),
                )
            with pytest.raises(Exception, match="accepted summary"):
                connection.commit()
            connection.rollback()

            duplicate_provider = FakeProvider(output())
            duplicate_body = run_body(source_id, idempotency="model-run-0002")
            status, duplicate = run_api_payload(connection, duplicate_body, duplicate_provider)
            assert status == 201
            assert duplicate["receipt"]["initial_state"] == "duplicate"
            assert duplicate["receipt"]["duplicate_class"] == "same_source_packet"
            assert duplicate["receipt"]["duplicate_of_receipt_id"] == receipt["model_receipt_id"]
            assert duplicate["receipt"]["output_id"] == receipt["output_id"]

            different = FakeProvider(output("Different candidate summary."))
            candidate_body = run_body(source_id, idempotency="model-run-0003")
            status, next_candidate = run_api_payload(connection, candidate_body, different)
            assert status == 201
            assert next_candidate["receipt"]["initial_state"] == "candidate"
            status, rejected = review_api_payload(
                connection,
                review_body(
                    str(next_candidate["receipt"]["model_receipt_id"]),
                    "review-reject-0001",
                    "rejected",
                ),
            )
            assert status == 201
            assert rejected["review"]["to_state"] == "rejected"

            semantic_provider = FakeProvider(output("Semantically overlapping candidate."))
            semantic_body = run_body(source_id, idempotency="model-run-0004")
            status, semantic_candidate = run_api_payload(connection, semantic_body, semantic_provider)
            assert status == 201
            semantic_id = str(semantic_candidate["receipt"]["model_receipt_id"])
            status, semantic = review_api_payload(
                connection,
                review_body(
                    semantic_id,
                    "review-semantic-0001",
                    "semantic_duplicate",
                    duplicate_of_receipt_id=str(receipt["model_receipt_id"]),
                ),
            )
            assert status == 201
            status, semantic_reject = review_api_payload(
                connection,
                review_body(semantic_id, "review-semantic-reject-0001", "rejected"),
            )
            assert status == 201
            assert semantic_reject["review"]["version"] == 2

            # A changed source packet automatically stales the prior accepted
            # output even when the new provider call fails.
            failed_provider = FakeProvider(output(), fail_reason="simulated provider outage")
            changed_body = run_body(
                source_id,
                idempotency="model-run-0005",
                packet_text="source packet v2 changed",
            )
            status, failed = run_api_payload(connection, changed_body, failed_provider)
            assert status == 201
            assert failed["receipt"]["initial_state"] == "failed"
            assert failed["receipt"]["failure_class"] == "provider"
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT current_state::text FROM model_gate_current_state WHERE model_receipt_id = %s",
                    (receipt["model_receipt_id"],),
                )
                assert cursor.fetchone()[0] == "stale"
                cursor.execute(
                    "SELECT state::text FROM palimpsest WHERE palimpsest_id = %s",
                    (receipt["palimpsest_id"],),
                )
                assert cursor.fetchone()[0] == "superseded"
            connection.rollback()

            malformed_provider = FakeProvider({"title": "missing required fields"})
            malformed_body = run_body(
                source_id,
                idempotency="model-run-0006",
                packet_text="source packet v2 changed",
            )
            status, malformed = run_api_payload(connection, malformed_body, malformed_provider)
            assert status == 201
            assert malformed["receipt"]["initial_state"] == "failed"
            assert malformed["receipt"]["failure_class"] == "schema"

            public_body = run_body(
                source_id,
                idempotency="model-run-public",
                privacy="public_safe",
            )
            status, privacy_error = validate_api_payload(connection, public_body)
            assert status == 400
            assert "broader" in privacy_error["detail"]

            status, counts = status_api_payload(connection)
            assert status == 200
            assert counts["provider_total_tokens_are_authoritative"] is True
            assert sum(int(row["provider_reported_total_tokens"]) for row in counts["rows"]) >= 22

            with connection.cursor() as cursor:
                with pytest.raises(Exception, match="immutable"):
                    cursor.execute(
                        "UPDATE model_gate_receipts SET failure_reason = 'tampered' "
                        "WHERE model_receipt_id = %s",
                        (receipt["model_receipt_id"],),
                    )
            connection.rollback()
            with connection.cursor() as cursor:
                with pytest.raises(Exception, match="append-only"):
                    cursor.execute(
                        "UPDATE model_gate_reviews SET reason = 'tampered' "
                        "WHERE model_receipt_id = %s",
                        (receipt["model_receipt_id"],),
                    )
            connection.rollback()
        finally:
            connection.close()

        # CLI has no network command. Validate and read status against the same
        # scratch PostgreSQL truth.
        cli_env = {**os.environ, "SUITE_DATABASE_URL": dsn}
        validate_process = subprocess.run(
            [sys.executable, "-m", "backend.model_gate.cli", "validate"],
            cwd=Path(__file__).resolve().parents[3],
            env=cli_env,
            input=json.dumps(run_body(source_id, idempotency="cli-validation-0001")),
            text=True,
            capture_output=True,
            check=False,
        )
        assert validate_process.returncode == 0, validate_process.stderr or validate_process.stdout
        assert json.loads(validate_process.stdout)["provider_called"] is False
        status_process = subprocess.run(
            [sys.executable, "-m", "backend.model_gate.cli", "status"],
            cwd=Path(__file__).resolve().parents[3],
            env=cli_env,
            text=True,
            capture_output=True,
            check=False,
        )
        assert status_process.returncode == 0, status_process.stderr or status_process.stdout
        assert json.loads(status_process.stdout)["provider_total_tokens_are_authoritative"] is True
