"""Append-only correction for paid receipts written with a stale zero-price lookup."""

from __future__ import annotations

from typing import Any

from psycopg2.extras import Json, RealDictCursor

from backend.db.ids import stable_uuid


def catalogue_cost(
    input_tokens: int,
    output_tokens: int,
    input_price_per_million: object,
    output_price_per_million: object,
) -> float:
    return (
        int(input_tokens) * float(input_price_per_million or 0)
        + int(output_tokens) * float(output_price_per_million or 0)
    ) / 1_000_000


def correct_zero_cost_annotation_receipts(
    connection: Any, *, apply: bool = False
) -> list[dict[str, object]]:
    """Find proven paid calls with zero cost and append corrected servant evidence.

    Original receipts and annotations remain untouched.  A corrected receipt and
    a receipt-only Annotation revision become the current append-only view.
    """

    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT current.annotation_version_id,current.palimpsest_id,current.revision,
                   original.annotation_contract_id,current.annotation,current.labels,current.tags,
                   current.source_kind,current.provenance,
                   receipt.model_call_receipt_id,receipt.suite_model_id,receipt.api_provider,
                   receipt.provider_model_id,receipt.provider_request_id,receipt.gate_key,
                   receipt.request_hash,receipt.input_tokens,receipt.output_tokens,
                   receipt.total_tokens,receipt.currency,receipt.latency_ms,receipt.status,
                   receipt.started_at,receipt.completed_at,receipt.metadata,
                   model.input_price_per_million,model.output_price_per_million
            FROM annotation_versions_current current
            JOIN annotation_versions original USING(annotation_version_id)
            JOIN model_call_receipts receipt
              ON receipt.model_call_receipt_id=current.model_call_receipt_id
            JOIN suite_models model USING(suite_model_id)
            WHERE receipt.status='succeeded' AND receipt.cost_amount=0
              AND receipt.total_tokens>0
              AND (model.input_price_per_million>0 OR model.output_price_per_million>0)
            ORDER BY current.created_at,current.annotation_version_id
            """
        )
        candidates = [dict(row) for row in cursor.fetchall()]
    connection.rollback()
    report: list[dict[str, object]] = []
    for row in candidates:
        cost = catalogue_cost(
            int(row["input_tokens"]),
            int(row["output_tokens"]),
            row["input_price_per_million"],
            row["output_price_per_million"],
        )
        correction_receipt_id = stable_uuid(
            "servant.model-call.cost-correction",
            row["model_call_receipt_id"],
            str(row["input_price_per_million"]),
            str(row["output_price_per_million"]),
        )
        corrected_annotation_id = stable_uuid(
            "servant.annotation.receipt-correction",
            row["annotation_version_id"],
            correction_receipt_id,
        )
        item = {
            "annotation_version_id": str(row["annotation_version_id"]),
            "original_receipt_id": str(row["model_call_receipt_id"]),
            "correction_receipt_id": str(correction_receipt_id),
            "input_tokens": int(row["input_tokens"]),
            "output_tokens": int(row["output_tokens"]),
            "cost_amount": round(cost, 8),
            "applied": bool(apply),
        }
        report.append(item)
        if not apply:
            continue
        metadata = dict(row.get("metadata") or {})
        metadata.update(
            {
                "corrects_model_call_receipt_id": str(row["model_call_receipt_id"]),
                "correction_reason": "legacy price snapshot missed the registered servant model",
                "cost_source": "suite_models catalogue price at original call time",
                "input_price_per_million": str(row["input_price_per_million"]),
                "output_price_per_million": str(row["output_price_per_million"]),
            }
        )
        provenance = dict(row.get("provenance") or {})
        provenance["receipt_correction"] = {
            "corrects_model_call_receipt_id": str(row["model_call_receipt_id"]),
            "reason": "zero-cost receipt corrected append-only from servant catalogue price",
        }
        with connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO model_call_receipts(
                  model_call_receipt_id,suite_model_id,api_provider,provider_model_id,
                  provider_request_id,gate_key,request_hash,input_tokens,output_tokens,total_tokens,
                  cost_amount,currency,latency_ms,status,failure_code,started_at,completed_at,metadata
                ) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'succeeded','',%s,%s,%s)
                ON CONFLICT(model_call_receipt_id) DO NOTHING
                """,
                (
                    correction_receipt_id,
                    row["suite_model_id"],
                    row["api_provider"],
                    row["provider_model_id"],
                    row["provider_request_id"],
                    row["gate_key"],
                    row["request_hash"],
                    row["input_tokens"],
                    row["output_tokens"],
                    row["total_tokens"],
                    cost,
                    row["currency"],
                    row["latency_ms"],
                    row["started_at"],
                    row["completed_at"],
                    Json(metadata),
                ),
            )
            cursor.execute(
                """
                INSERT INTO annotation_versions(
                  annotation_version_id,palimpsest_id,annotation_contract_id,revision,
                  annotation,labels,tags,model_call_receipt_id,source_kind,idempotency_key,
                  supersedes_annotation_version_id,provenance
                ) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(idempotency_key) DO NOTHING
                """,
                (
                    corrected_annotation_id,
                    row["palimpsest_id"],
                    row["annotation_contract_id"],
                    int(row["revision"]) + 1,
                    Json(row["annotation"]),
                    Json(row["labels"]),
                    list(row["tags"] or []),
                    correction_receipt_id,
                    row["source_kind"],
                    f"annotation-receipt-correction:{row['annotation_version_id']}:{correction_receipt_id}",
                    row["annotation_version_id"],
                    Json(provenance),
                ),
            )
        connection.commit()
    return report
