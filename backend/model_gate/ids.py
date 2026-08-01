"""Deterministic UUIDv5 identities for model-gate durable rows."""

from __future__ import annotations

import uuid

from backend.db.ids import stable_uuid


def receipt_id(request_idempotency_key: str) -> uuid.UUID:
    return stable_uuid("model.receipt", request_idempotency_key)


def output_id(
    source_palimpsest_id: uuid.UUID,
    gate_kind: str,
    output_slot: str,
    output_schema_id: str,
    output_schema_version: int,
    output_hash: str,
) -> uuid.UUID:
    return stable_uuid(
        "model.output",
        source_palimpsest_id,
        gate_kind,
        output_slot,
        output_schema_id,
        output_schema_version,
        output_hash,
    )


def review_id(model_receipt_id: uuid.UUID, version: int) -> uuid.UUID:
    return stable_uuid("model.review", model_receipt_id, version)


def output_type_stable_id(
    source_palimpsest_id: uuid.UUID,
    gate_kind: str,
    output_slot: str,
) -> str:
    return f"{source_palimpsest_id}:{gate_kind}:{output_slot}"
