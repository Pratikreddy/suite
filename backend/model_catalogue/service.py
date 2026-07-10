"""PostgreSQL servant catalogue; model identity never enters Mother or Father."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from backend.db.ids import stable_uuid


DELISTED_OPENROUTER_IDS = frozenset(
    {
        "aion-labs/aion-1.0",
        "aion-labs/aion-1.0-mini",
        "google/gemini-2.5-flash-lite-preview-09-2025",
        "liquid/lfm-2-24b-a2b",
        "poolside/laguna-xs.2",
        "poolside/laguna-xs.2:free",
        "switchpoint/router",
    }
)


class ModelCatalogueError(ValueError):
    pass


def _dict_cursor():
    try:
        from psycopg2.extras import RealDictCursor
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("psycopg2 is required for the model catalogue") from exc
    return RealDictCursor


def _json(value: object):
    try:
        from psycopg2.extras import Json
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("psycopg2 is required for the model catalogue") from exc
    return Json(value)


def _price(value: str) -> Decimal:
    text = value.strip().removeprefix("$").replace(",", "")
    if text.lower() == "router":
        return Decimal("0")
    try:
        result = Decimal(text)
    except InvalidOperation as exc:
        raise ModelCatalogueError(f"invalid model price: {value!r}") from exc
    if result < 0:
        raise ModelCatalogueError("model prices cannot be negative")
    return result


def _modalities(value: str) -> list[str]:
    return sorted({item.strip().lower() for item in value.split(",") if item.strip()})


def parse_openrouter_report(text: str) -> tuple[dict[str, Any], ...]:
    marker = "## Master stripped table"
    if marker not in text:
        raise ModelCatalogueError("master stripped model table is missing")
    rows: list[dict[str, Any]] = []
    for line in text.split(marker, 1)[1].splitlines():
        if not line.startswith("| ") or line.startswith("| ID ") or line.startswith("| ---"):
            continue
        fields = [field.strip() for field in line.strip().strip("|").split("|")]
        if len(fields) != 11:
            raise ModelCatalogueError("model table row has an unexpected column count")
        (
            provider_model_id,
            display_name,
            maker,
            model_type,
            input_text,
            modality_text,
            context_text,
            input_price,
            output_price,
            free_text,
            reasoning,
        ) = fields
        if not re.fullmatch(r"[^\s]+/[^\s]+", provider_model_id):
            raise ModelCatalogueError(f"invalid provider model id: {provider_model_id!r}")
        output_text = modality_text.split("→", 1)[1] if "→" in modality_text else "text"
        input_modalities = _modalities(input_text)
        output_modalities = _modalities(output_text)
        rows.append(
            {
                "suite_model_id": stable_uuid("servant.model", "openrouter", provider_model_id),
                "api_provider": "openrouter",
                "provider_model_id": provider_model_id,
                "model_maker": maker.lower(),
                "display_name": display_name,
                "model_type": model_type,
                "input_modalities": input_modalities,
                "output_modalities": output_modalities,
                "capabilities": {
                    "free": free_text.lower() == "yes",
                    "reasoning": reasoning,
                    "router_or_alias": "router" in model_type.lower() or "alias" in model_type.lower(),
                    "variable_router_pricing": input_price.lower() == "router",
                },
                "context_size": int(context_text),
                "input_price_per_million": _price(input_price),
                "output_price_per_million": _price(output_price),
                "currency": "USD",
                "availability": (
                    "delisted" if provider_model_id in DELISTED_OPENROUTER_IDS else "available"
                ),
            }
        )
    if len(rows) != 341 or len({row["provider_model_id"] for row in rows}) != 341:
        raise ModelCatalogueError("the supplied report must contain exactly 341 unique models")
    unavailable = {row["provider_model_id"] for row in rows if row["availability"] != "available"}
    if unavailable != DELISTED_OPENROUTER_IDS:
        raise ModelCatalogueError("the report availability set does not match the seven proven delistings")
    return tuple(rows)


def import_openrouter_report(
    connection: Any,
    report_path: Path,
    *,
    checked_at: datetime,
) -> dict[str, Any]:
    if checked_at.tzinfo is None or checked_at.utcoffset() is None:
        raise ModelCatalogueError("checked_at must include a timezone")
    raw = report_path.read_bytes()
    rows = parse_openrouter_report(raw.decode("utf-8"))
    report_hash = hashlib.sha256(raw).hexdigest()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", ("suite-model-catalogue",))
            for row in rows:
                cursor.execute(
                    """
                    INSERT INTO suite_models(
                        suite_model_id, api_provider, provider_model_id, model_maker,
                        display_name, model_type, input_modalities, output_modalities,
                        capabilities, context_size, input_price_per_million,
                        output_price_per_million, currency, availability,
                        catalogue_checked_at, catalogue_source, metadata
                    ) VALUES (
                        %(suite_model_id)s, %(api_provider)s, %(provider_model_id)s,
                        %(model_maker)s, %(display_name)s, %(model_type)s,
                        %(input_modalities)s, %(output_modalities)s, %(capabilities)s,
                        %(context_size)s, %(input_price_per_million)s,
                        %(output_price_per_million)s, %(currency)s, %(availability)s,
                        %(catalogue_checked_at)s, %(catalogue_source)s, %(metadata)s
                    )
                    ON CONFLICT (api_provider, provider_model_id) DO UPDATE SET
                        model_maker = EXCLUDED.model_maker,
                        display_name = EXCLUDED.display_name,
                        model_type = EXCLUDED.model_type,
                        input_modalities = EXCLUDED.input_modalities,
                        output_modalities = EXCLUDED.output_modalities,
                        capabilities = EXCLUDED.capabilities,
                        context_size = EXCLUDED.context_size,
                        input_price_per_million = EXCLUDED.input_price_per_million,
                        output_price_per_million = EXCLUDED.output_price_per_million,
                        currency = EXCLUDED.currency,
                        availability = EXCLUDED.availability,
                        catalogue_checked_at = EXCLUDED.catalogue_checked_at,
                        catalogue_source = EXCLUDED.catalogue_source,
                        metadata = EXCLUDED.metadata
                    """,
                    {
                        **row,
                        "capabilities": _json(row["capabilities"]),
                        "catalogue_checked_at": checked_at,
                        "catalogue_source": "openrouter_models_cleaned_report.md",
                        "metadata": _json(
                            {
                                "report_sha256": report_hash,
                                "api_provider_is_not_model_maker": True,
                                "callable_assignment_required": True,
                            }
                        ),
                    },
                )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    return {
        "provider": "openrouter",
        "total": len(rows),
        "available": sum(row["availability"] == "available" for row in rows),
        "unavailable": sum(row["availability"] != "available" for row in rows),
        "assigned": 0,
        "report_sha256": report_hash,
    }


def list_models(
    connection: Any,
    *,
    provider: str = "",
    availability: str = "",
    limit: int = 500,
) -> dict[str, Any]:
    if not 1 <= limit <= 500:
        raise ModelCatalogueError("limit must be between 1 and 500")
    clauses: list[str] = []
    params: list[Any] = []
    if provider:
        clauses.append("api_provider = %s")
        params.append(provider)
    if availability:
        clauses.append("availability::text = %s")
        params.append(availability)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    RealDictCursor = _dict_cursor()
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT suite_model_id, api_provider, provider_model_id, model_maker,
                   display_name, model_type, input_modalities, output_modalities,
                   capabilities, context_size, input_price_per_million,
                   output_price_per_million, currency, availability::text AS availability,
                   catalogue_checked_at, catalogue_source
            FROM suite_models
            """ + where + " ORDER BY api_provider, provider_model_id LIMIT %s",
            (*params, limit),
        )
        rows = [dict(row) for row in cursor.fetchall()]
        cursor.execute(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE availability = 'available') AS available,
                   count(*) FILTER (WHERE availability <> 'available') AS unavailable
            FROM suite_models
            """
        )
        counts = dict(cursor.fetchone())
    connection.rollback()
    return {
        "schema_version": "suite-model-catalogue-v1",
        "source": "servant:suite_models",
        "counts": counts,
        "rows": rows,
    }


def list_assignments(connection: Any) -> dict[str, Any]:
    RealDictCursor = _dict_cursor()
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT assignment.assignment_id, assignment.gate_key,
                   assignment.assignment_role::text AS assignment_role,
                   assignment.priority, assignment.is_active,
                   model.suite_model_id, model.api_provider,
                   model.provider_model_id, model.display_name,
                   model.availability::text AS availability,
                   assignment.approval_agentops_id
            FROM suite_model_assignments assignment
            JOIN suite_models model USING (suite_model_id)
            ORDER BY assignment.gate_key, assignment.assignment_role,
                     assignment.priority, model.api_provider, model.provider_model_id
            """
        )
        rows = [dict(row) for row in cursor.fetchall()]
    connection.rollback()
    return {
        "schema_version": "suite-model-assignments-v1",
        "source": "servant:suite_model_assignments",
        "rows": rows,
        "total": len(rows),
    }


def list_call_receipts(connection: Any, *, limit: int = 200) -> dict[str, Any]:
    """Return sanitized servant receipts for the Wallet; never Mother/Child rows."""

    if not 1 <= limit <= 500:
        raise ModelCatalogueError("limit must be between 1 and 500")
    RealDictCursor = _dict_cursor()
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT receipt.model_call_receipt_id, receipt.api_provider,
                   receipt.provider_model_id, model.display_name,
                   receipt.gate_key, receipt.input_tokens, receipt.output_tokens,
                   receipt.total_tokens, receipt.cost_amount, receipt.currency,
                   receipt.latency_ms, receipt.status::text AS status,
                   receipt.failure_code, receipt.started_at, receipt.completed_at
            FROM model_call_receipts receipt
            JOIN suite_models model USING(suite_model_id)
            ORDER BY receipt.completed_at DESC, receipt.model_call_receipt_id DESC
            LIMIT %s
            """,
            (limit,),
        )
        rows = [dict(row) for row in cursor.fetchall()]
        cursor.execute(
            """
            SELECT count(*) AS total,
                   coalesce(sum(total_tokens),0) AS total_tokens,
                   coalesce(sum(cost_amount),0) AS total_cost
            FROM model_call_receipts
            """
        )
        counts = dict(cursor.fetchone())
    connection.rollback()
    return {
        "schema_version": "suite-model-call-receipts-v1",
        "source": "servant:model_call_receipts",
        "counts": counts,
        "rows": rows,
    }
