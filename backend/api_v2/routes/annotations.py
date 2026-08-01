"""Redis-first Father Annotation reads and Kafka-queued independent runs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import hashlib
import json
import math
import time
from pathlib import Path
from psycopg2.extras import Json, RealDictCursor
from uuid import UUID

from backend.children._shared.annotation import (
    COMMON_ENRICHMENT_FIELDS, LANES, PROMPT_ENVELOPE, PROMPTS,
    _max_output_tokens, _openrouter_api_key,
)
from backend.annotations.prompts import (
    ACTIVE_ANNOTATION_VERSION, DEFAULT_GENERAL_PROMPT, DEFAULT_SYSTEM_PROMPT, ELIGIBLE_LANES,
    RUNNABLE_ANNOTATION_VERSIONS, annotation_version_slot, default_lane_prompt, prompt_parts,
)
from backend.annotations.packets import build_packet, normalize_x_packet_options
from backend.db.ids import stable_uuid
from backend.jobs.repository import submit_job

from ..context import HandlerResult, RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import (
    AnnotationCampaignRequest,
    AnnotationModelChoiceUpdateRequest,
    AnnotationPromptUpdateRequest,
    AnnotationQuoteRequest,
    AnnotationRunRequest,
)
from ..read_cache import cache_key, redis_first_read
from .x import _media_index


FATHER_KINDS = {
    "x": ("collector.x", "tweet"), "charts": ("collector.charts", "chart"),
    "maps": ("collector.maps", "map"), "aichats": ("aichat.conversation", "agent_session"),
    "meetings": ("collector.meetings", "meeting"),
    "communications": ("collector.communications", "communication"),
    "finances": ("collector.finances", "finance"), "media": ("collector.media", "media"),
    "articles": ("collector.articles", "article"), "youtube": ("collector.youtube", "youtube"),
    "switchboard": ("collector.switchboard", "task"), "agentops": ("agentops.note", "agentops_note"),
    "notes": ("collector.notes", "note"),
}
ENHANCEMENT_ALLOWED = frozenset(ELIGIBLE_LANES)
ENHANCEMENT_DENIED = frozenset(set(LANES) - ENHANCEMENT_ALLOWED)


def _father_kind_clause(lane: str) -> tuple[str, ...]:
    return FATHER_KINDS.get(lane, (str(LANES.get(lane, {}).get("kind") or lane),))


def overview(context: RequestContext) -> dict[str, object]:
    overview_started = time.monotonic()
    def load_static() -> dict[str, object]:
        connection = context.connection()
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("""
                    SELECT lane_key,version_key,version_label,contract_sequence,contract_status
                    FROM suite_annotation_contract_versions
                    WHERE contract_status='active' AND version_key=ANY(%s)
                    ORDER BY lane_key,contract_sequence,version_key
                """, (list(RUNNABLE_ANNOTATION_VERSIONS),))
                contracts = [dict(row) for row in cursor.fetchall()]
                cursor.execute("""SELECT EXISTS(
                    SELECT 1 FROM suite_annotation_model_choices_current choice
                    JOIN suite_models model ON model.suite_model_id=choice.primary_model_id
                    JOIN suite_model_maker_approvals_current maker
                      ON ltrim(lower(maker.model_maker),'~')=ltrim(lower(model.model_maker),'~')
                     AND maker.is_approved
                    WHERE model.api_provider='openrouter' AND model.availability='available'
                ) AS configured""")
                provider_configured = bool(cursor.fetchone()["configured"])
                cursor.execute("""
                    SELECT choice.lane_key,choice.content_mode,model.provider_model_id
                    FROM suite_annotation_model_choices_current choice
                    JOIN suite_models model ON model.suite_model_id=choice.primary_model_id
                    WHERE choice.version_key=%s
                """, (ACTIVE_ANNOTATION_VERSION,))
                selected_models: dict[str, dict[str, str]] = {}
                for choice in cursor.fetchall():
                    selected_models.setdefault(str(choice["lane_key"]), {})[
                        str(choice["content_mode"])
                    ] = str(choice["provider_model_id"])
                cursor.execute("""
                    SELECT lane_key,version_key,prompt_version
                    FROM suite_annotation_prompts_current
                    WHERE version_key=ANY(%s)
                    ORDER BY lane_key,version_key
                """, (list(RUNNABLE_ANNOTATION_VERSIONS),))
                prompt_versions: dict[str, dict[str, int]] = {}
                for prompt in cursor.fetchall():
                    prompt_versions.setdefault(str(prompt["lane_key"]), {})[
                        str(prompt["version_key"])
                    ] = int(prompt["prompt_version"])
            runnable_versions: dict[str, list[str]] = {}
            for contract in contracts:
                runnable_versions.setdefault(str(contract["lane_key"]), []).append(
                    str(contract["version_key"])
                )
            types = []
            for lane, config in LANES.items():
                denied = lane not in ENHANCEMENT_ALLOWED
                parts = prompt_parts(connection, lane, ACTIVE_ANNOTATION_VERSION) if not denied else {
                    "system_prompt": DEFAULT_SYSTEM_PROMPT, "general_prompt": DEFAULT_GENERAL_PROMPT,
                    "lane_prompt": default_lane_prompt(lane, ACTIVE_ANNOTATION_VERSION), "prompt_version": 0,
                }
                types.append({
                    "type": lane, "label": config["label"], "icon": config["icon"],
                    "status": "denied" if denied else config["status"],
                    "enhancement_allowed": not denied,
                    "enhancement_reason": "Mother enhancement gate is default-deny" if denied else "approved Annotation lane",
                    "model": selected_models.get(lane, {}).get("text", "") if not denied else "",
                    "models": selected_models.get(lane, {}) if not denied else {},
                    "multimodal": bool(config.get("multimodal")), "grain": config.get("grain", ""),
                    "prompt": "\n\n".join((str(parts["system_prompt"]), str(parts["general_prompt"]), str(parts["lane_prompt"]))),
                    "prompt_parts": parts,
                    "prompt_versions": prompt_versions.get(lane, {}),
                    "runnable_versions": runnable_versions.get(lane, []),
                    "fields": list(config.get("fields", [])), "viewer_columns": list(config.get("viewer_columns", [])),
                    "label_field": config.get("label_field", "type"), "label_vocab": list(config.get("label_vocab", [])),
                })
            connection.rollback()
        finally:
            connection.close()
        return {"provider_configured": provider_configured, "contracts": contracts, "types": types}

    def load_dynamic() -> dict[str, object]:
        connection = context.connection()
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("""
                    SELECT kind,count(*) AS total FROM palimpsest
                    WHERE state='active' GROUP BY kind
                """)
                fathers = {str(row["kind"]): int(row["total"]) for row in cursor.fetchall()}
                cursor.execute("""
                    SELECT lane_key,version_key,count(*) AS total
                    FROM annotation_versions_current GROUP BY lane_key,version_key
                """)
                version_counts: dict[str, dict[str, int]] = {}
                for row in cursor.fetchall():
                    version_counts.setdefault(str(row["lane_key"]), {})[str(row["version_key"])] = int(row["total"])
                cursor.execute("""
                    SELECT lane_key,count(DISTINCT palimpsest_id) AS total
                    FROM annotation_versions_current GROUP BY lane_key
                """)
                annotated_fathers = {str(row["lane_key"]): int(row["total"]) for row in cursor.fetchall()}
                cursor.execute("""
                    SELECT count(DISTINCT media.palimpsest_id) AS ready
                    FROM media
                    JOIN suite_media_assets_current asset USING(media_id)
                    JOIN palimpsest father USING(palimpsest_id)
                    WHERE media.state='active' AND father.state='active'
                """)
                media_ready = int(cursor.fetchone()["ready"])
                cursor.execute("""
                    SELECT metadata_json #> '{proven_x_counts}' AS proven_x_counts,
                           metadata_json #> '{proven_counts_by_lane_version}' AS proven_counts,
                           metadata_json #> '{recovered_body_audit}' AS recovery_counts
                    FROM agentops
                    WHERE logical_key='suite.incident.annotation-version-data-missing'
                    ORDER BY version DESC LIMIT 1
                """)
                historical_row = cursor.fetchone()
                historical_counts = dict((historical_row or {}).get("proven_counts") or {})
                if not historical_counts and (historical_row or {}).get("proven_x_counts"):
                    historical_counts = {"x": dict(historical_row["proven_x_counts"])}
                recovery_counts = dict((historical_row or {}).get("recovery_counts") or {})
            types = []
            for lane, config in LANES.items():
                total = sum(fathers.get(kind, 0) for kind in _father_kind_clause(lane))
                counts = version_counts.get(lane, {})
                annotated = annotated_fathers.get(lane, 0)
                type_row = {
                    "type": lane,
                    "total": total, "annotated": annotated, "unannotated": max(0, total - annotated),
                    "new": max(0, total - annotated), "coverage": round(100 * annotated / total, 1) if total else 0,
                    "version_counts": counts, "raw_version_counts": counts,
                    "needs_version_counts": {key: max(0, total - value) for key, value in counts.items()},
                    "version_summary": [{"version_slot": key, "rows": value, "usable_rows": value} for key, value in counts.items()],
                }
                if lane == "media":
                    type_row["media_ready"] = min(total, media_ready)
                    type_row["media_missing"] = max(0, total - media_ready)
                type_row["historical_proven_counts"] = dict(historical_counts.get(lane) or {})
                type_row["historical_recovery_counts"] = dict(recovery_counts.get(lane) or {})
                types.append(type_row)
            connection.rollback()
        finally:
            connection.close()
        return {"types": types}

    redis = context.config.extensions.get("redis_client")
    static_started = time.monotonic()
    static = redis_first_read(
        redis,
        key=cache_key("annotations.static", {}),
        loader=load_static,
        ttl_seconds=300,
    )
    static_ms = round((time.monotonic() - static_started) * 1000, 2)
    dynamic_started = time.monotonic()
    dynamic = redis_first_read(redis, key=cache_key("annotations.dynamic", {}), loader=load_dynamic)
    dynamic_ms = round((time.monotonic() - dynamic_started) * 1000, 2)
    dynamic_by_lane = {str(row["type"]): row for row in dynamic.get("types", [])}
    types = [{**row, **dynamic_by_lane.get(str(row["type"]), {})} for row in static.get("types", [])]
    return {
            "schema_version": "suite-annotation-overview-v2", "generated_at": datetime.now(UTC),
            "source_label": "source: palimpsest father", "versions_are_independent": True,
            "active_version": ACTIVE_ANNOTATION_VERSION, "active_version_label": "V3 · Dense extraction",
            "historical_versions_are_read_only": True,
            "version_prerequisites": [], "provider_configured": bool(static.get("provider_configured")),
            "cap_usd": 1.0, "spend_total_usd": 0.0, "contracts": static.get("contracts", []), "types": types,
            "eligible_lanes": list(ELIGIBLE_LANES),
            "latency": {
                "total_ms": round((time.monotonic() - overview_started) * 1000, 2),
                "static_ms": static_ms,
                "dynamic_ms": dynamic_ms,
            }, "provider_limit": {"blocked": False},
            "cache": {"static": static.get("cache", {}), "dynamic": dynamic.get("cache", {})},
        }


def versions(context: RequestContext) -> dict[str, object]:
    lane = str(context.request.query_params.get("lane") or "x").strip().lower()
    version_key = str(context.request.query_params.get("version_key") or "").strip().lower()
    try:
        limit = max(1, min(int(context.request.query_params.get("limit") or 120), 500))
        offset = max(0, int(context.request.query_params.get("offset") or 0))
    except ValueError:
        limit, offset = 120, 0
    return redis_first_read(
        context.config.extensions.get("redis_client"),
        key=cache_key(f"annotations.versions.v2.{lane}", {
            "lane": lane, "version_key": version_key, "limit": limit, "offset": offset,
        }),
        loader=lambda: _versions_from_postgres(context, lane, version_key, limit, offset),
        ttl_seconds=300,
    )


def _versions_from_postgres(
    context: RequestContext, lane: str, version_key: str, limit: int, offset: int
) -> dict[str, object]:
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT annotation_contract_id, lane_key, version_key, version_label,
                       contract_sequence, contract_status, prompt_contract, created_at
                FROM suite_annotation_contract_versions
                WHERE lane_key = %s
                ORDER BY contract_sequence, version_key
                """,
                (lane,),
            )
            contracts = [dict(row) for row in cursor.fetchall()]
            cursor.execute(
                """
                SELECT version_key, source_kind, count(*) AS row_count
                FROM annotation_versions_current
                WHERE lane_key = %s
                GROUP BY version_key, source_kind
                ORDER BY version_key, source_kind
                """,
                (lane,),
            )
            counts = [dict(row) for row in cursor.fetchall()]
            params: list[object] = [lane]
            where = "WHERE current.lane_key = %s"
            if version_key:
                where += " AND current.version_key = %s"
                params.append(version_key)
            params.extend((limit, offset))
            cursor.execute(
                f"""
                SELECT current.annotation_version_id, current.palimpsest_id,
                       current.lane_key, current.version_key, current.version_label,
                       current.revision, current.annotation, current.labels, current.tags,
                       current.source_kind, current.provenance, current.created_at,
                       receipt.api_provider AS receipt_provider,
                       receipt.provider_model_id AS receipt_model,
                       receipt.input_tokens AS receipt_input_tokens,
                       receipt.output_tokens AS receipt_output_tokens,
                       receipt.total_tokens AS receipt_total_tokens,
                       receipt.cost_amount AS receipt_cost,
                       receipt.currency AS receipt_currency,
                       receipt.latency_ms AS receipt_latency_ms,
                       receipt.status AS receipt_status,
                       receipt.metadata AS receipt_metadata,
                       father.kind, father.title, father.source_record_id, father.event_at,
                       father.links
                FROM annotation_versions_current current
                JOIN palimpsest father USING (palimpsest_id)
                LEFT JOIN model_call_receipts receipt USING (model_call_receipt_id)
                {where}
                ORDER BY father.event_at DESC, current.annotation_version_id
                LIMIT %s OFFSET %s
                """,
                tuple(params),
            )
            raw_rows = [dict(row) for row in cursor.fetchall()]
            fragment_receipt_ids = sorted({
                str(receipt_id)
                for row in raw_rows
                for receipt_id in (
                    (row.get("provenance") or {}).get("model_call_receipt_ids", [])
                    if isinstance(row.get("provenance"), dict) else []
                )
                if str(receipt_id)
            })
            fragment_receipts: dict[str, dict[str, object]] = {}
            if fragment_receipt_ids:
                cursor.execute(
                    """
                    SELECT model_call_receipt_id,api_provider,provider_model_id,input_tokens,
                           output_tokens,total_tokens,cost_amount,currency,latency_ms,status,metadata
                    FROM model_call_receipts
                    WHERE model_call_receipt_id=ANY(%s::uuid[])
                    """,
                    (fragment_receipt_ids,),
                )
                fragment_receipts = {
                    str(item["model_call_receipt_id"]): dict(item)
                    for item in cursor.fetchall()
                }
            for row in raw_rows:
                provenance = row.get("provenance") if isinstance(row.get("provenance"), dict) else {}
                receipt_ids = [str(value) for value in provenance.get("model_call_receipt_ids", []) if str(value)]
                receipts = [fragment_receipts[value] for value in receipt_ids if value in fragment_receipts]
                if not receipts:
                    continue
                row["receipt_provider"] = str(receipts[0].get("api_provider") or "")
                row["receipt_model"] = str(receipts[0].get("provider_model_id") or "")
                row["receipt_input_tokens"] = sum(int(item.get("input_tokens") or 0) for item in receipts)
                row["receipt_output_tokens"] = sum(int(item.get("output_tokens") or 0) for item in receipts)
                row["receipt_total_tokens"] = sum(int(item.get("total_tokens") or 0) for item in receipts)
                row["receipt_cost"] = sum(float(item.get("cost_amount") or 0) for item in receipts)
                row["receipt_currency"] = str(receipts[0].get("currency") or "USD")
                row["receipt_latency_ms"] = sum(int(item.get("latency_ms") or 0) for item in receipts)
                statuses = {str(item.get("status") or "") for item in receipts}
                row["receipt_status"] = "succeeded" if statuses == {"succeeded"} else "partial"
                receipt_metadata = receipts[0].get("metadata") if isinstance(receipts[0].get("metadata"), dict) else {}
                row["receipt_metadata"] = receipt_metadata
            cursor.execute(
                """
                SELECT metadata->>'job_id' AS run_id, max(completed_at) AS completed_at
                FROM model_call_receipts
                WHERE status = 'succeeded'
                  AND metadata->>'annotation_lane' = %s
                  AND coalesce(metadata->>'job_id', '') <> ''
                GROUP BY metadata->>'job_id'
                ORDER BY max(completed_at) DESC
                LIMIT 1
                """,
                (lane,),
            )
            latest_run = dict(cursor.fetchone() or {})
            cursor.execute(
                """
                SELECT metadata_json #> '{proven_x_counts}' AS proven_x_counts,
                       metadata_json #> '{proven_counts_by_lane_version}' AS proven_counts,
                       metadata_json #> '{recovered_body_audit}' AS recovery_counts
                FROM agentops
                WHERE logical_key = 'suite.incident.annotation-version-data-missing'
                ORDER BY version DESC LIMIT 1
                """
            )
            proof = cursor.fetchone()
    finally:
        connection.close()
    x_media_index: dict[str, list[dict[str, str]]] = {}
    if lane == "x":
        root = Path(str(context.config.extensions.get("suite_root") or "")).resolve()
        x_media_index = _media_index(root)
    grouped: dict[str, dict[str, object]] = {}
    latest_run_id = str(latest_run.get("run_id") or "")
    for raw in raw_rows:
        father_id = str(raw["palimpsest_id"])
        row = grouped.setdefault(father_id, {
            "palimpsest_id": father_id, "data_id": raw.get("source_record_id") or father_id,
            "source_record_id": raw.get("source_record_id") or "", "title": raw.get("title") or "",
            "type": lane, "annotation": raw.get("annotation") or {}, "media": [],
            "compare_columns": {}, "versioning": {"versions": [], "has_history": False},
        })
        slot = str(raw.get("version_key") or "legacy")
        recovered_without_receipt = raw.get("source_kind") == "recovered" and not raw.get("receipt_status")
        telemetry = {
            "latest": {
                "receipt_available": not recovered_without_receipt,
                "status": raw.get("receipt_status") or (
                    "recovered_without_receipt" if recovered_without_receipt else "receipt_missing"
                ),
                "cost": {
                    "usd": float(raw.get("receipt_cost") or 0),
                    "input_tokens": int(raw.get("receipt_input_tokens") or 0),
                    "output_tokens": int(raw.get("receipt_output_tokens") or 0),
                    "total_tokens": int(raw.get("receipt_total_tokens") or 0),
                    "model": raw.get("receipt_model") or (raw.get("annotation") or {}).get("model") or "",
                },
                "latency": {
                    "total_ms": int(raw.get("receipt_latency_ms") or 0),
                    "model_ms": int(raw.get("receipt_latency_ms") or 0),
                },
                "model_stats": {
                    "provider": raw.get("receipt_provider") or "",
                    "model": raw.get("receipt_model") or (raw.get("annotation") or {}).get("model") or "",
                },
            }
        }
        bundle = {
            "annotation": raw.get("annotation") or {},
            "labels": raw.get("labels") or {},
            "tags": raw.get("tags") or [],
            "source_kind": raw.get("source_kind") or "",
            "provenance": raw.get("provenance") or {},
            "run_id": str((raw.get("receipt_metadata") or {}).get("job_id") or ""),
            "created_at": raw.get("created_at"),
        }
        bundle["is_latest_run"] = bool(latest_run_id and bundle["run_id"] == latest_run_id)
        row["compare_columns"][slot] = bundle
        row["versioning"]["versions"].append({"version_slot": slot, **bundle})
        row["versioning"]["has_history"] = len(row["versioning"]["versions"]) > 1
        if bundle["is_latest_run"]:
            row["has_latest_run"] = True
        if not version_key or slot == version_key:
            row["annotation"] = raw.get("annotation") or {}
            row["annotation_telemetry"] = telemetry
            row["annotation_source_kind"] = raw.get("source_kind") or ""
            row["annotation_provenance"] = raw.get("provenance") or {}
            row["annotation_run_id"] = bundle["run_id"]
            row["annotation_created_at"] = raw.get("created_at")
            row["annotation_is_latest_run"] = bundle["is_latest_run"]
        if not row["media"]:
            if lane == "x":
                row["media"] = x_media_index.get(str(raw.get("source_record_id") or ""), [])
            elif lane == "media":
                row["media"] = [{"path": f"/v2/media-content/{father_id}", "kind": "asset"}]
            else:
                links = raw.get("links") if isinstance(raw.get("links"), list) else []
                row["media"] = [item for item in links if isinstance(item, dict) and str(item.get("url") or "").startswith(("https://", "/v2/"))][:4]
    rows = list(grouped.values())
    proof_row = dict(proof or {})
    all_proven = dict(proof_row.get("proven_counts") or {})
    if not all_proven and proof_row.get("proven_x_counts"):
        all_proven = {"x": dict(proof_row["proven_x_counts"])}
    proven_counts = dict(all_proven.get(lane) or {})
    all_recovery = dict(proof_row.get("recovery_counts") or {})
    recovery_counts = dict(all_recovery.get(lane) or {})
    count_by_version: dict[str, int] = {}
    source_by_version: dict[str, dict[str, int]] = {}
    for item in counts:
        slot = str(item["version_key"])
        rows_count = int(item["row_count"])
        count_by_version[slot] = count_by_version.get(slot, 0) + rows_count
        source_by_version.setdefault(slot, {})[str(item["source_kind"])] = rows_count
    labels = {str(item["version_key"]): str(item["version_label"]) for item in contracts}
    visible_slots = set(count_by_version) | set(proven_counts) | {ACTIVE_ANNOTATION_VERSION}
    visible_slots.update(
        slot.removesuffix("_partial")
        for slot, value in recovery_counts.items()
        if slot.endswith("_partial") and int(value or 0) > 0
    )
    slots = sorted(
        visible_slots,
        key=lambda value: (0 if value == "legacy" else int(value[1:]) if value.startswith("v") and value[1:].isdigit() else 999, value),
    )
    summary = []
    for slot in slots:
        usable = int(count_by_version.get(slot, 0))
        proven = int(proven_counts.get(slot, 0) or 0)
        partial = int(recovery_counts.get(f"{slot}_partial", 0) or 0)
        summary.append({
            "version_slot": slot,
            "version_label": labels.get(slot) or slot,
            "rows": usable,
            "usable_rows": usable,
            "proven_rows": proven,
            "partial_rows": partial,
            "proof_only_rows": max(0, proven - usable - partial),
            "source_kinds": source_by_version.get(slot, {}),
        })
    total_available = sum(
        int(item["usable_rows"]) for item in summary
        if not version_key or item["version_slot"] == version_key
    )
    return {
        "schema_version": "suite-annotation-parallel-versions-v1",
        "source_label": "source: palimpsest father + versioned enhancement rows",
        "lane": lane,
        "version_prerequisites": [],
        "versions_are_independent": True,
        "contracts": contracts,
        "current_counts": counts,
        "historical_proven_counts": proven_counts,
        "historical_recovery_counts": recovery_counts,
        "latest_run": latest_run,
        "rows": rows, "version_summary": summary,
        "compare_column_names": [f"{field}_{slot}" for slot in sorted({str(c['version_key']) for c in counts}) for field in ("annotation","labels","tags")],
        "viewer_columns": [],
        "latency": {
            "row_count": len(rows), "total_available": total_available,
            "media_refs": sum(len(row.get("media") or []) for row in rows),
            "limit": limit, "offset": offset,
            "has_more": offset + len(rows) < total_available,
        },
        "limit": limit,
        "offset": offset,
    }


def run(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, AnnotationRunRequest)
    if body.type not in LANES:
        raise ApiError(400, "annotation_lane_unknown", "Annotation lane is unknown", audit=True)
    if body.type not in ENHANCEMENT_ALLOWED:
        raise ApiError(403, "annotation_lane_denied", "This data type is not approved for enhancement", audit=True)
    connection = context.connection()
    try:
        job, created = submit_job(connection, {
            "idempotency_key": context.request.headers.get("idempotency-key", ""),
            "job_type": "annotation.run", "lane": f"annotation.{body.type}",
            "lock_scope": f"lane:annotation:{body.type}", "payload": body.model_dump(),
            "priority": 90, "max_attempts": 1, "timeout_seconds": 1800,
        })
    finally:
        connection.close()
    return HandlerResult({"created": created, "run_id": str(job["job_id"]), "job": job, "status": "queued"}, 201 if created else 200)


def packet_preview(context: RequestContext) -> dict[str, object]:
    lane = str(context.request.query_params.get("type") or "").strip().lower()
    target = str(context.request.query_params.get("target_version") or ACTIVE_ANNOTATION_VERSION).lower()
    try:
        version_key = annotation_version_slot(target)
    except ValueError as exc:
        raise ApiError(400, "annotation_version_invalid", str(exc)) from exc
    if lane not in LANES:
        raise ApiError(400, "annotation_lane_unknown", "Annotation lane is unknown")
    row_id = str(context.request.query_params.get("row_id") or "").strip()
    if row_id:
        try:
            UUID(row_id)
        except ValueError as exc:
            raise ApiError(400, "annotation_row_id_invalid", "Annotation row ID must be a UUID") from exc
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT palimpsest_id,kind,title,summary,body_text,source_system,source_record_id,
                       event_at,captured_at,tags,links,metadata,
                       row_type_registry_id,source_lane_registry_id
                FROM palimpsest WHERE state='active' AND kind=ANY(%s)
                  AND (%s::uuid IS NULL OR palimpsest_id=%s::uuid)
                ORDER BY event_at DESC,palimpsest_id LIMIT 1
            """, (list(_father_kind_clause(lane)), row_id or None, row_id or None))
            row = cursor.fetchone()
        packet = build_packet(
            connection,lane,dict(row),
            Path(str(context.config.extensions.get("suite_root") or "")).resolve(),
        ) if row and lane in ENHANCEMENT_ALLOWED else {}
        content_mode = "visual" if packet.get("media_refs") else "text"
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT model.provider_model_id,model.context_size,model.capabilities
                FROM suite_annotation_model_choices_current choice
                JOIN suite_models model ON model.suite_model_id=choice.primary_model_id
                WHERE choice.lane_key=%s AND choice.version_key=%s AND choice.content_mode=%s
            """, (lane,version_key,content_mode))
            selected_model = cursor.fetchone()
        parts = prompt_parts(connection, lane, version_key) if lane in ENHANCEMENT_ALLOWED else {}
        connection.rollback()
    finally:
        connection.close()
    denied = lane not in ENHANCEMENT_ALLOWED
    evidence = dict(packet.get("evidence_counts") or {})
    model_id = str((selected_model or {}).get("provider_model_id") or "")
    key_ready = bool(_openrouter_api_key())
    media_ready = lane != "media" or int(evidence.get("media") or 0) > 0
    checks = [
        {"check":"father_row_exists","ok":bool(row),"detail":"One active Father object is available." if row else "No active Father object is available."},
        {"check":"dense_source_packet","ok":bool(row) and int(evidence.get("child_rows") or 0)>0,"detail":f"{int(evidence.get('child_rows') or 0)} Child detail rows are attached."},
        {"check":"media_resolves","ok":media_ready,"detail":f"{int(evidence.get('media') or 0)} media files resolve for this sample."},
        {"check":"prompt_present","ok":bool(parts.get("configured")),"detail":(
            f"{version_key.upper()} prompt is available from {parts.get('source') or 'PostgreSQL'}."
            if parts.get("configured") else f"No approved {version_key.upper()} prompt exists yet."
        )},
        {"check":"annotation_provider_present","ok":key_ready,"detail":"OpenRouter Wallet is connected." if key_ready else "Connect the OpenRouter Wallet first."},
        {"check":"primary_model_present","ok":bool(model_id),"detail":model_id or f"Choose a primary {content_mode} model."},
    ]
    ready = bool(row) and not denied and all(bool(item["ok"]) for item in checks)
    config = LANES.get(lane, {})
    packet_summary = {
        "schema_version": packet.get("schema_version"),
        "title": str((row or {}).get("title") or ""),
        "father_id": str((row or {}).get("palimpsest_id") or ""),
        "row_type": str((row or {}).get("kind") or ""),
        "source_type": str((row or {}).get("source_system") or ""),
        "data_id": str((row or {}).get("source_record_id") or ""),
        "mother_registry_id": str((row or {}).get("row_type_registry_id") or ""),
        "source_lane_registry_id": str((row or {}).get("source_lane_registry_id") or ""),
        "token_estimate": max(0, len(str(packet.get("text_body") or "")) // 4),
        "media_ref_count": int(evidence.get("media") or 0),
        "external_ref_count": len(packet.get("external_refs") or []),
        "raw_evidence_ref_count": int(evidence.get("child_rows") or 0),
        "nested_comment_count": 0,
        "child_counts": {lane: int(evidence.get("child_rows") or 0)},
        "repository_count": int(evidence.get("repositories") or 0),
        "earlier_meeting_count": int(evidence.get("earlier_meetings") or 0),
    }
    if packet and lane in ENHANCEMENT_ALLOWED:
        from backend.annotations.jobs import _planned_output_tokens, _provider_packets
        preview_output_tokens = _planned_output_tokens(
            lane, packet, dict(selected_model) if selected_model else None,
        )
        preview_calls = _provider_packets(
            lane,
            packet,
            model=dict(selected_model) if selected_model else None,
            system_prompt=str(parts.get("system_prompt") or ""),
            combined_prompt="\n\n".join((
                str(parts.get("general_prompt") or ""),
                str(parts.get("lane_prompt") or ""),
            )),
            output_tokens=preview_output_tokens,
        )
        packet_summary["planned_provider_call_count"] = len(preview_calls)
        # Kept for older clients until the page review closes this migration.
        packet_summary["lossless_fragment_count"] = len(preview_calls)
    return {"schema_version":"suite-annotation-packet-preview-v2","type":lane,
        "source_label":"source: palimpsest father","sample":({key:row.get(key) for key in
            ("palimpsest_id","kind","title","summary","source_system","source_record_id","event_at","captured_at")} if row else {}),
        "packet_summary":({**packet_summary,"evidence_counts":evidence,
            "repository_evidence":[{"repository":item.get("repository"),"available":item.get("available"),"code_executed":False} for item in packet.get("repository_evidence",[])],
            "earlier_meetings":[{"palimpsest_id":str(item.get("palimpsest_id") or ""),"title":item.get("title"),"event_at":item.get("event_at")} for item in packet.get("earlier_meeting_context",[])],
            "media_count":len(packet.get("media_refs",[]))} if packet else {}),
        "canonical_identity":{"row_id":str((row or {}).get("palimpsest_id") or ""),"father_id":str((row or {}).get("palimpsest_id") or ""),"data_id":str((row or {}).get("source_record_id") or ""),"row_type":str((row or {}).get("kind") or ""),"source_type":str((row or {}).get("source_system") or ""),"mother_registry_id":str((row or {}).get("row_type_registry_id") or "")},
        "target":{"title":str((row or {}).get("title") or "")},
        "model":model_id,
        "prompt":{"system":parts.get("system_prompt", ""),"general":parts.get("general_prompt", ""),"lane":parts.get("lane_prompt", "")},
        "output_contract":{"fixed_envelope_keys":["v","by","model","at","confidence","gist","type","tags","entities","safety","fields"],"common_enrichment_fields":list(COMMON_ENRICHMENT_FIELDS),"lane_fields":list(config.get("fields", [])),"label_field":config.get("label_field", "type"),"label_vocab":list(config.get("label_vocab", [])),"source_packet_policy":"Father identity plus approved Child evidence; no raw local paths are exposed in the UI.","relationship_policy":"Relationships stay separate from Annotation."},
        "packet_for_model":{"father_id":str((row or {}).get("palimpsest_id") or ""),"data_id":str((row or {}).get("source_record_id") or ""),"title":str((row or {}).get("title") or ""),"text_characters":len(str(packet.get("text_body") or "")),"evidence_counts":evidence,"repository_evidence":[{"repository":item.get("repository"),"available":item.get("available"),"code_executed":False} for item in packet.get("repository_evidence",[])]},
        "preflight":{"ready":ready,"blocker":"enhancement not approved" if denied else next((str(item["detail"]) for item in checks if not item["ok"]),""),"checks":checks},
        "prompt_parts": parts,
        "independent_versions":True,"target_version":version_key,
        "active_version":ACTIVE_ANNOTATION_VERSION,"prerequisites":[]}


def estimate(context: RequestContext) -> dict[str, object]:
    lane = str(context.request.query_params.get("type") or "").strip().lower()
    if lane not in ENHANCEMENT_ALLOWED:
        raise ApiError(403, "annotation_lane_denied", "This data type is not approved for enhancement")
    try:
        version_key = annotation_version_slot(
            context.request.query_params.get("target_version") or ACTIVE_ANNOTATION_VERSION
        )
    except ValueError as exc:
        raise ApiError(400, "annotation_version_invalid", str(exc)) from exc
    scope = str(context.request.query_params.get("scope") or "batch").strip().lower()
    if scope not in {"batch", "all"} or (scope == "all" and lane != "x"):
        raise ApiError(400, "annotation_estimate_scope_invalid", "Run-all pricing is available only for X")
    if scope == "all":
        raise ApiError(
            409,
            "annotation_full_quote_must_be_queued",
            "Use the X full-quote job so the complete no-spend check cannot time out.",
        )
    try:
        limit = 100_000 if scope == "all" else max(1, min(int(context.request.query_params.get("limit") or 1), 50))
    except ValueError as exc:
        raise ApiError(400, "annotation_estimate_limit_invalid", "Batch size must be a number from 1 to 50") from exc
    row_id = str(context.request.query_params.get("row_id") or "").strip()
    if row_id:
        try:
            UUID(row_id)
        except ValueError as exc:
            raise ApiError(400, "annotation_row_id_invalid", "Annotation row ID must be a UUID") from exc
    result = redis_first_read(
        context.config.extensions.get("redis_client"),
        key=cache_key(f"annotations.estimate.{lane}", {
            "type": lane, "target_version": version_key,
            "limit": limit, "row_id": row_id, "scope": scope,
            "estimator": "itemized-receipt-v2",
        }),
        loader=lambda: _estimate_from_postgres(
            context, lane, limit, row_id, version_key=version_key,
            allow_total_over_5=scope == "all"
        ),
        ttl_seconds=20,
    )
    if scope == "all":
        rows = list(result.get("rows") or [])
        return {
            **{key: value for key, value in result.items() if key != "rows"},
            "scope": "all_pending",
            "job_count": len(rows),
            "rows_sample": [
                {
                    "palimpsest_id": row.get("palimpsest_id"),
                    "content_modes": row.get("content_modes", []),
                    "fragment_count": row.get("fragment_count", 0),
                    "projected_cost_usd": row.get("projected_cost_usd", 0),
                }
                for row in rows[:5]
            ],
        }
    return result


def _estimate_from_postgres(
    context: RequestContext | None, lane: str, limit: int, row_id: str = "",
    *, version_key: str = ACTIVE_ANNOTATION_VERSION,
    allow_total_over_5: bool = False, connection_override: object | None = None,
    suite_root: Path | None = None, x_packet_options: object = None,
    wallet_limit_usd: float = 0.0,
) -> dict[str, object]:
    """Price exact Father packets without calling a paid provider."""

    # Imported at request time because the worker uses the route's lane policy.
    # This keeps the web boot graph acyclic while both surfaces share one formula.
    from backend.annotations.jobs import (
        _catalogue_cost,
        _historical_cost_profile,
        _planned_output_tokens,
        _provider_packets,
        _projected_fragment_cost,
        _projected_fragment_usage,
    )
    from backend.children._shared.annotation import _max_output_tokens

    owns_connection = connection_override is None
    if owns_connection:
        if context is None:
            raise RuntimeError("Annotation estimate requires a database connection")
        connection = context.connection()
    else:
        connection = connection_override
    rows: list[dict[str, object]] = []
    blockers: list[str] = []
    total = 0.0
    likely_total = 0.0
    maximum_total = 0.0
    packet_options = normalize_x_packet_options(x_packet_options) if lane == "x" else {}
    model_breakdown: dict[tuple[str, str], dict[str, object]] = {}
    historical_profiles: dict[tuple[str, str], dict[str, object]] = {}
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT p.palimpsest_id,p.kind,p.title,p.summary,p.body_text,p.source_system,
                       p.source_record_id,p.event_at,p.captured_at,p.tags,p.links,p.metadata
                FROM palimpsest p
                WHERE p.state='active' AND p.kind=ANY(%s)
                  AND (%s::uuid IS NULL OR p.palimpsest_id=%s::uuid)
                  AND NOT EXISTS (
                    SELECT 1 FROM annotation_versions_current a
                    WHERE a.palimpsest_id=p.palimpsest_id
                      AND a.lane_key=%s AND a.version_key=%s
                  )
                ORDER BY p.event_at DESC,p.palimpsest_id LIMIT %s
                """,
                (
                    list(_father_kind_clause(lane)), row_id or None, row_id or None,
                    lane, version_key, limit,
                ),
            )
            fathers = [dict(row) for row in cursor.fetchall()]
            cursor.execute(
                """
                SELECT choice.content_mode,model.suite_model_id,model.provider_model_id,
                       model.input_price_per_million,model.output_price_per_million,
                       model.currency,model.catalogue_checked_at,model.context_size,
                       model.capabilities
                FROM suite_annotation_model_choices_current choice
                JOIN suite_models model ON model.suite_model_id=choice.primary_model_id
                JOIN suite_model_maker_approvals_current maker
                  ON ltrim(lower(maker.model_maker),'~')=ltrim(lower(model.model_maker),'~')
                 AND maker.is_approved
                WHERE choice.lane_key=%s AND choice.version_key=%s
                """,
                (lane, version_key),
            )
            models = {str(row["content_mode"]): dict(row) for row in cursor.fetchall()}
        parts = prompt_parts(connection, lane, version_key)
        if not parts.get("configured"):
            blockers.append(f"No approved {version_key.upper()} prompt exists for this card.")
        system_prompt = str(parts.get("system_prompt") or "")
        combined_prompt = "\n\n".join((
            str(parts.get("general_prompt") or ""),
            str(parts.get("lane_prompt") or ""),
        ))
        root = (
            suite_root.resolve()
            if suite_root is not None
            else Path(str(context.config.extensions.get("suite_root") or "")).resolve()
        )
        for father in fathers:
            try:
                packet = build_packet(
                    connection, lane, father, root,
                    x_packet_options=packet_options if lane == "x" else None,
                )
            except Exception as exc:
                blockers.append(
                    f"Father {father['palimpsest_id']} packet failed the no-spend check: "
                    f"{type(exc).__name__}: {str(exc)[:180]}"
                )
                rows.append({
                    "palimpsest_id": str(father["palimpsest_id"]),
                    "title": str(father.get("title") or ""),
                    "content_modes": ["unavailable"],
                    "provider_model_ids": [],
                    "fragment_count": 0,
                    "projected_cost_usd": 0.0,
                    "evidence_counts": {},
                })
                connection.rollback()
                continue
            if lane == "media" and not packet.get("media_refs"):
                blockers.append("This Media object has no readable asset; repair its source before annotation.")
                rows.append({
                    "palimpsest_id": str(father["palimpsest_id"]),
                    "title": str(father.get("title") or ""),
                    "content_mode": "unavailable",
                    "fragment_count": 0,
                    "projected_cost_usd": 0.0,
                })
                continue
            try:
                single_mode = "visual" if packet.get("media_refs") else "text"
                planned_output_tokens = _planned_output_tokens(
                    lane, packet, models.get(single_mode),
                )
                fragments = _provider_packets(
                    lane,
                    packet,
                    model=models.get(single_mode),
                    system_prompt=system_prompt,
                    combined_prompt=combined_prompt,
                    output_tokens=planned_output_tokens,
                )
            except Exception as exc:
                blockers.append(
                    f"Father {father['palimpsest_id']} cannot be split without loss: "
                    f"{type(exc).__name__}: {str(exc)[:180]}"
                )
                rows.append({
                    "palimpsest_id": str(father["palimpsest_id"]),
                    "title": str(father.get("title") or ""),
                    "content_modes": ["unavailable"],
                    "provider_model_ids": [],
                    "fragment_count": 0,
                    "projected_cost_usd": 0.0,
                    "evidence_counts": dict(packet.get("evidence_counts") or {}),
                })
                continue
            if lane == "x" and int((packet.get("evidence_counts") or {}).get("video_frame_failures") or 0):
                blockers.append(
                    "At least one retained X video could not produce its required frame sheet; "
                    "repair that video before spending."
                )
            # Repository evidence is archive-first with a disposable, read-only
            # GitHub fallback.  A deleted/private repository remains honest URL
            # metadata, but it does not prevent the rest of an X packet from
            # being quoted or annotated.
            output_tokens = min(
                planned_output_tokens,
                12_000 if len(fragments) > 1 else planned_output_tokens,
            )
            item_cost = 0.0
            item_likely_cost = 0.0
            item_maximum_cost = 0.0
            item_modes: set[str] = set()
            item_models: set[str] = set()
            item_multipliers: list[float] = []
            missing_mode = False
            for fragment in fragments:
                content_mode = "visual" if fragment.get("media_refs") else "text"
                item_modes.add(content_mode)
                model = models.get(content_mode)
                if model is None:
                    blockers.append(f"Choose an approved {content_mode} model for this card.")
                    missing_mode = True
                    continue
                profile_key = (content_mode, str(model["provider_model_id"]))
                profile = historical_profiles.get(profile_key)
                if profile is None:
                    profile = _historical_cost_profile(
                        connection, model, lane=lane, content_mode=content_mode,
                    )
                    historical_profiles[profile_key] = profile
                max_output_tokens = output_tokens
                usage = _projected_fragment_usage(
                    lane=lane, fragment=fragment, system_prompt=system_prompt,
                    combined_prompt=combined_prompt, output_tokens=max_output_tokens,
                )
                input_tokens = int(usage["input_tokens"])
                samples = int(profile.get("sample_count") or 0)
                sample_input = max(1, int(profile.get("input_tokens_p50") or input_tokens))
                scale = min(1.5, max(0.65, (input_tokens / sample_input) ** 0.35))
                if samples >= 3:
                    likely_output = min(
                        max_output_tokens,
                        max(800, int(round(float(profile.get("output_tokens_p50") or 0) * scale))),
                    )
                    conservative_output = min(
                        max_output_tokens,
                        max(likely_output, int(round(float(profile.get("output_tokens_p90") or 0) * scale))),
                    )
                elif content_mode == "visual":
                    likely_output = min(max_output_tokens, max(1_800, int(input_tokens * 0.40)))
                    conservative_output = min(max_output_tokens, max(4_000, int(input_tokens * 0.80)))
                else:
                    likely_output = min(max_output_tokens, max(2_500, int(input_tokens * 0.65)))
                    conservative_output = min(max_output_tokens, max(6_000, input_tokens))
                likely_multiplier = max(1.0, float(profile.get("observed_cost_ratio_p50") or 1.0))
                conservative_multiplier = max(
                    1.25, float(profile.get("observed_cost_ratio_p90") or 1.0) * 1.10,
                )
                maximum_multiplier = max(
                    conservative_multiplier,
                    float(profile.get("observed_cost_ratio_max") or 1.0) * 1.15,
                )
                likely_cost = _catalogue_cost(model, {
                    "input_tokens": input_tokens, "output_tokens": likely_output,
                }) * likely_multiplier
                conservative_cost = _catalogue_cost(model, {
                    "input_tokens": input_tokens, "output_tokens": conservative_output,
                }) * conservative_multiplier
                maximum_cost = _projected_fragment_cost(
                    model,
                    lane=lane,
                    fragment=fragment,
                    system_prompt=system_prompt,
                    combined_prompt=combined_prompt,
                    output_tokens=max_output_tokens,
                    multiplier=maximum_multiplier,
                )
                item_multipliers.append(maximum_multiplier)
                item_models.add(str(model["provider_model_id"]))
                item_likely_cost += likely_cost
                item_cost += conservative_cost
                item_maximum_cost += maximum_cost
                bucket = model_breakdown.setdefault(profile_key, {
                    "content_mode": content_mode,
                    "provider_model_id": str(model["provider_model_id"]),
                    "currency": str(model.get("currency") or "USD"),
                    "input_price_per_million": float(model.get("input_price_per_million") or 0),
                    "output_price_per_million": float(model.get("output_price_per_million") or 0),
                    "catalogue_checked_at": (
                        model.get("catalogue_checked_at").isoformat()
                        if hasattr(model.get("catalogue_checked_at"), "isoformat")
                        else str(model.get("catalogue_checked_at") or "")
                    ),
                    "call_count": 0,
                    "input_tokens": 0,
                    "likely_output_tokens": 0,
                    "conservative_output_tokens": 0,
                    "maximum_output_tokens": 0,
                    "catalogue_input_cost_usd": 0.0,
                    "catalogue_likely_output_cost_usd": 0.0,
                    "catalogue_conservative_output_cost_usd": 0.0,
                    "catalogue_maximum_output_cost_usd": 0.0,
                    "likely_cost_usd": 0.0,
                    "conservative_cost_usd": 0.0,
                    "maximum_cost_usd": 0.0,
                    "historical_profile": profile,
                })
                bucket["call_count"] = int(bucket["call_count"]) + 1
                bucket["input_tokens"] = int(bucket["input_tokens"]) + input_tokens
                bucket["likely_output_tokens"] = int(bucket["likely_output_tokens"]) + likely_output
                bucket["conservative_output_tokens"] = int(bucket["conservative_output_tokens"]) + conservative_output
                bucket["maximum_output_tokens"] = int(bucket["maximum_output_tokens"]) + max_output_tokens
                input_base = input_tokens * float(model.get("input_price_per_million") or 0) / 1_000_000
                bucket["catalogue_input_cost_usd"] = float(bucket["catalogue_input_cost_usd"]) + input_base
                bucket["catalogue_likely_output_cost_usd"] = float(bucket["catalogue_likely_output_cost_usd"]) + likely_output * float(model.get("output_price_per_million") or 0) / 1_000_000
                bucket["catalogue_conservative_output_cost_usd"] = float(bucket["catalogue_conservative_output_cost_usd"]) + conservative_output * float(model.get("output_price_per_million") or 0) / 1_000_000
                bucket["catalogue_maximum_output_cost_usd"] = float(bucket["catalogue_maximum_output_cost_usd"]) + max_output_tokens * float(model.get("output_price_per_million") or 0) / 1_000_000
                bucket["likely_cost_usd"] = float(bucket["likely_cost_usd"]) + likely_cost
                bucket["conservative_cost_usd"] = float(bucket["conservative_cost_usd"]) + conservative_cost
                bucket["maximum_cost_usd"] = float(bucket["maximum_cost_usd"]) + maximum_cost
            if missing_mode:
                item_cost = 0.0
                item_likely_cost = 0.0
                item_maximum_cost = 0.0
            if item_maximum_cost > 5:
                blockers.append(
                    "At least one X Father packet exceeds the $5 per-item safety ceiling; "
                    "split or repair that packet before a full campaign."
                )
            total += item_cost
            likely_total += item_likely_cost
            maximum_total += item_maximum_cost
            rows.append({
                "palimpsest_id": str(father["palimpsest_id"]),
                "title": str(father.get("title") or ""),
                "content_modes": sorted(item_modes),
                "provider_model_ids": sorted(item_models),
                "fragment_count": len(fragments),
                "likely_cost_usd": round(item_likely_cost, 8),
                "projected_cost_usd": round(item_cost, 8),
                "maximum_cost_usd": round(item_maximum_cost, 8),
                "cost_safety_multiplier": round(max(item_multipliers, default=1.0), 3),
                "evidence_counts": dict(packet.get("evidence_counts") or {}),
            })
        connection.rollback()
    finally:
        if owns_connection:
            connection.close()
        else:
            connection.rollback()

    if not rows:
        blockers.append(f"No pending {version_key.upper()} Father objects are available for this batch.")
    unique_blockers = list(dict.fromkeys(blockers))
    recommended_budget = math.ceil(maximum_total * 100) / 100 if maximum_total else 0.0
    if recommended_budget > 5 and not allow_total_over_5:
        unique_blockers.append("This batch is above the $5 per-run safety ceiling. Choose fewer rows.")
    quote_payload = {
        "type": lane,
        "version": version_key,
        "x_packet_options": packet_options,
        "rows": [
            {
                "palimpsest_id": row.get("palimpsest_id"),
                "content_modes": row.get("content_modes", []),
                "provider_model_ids": row.get("provider_model_ids", []),
                "fragment_count": row.get("fragment_count", 0),
                "likely_cost_usd": row.get("likely_cost_usd", 0),
                "projected_cost_usd": row.get("projected_cost_usd", 0),
                "maximum_cost_usd": row.get("maximum_cost_usd", 0),
                "evidence_counts": row.get("evidence_counts", {}),
            }
            for row in rows
        ],
    }
    quote_id = hashlib.sha256(
        json.dumps(quote_payload, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    evidence_totals: dict[str, int] = {}
    for row in rows:
        for key, value in dict(row.get("evidence_counts") or {}).items():
            try:
                evidence_totals[str(key)] = evidence_totals.get(str(key), 0) + int(value or 0)
            except (TypeError, ValueError):
                continue
    snapshot_ids = sorted(str(row.get("palimpsest_id") or "") for row in rows)
    snapshot_hash = hashlib.sha256("\n".join(snapshot_ids).encode("utf-8")).hexdigest()
    snapshot_at = datetime.now(UTC).isoformat()
    affordable_rows = 0
    affordable_cost = 0.0
    if wallet_limit_usd > 0:
        for row in rows:
            row_cost = float(row.get("maximum_cost_usd") or row.get("projected_cost_usd") or 0)
            if row_cost <= 0 or affordable_cost + row_cost > wallet_limit_usd:
                break
            affordable_cost += row_cost
            affordable_rows += 1
        if recommended_budget > wallet_limit_usd:
            unique_blockers.append(
                f"The safe ${recommended_budget:.2f} ceiling is above the ${wallet_limit_usd:.2f} "
                f"wallet limit. Re-quote at most {affordable_rows} newest Father rows or change the evidence/model choices."
            )
    receipt_models: list[dict[str, object]] = []
    for bucket in model_breakdown.values():
        rounded = dict(bucket)
        for key in (
            "catalogue_input_cost_usd", "catalogue_likely_output_cost_usd",
            "catalogue_conservative_output_cost_usd", "catalogue_maximum_output_cost_usd",
            "likely_cost_usd", "conservative_cost_usd", "maximum_cost_usd",
        ):
            rounded[key] = round(float(rounded.get(key) or 0), 8)
        base_likely = float(rounded["catalogue_input_cost_usd"]) + float(rounded["catalogue_likely_output_cost_usd"])
        base_conservative = float(rounded["catalogue_input_cost_usd"]) + float(rounded["catalogue_conservative_output_cost_usd"])
        base_maximum = float(rounded["catalogue_input_cost_usd"]) + float(rounded["catalogue_maximum_output_cost_usd"])
        rounded["historical_calibration_usd"] = round(float(rounded["likely_cost_usd"]) - base_likely, 8)
        rounded["conservative_adjustment_usd"] = round(float(rounded["conservative_cost_usd"]) - base_conservative, 8)
        rounded["maximum_adjustment_usd"] = round(float(rounded["maximum_cost_usd"]) - base_maximum, 8)
        rounded["safety_headroom_usd"] = round(float(rounded["maximum_cost_usd"]) - float(rounded["likely_cost_usd"]), 8)
        receipt_models.append(rounded)
    return {
        "schema_version": "suite-annotation-estimate-v1",
        "type": lane,
        "source_label": "source: palimpsest father",
        "requested_rows": limit,
        "priced_rows": len(rows),
        "fragment_count": sum(int(row.get("fragment_count") or 0) for row in rows),
        "content_modes": sorted({mode for row in rows for mode in row.get("content_modes", []) if mode}),
        "likely_cost_usd": round(likely_total, 8),
        "projected_cost_usd": round(total, 8),
        "maximum_cost_usd": round(maximum_total, 8),
        "recommended_budget_usd": round(recommended_budget, 2),
        "cost_breakdown": {
            "method": "historical receipts plus current catalogue prices",
            "likely_label": "historical likely",
            "projected_label": "conservative planning estimate",
            "maximum_label": "absolute output-token ceiling",
            "models": sorted(receipt_models, key=lambda item: (str(item.get("content_mode")), str(item.get("provider_model_id")))),
            "wallet_limit_usd": round(max(0.0, wallet_limit_usd), 8),
            "affordable_father_count": affordable_rows,
            "affordable_projected_cost_usd": round(affordable_cost, 8),
            "assumptions": [
                "Input tokens are calculated from the exact frozen packet and active prompts.",
                "Likely and conservative output tokens use deduplicated successful receipts for the same lane and model when at least three exist.",
                "Models without enough receipts use a clearly labelled catalogue fallback.",
                "The maximum keeps the model output cap and worst observed provider-to-catalogue ratio; it is not the likely bill.",
            ],
        },
        "quote_id": quote_id,
        "snapshot_at": snapshot_at,
        "snapshot_father_count": len(snapshot_ids),
        "snapshot_father_ids_sha256": snapshot_hash,
        "ready": not unique_blockers,
        "blockers": unique_blockers,
        "rows": rows,
        "provider_call_made": False,
        "evidence_totals": evidence_totals,
        "x_packet_options": packet_options,
    }


def _public_quote(job_id: str, status: str, result: object, last_error: str = "") -> dict[str, object]:
    safe = dict(result) if isinstance(result, dict) else {}
    safe.pop("rows", None)
    return {
        "schema_version": "suite-annotation-quote-status-v1",
        "quote_job_id": job_id,
        "status": status,
        "ready": status == "succeeded" and bool(safe.get("ready")),
        "provider_call_made": False,
        "error": "The complete X no-spend check failed." if status == "dead_letter" and last_error else "",
        **safe,
    }


def request_quote(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, AnnotationQuoteRequest)
    connection = context.connection()
    try:
        job, created = submit_job(connection, {
            "idempotency_key": context.request.headers.get("idempotency-key", ""),
            "job_type": "annotation.quote",
            "lane": "annotation.x.quote",
            "lock_scope": "lane:annotation:x:quote",
            "payload": {
                "type": "x", "target_version": "v3", "scope": "all_pending",
                "max_rows": body.max_rows,
                "wallet_limit_usd": body.wallet_limit_usd,
                "x_packet_options": body.packet_options.model_dump(),
            },
            "priority": 96,
            "max_attempts": 1,
            "timeout_seconds": 900,
        })
    finally:
        connection.close()
    return HandlerResult({
        "created": created,
        "quote_job_id": str(job["job_id"]),
        "status": str(job["status"]),
        "provider_call_made": False,
    }, 201 if created else 200)


def quote_status(context: RequestContext) -> dict[str, object]:
    try:
        quote_job_id = str(UUID(str(context.request.path_params.get("quote_job_id") or "")))
    except ValueError as exc:
        raise ApiError(404, "annotation_quote_not_found", "Annotation quote was not found") from exc
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """SELECT status::text AS status,result,last_error
                   FROM suite_jobs WHERE job_id=%s AND job_type='annotation.quote'""",
                (quote_job_id,),
            )
            row = cursor.fetchone()
        connection.rollback()
    finally:
        connection.close()
    if row is None:
        raise ApiError(404, "annotation_quote_not_found", "Annotation quote was not found")
    return _public_quote(quote_job_id, str(row["status"]), row.get("result"), str(row.get("last_error") or ""))


def run_campaign(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, AnnotationCampaignRequest)
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """SELECT status::text AS status,result,completed_at
                   FROM suite_jobs WHERE job_id=%s AND job_type='annotation.quote'""",
                (body.quote_job_id,),
            )
            quote_job = cursor.fetchone()
        connection.rollback()
    finally:
        connection.close()
    if quote_job is None or str(quote_job["status"]) != "succeeded":
        raise ApiError(409, "annotation_quote_not_ready", "Finish the complete no-spend X check first", audit=True)
    completed_at = quote_job.get("completed_at")
    if completed_at is None or datetime.now(UTC) - completed_at > timedelta(minutes=10):
        raise ApiError(409, "annotation_quote_expired", "The X quote is older than ten minutes. Review a fresh quote.", audit=True)
    quote = dict(quote_job.get("result") or {})
    if not bool(quote.get("ready")):
        raise ApiError(
            409, "annotation_campaign_not_ready",
            str((quote.get("blockers") or ["X Annotation quote is not ready"])[0]), audit=True,
        )
    priced_rows = int(quote.get("priced_rows") or 0)
    projected_cost = round(float(quote.get("projected_cost_usd") or 0), 8)
    if (
        str(quote.get("quote_id") or "") != body.quote_id
        or priced_rows != body.expected_pending
        or abs(projected_cost - round(body.expected_cost_usd, 8)) > 0.00000001
    ):
        raise ApiError(
            409, "annotation_campaign_quote_changed",
            "X data, models, prompts, or price changed. Review the refreshed quote before queueing.",
            audit=True,
        )
    items = [
        {
            "palimpsest_id": str(row.get("palimpsest_id") or ""),
            "projected_cost_usd": float(row.get("projected_cost_usd") or 0),
            "maximum_cost_usd": float(row.get("maximum_cost_usd") or row.get("projected_cost_usd") or 0),
        }
        for row in quote.get("rows", [])
    ]
    connection = context.connection()
    try:
        job, created = submit_job(connection, {
            "idempotency_key": context.request.headers.get("idempotency-key", ""),
            "job_type": "annotation.campaign",
            "lane": "annotation.x.campaign",
            "lock_scope": "lane:annotation:x:campaign",
            "payload": {
                "type": "x",
                "target_version": "v3",
                "campaign_key": body.quote_id,
                "quote_id": body.quote_id,
                "quote_job_id": body.quote_job_id,
                "snapshot_at": quote.get("snapshot_at"),
                "snapshot_father_count": quote.get("snapshot_father_count"),
                "snapshot_father_ids_sha256": quote.get("snapshot_father_ids_sha256"),
                "projected_cost_usd": projected_cost,
                "maximum_cost_usd": float(quote.get("maximum_cost_usd") or projected_cost),
                "x_packet_options": normalize_x_packet_options(quote.get("x_packet_options")),
                "items": items,
            },
            "priority": 95,
            "max_attempts": 3,
            "timeout_seconds": 900,
        })
    finally:
        connection.close()
    return HandlerResult({
        "created": created,
        "campaign_id": str(job["job_id"]),
        "status": str(job["status"]),
        "planned_items": priced_rows,
        "snapshot_at": quote.get("snapshot_at"),
        "snapshot_father_count": quote.get("snapshot_father_count"),
        "snapshot_father_ids_sha256": quote.get("snapshot_father_ids_sha256"),
        "projected_cost_usd": projected_cost,
        "provider_calls_made": 0,
    }, 201 if created else 200)


def campaign_status(context: RequestContext) -> dict[str, object]:
    try:
        campaign_id = str(UUID(str(context.request.path_params.get("campaign_id") or "")))
    except ValueError as exc:
        raise ApiError(404, "annotation_campaign_not_found", "Annotation campaign was not found") from exc
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """SELECT status::text AS status,payload,result,created_at,completed_at
                   FROM suite_jobs WHERE job_id=%s AND job_type='annotation.campaign'""",
                (campaign_id,),
            )
            campaign = cursor.fetchone()
            if campaign is None:
                raise ApiError(404, "annotation_campaign_not_found", "Annotation campaign was not found")
            campaign_key = str((campaign.get("payload") or {}).get("campaign_key") or "")
            cursor.execute(
                """SELECT status::text AS status,count(*) AS count,
                          COALESCE(sum(CASE WHEN status='succeeded'
                            THEN (result->>'spend_usd')::numeric ELSE 0 END),0) AS spend
                   FROM suite_jobs
                   WHERE job_type='annotation.run' AND payload->>'campaign_key'=%s
                   GROUP BY status""",
                (campaign_key,),
            )
            counts = {str(row["status"]): int(row["count"]) for row in cursor.fetchall()}
            cursor.execute(
                """SELECT COALESCE(sum(CASE WHEN status='succeeded'
                            THEN (result->>'spend_usd')::numeric ELSE 0 END),0) AS spend
                   FROM suite_jobs
                   WHERE job_type='annotation.run' AND payload->>'campaign_key'=%s""",
                (campaign_key,),
            )
            spend = float(cursor.fetchone()["spend"] or 0)
        connection.rollback()
    finally:
        connection.close()
    result = campaign.get("result") if isinstance(campaign.get("result"), dict) else {}
    planned = int(result.get("planned_items") or len((campaign.get("payload") or {}).get("items") or []))
    terminal = counts.get("succeeded", 0) + counts.get("dead_letter", 0) + counts.get("cancelled", 0)
    payload = dict(campaign.get("payload") or {})
    return {
        "schema_version": "suite-annotation-campaign-status-v1",
        "campaign_id": campaign_id,
        "status": str(campaign["status"]),
        "planned_items": planned,
        "queued_items": sum(counts.values()),
        "status_counts": counts,
        "completed_items": counts.get("succeeded", 0),
        "failed_items": counts.get("dead_letter", 0),
        "complete": sum(counts.values()) == planned and terminal == planned,
        "spend_usd": round(spend, 8),
        "created_at": campaign.get("created_at"),
        "completed_at": campaign.get("completed_at"),
        "snapshot_at": payload.get("snapshot_at"),
        "snapshot_father_count": payload.get("snapshot_father_count"),
        "snapshot_father_ids_sha256": payload.get("snapshot_father_ids_sha256"),
    }


def candidates(context: RequestContext) -> dict[str, object]:
    lane = str(context.request.query_params.get("type") or "").strip().lower()
    target = str(context.request.query_params.get("target_version") or ACTIVE_ANNOTATION_VERSION).lower()
    try:
        version_key = annotation_version_slot(target)
    except ValueError as exc:
        raise ApiError(400, "annotation_version_invalid", str(exc)) from exc
    if lane not in LANES:
        raise ApiError(400, "annotation_lane_unknown", "Annotation lane is unknown")
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""SELECT count(*) AS total FROM palimpsest p
                WHERE p.state='active' AND p.kind=ANY(%s) AND NOT EXISTS(
                  SELECT 1 FROM annotation_versions_current a
                  WHERE a.palimpsest_id=p.palimpsest_id AND a.lane_key=%s AND a.version_key=%s)""",
                (list(_father_kind_clause(lane)),lane,version_key))
            count=int(cursor.fetchone()["total"])
        connection.rollback()
    finally: connection.close()
    return {"type":lane,"target_version":version_key,"candidate_count":count,"stale":count,"weak":0,"rows":[]}


def prompts(context: RequestContext) -> dict[str, object]:
    lane = str(context.request.query_params.get("lane") or "").strip().lower()
    version_key = str(context.request.query_params.get("version_key") or ACTIVE_ANNOTATION_VERSION).strip().lower()
    if lane not in ENHANCEMENT_ALLOWED:
        raise ApiError(403, "annotation_lane_denied", "This data type is not approved for enhancement")
    try:
        version_key = annotation_version_slot(version_key)
    except ValueError as exc:
        raise ApiError(400, "annotation_version_invalid", str(exc)) from exc
    connection = context.connection()
    try:
        current = prompt_parts(connection, lane, version_key)
    finally:
        connection.close()
    return {"schema_version":"suite-annotation-prompt-parts-v2","lane":lane,"version_key":version_key,
        "parts":current,"parts_are_separate":True}


def update_prompts(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, AnnotationPromptUpdateRequest)
    if body.lane not in ENHANCEMENT_ALLOWED:
        raise ApiError(403, "annotation_lane_denied", "This data type is not approved for enhancement", audit=True)
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"annotation-prompt:{body.lane}:{body.version_key}",))
            cursor.execute("""SELECT coalesce(max(prompt_version),0) AS version
                FROM suite_annotation_prompt_versions WHERE lane_key=%s AND version_key=%s""", (body.lane,body.version_key))
            version = int(cursor.fetchone()["version"]) + 1
            cursor.execute("""SELECT agentops_id FROM agentops
                WHERE logical_key='suite.approval.annotation-minimal-prompts'
                ORDER BY version DESC LIMIT 1""")
            approval = cursor.fetchone()
            if approval is None:
                raise ApiError(409,"annotation_prompt_approval_missing","Prompt approval is missing",audit=True)
            canonical = "\n\n".join((body.system_prompt, body.general_prompt, body.lane_prompt))
            digest = hashlib.sha256(canonical.encode()).hexdigest()
            prompt_id = stable_uuid("servant.annotation.prompt", body.lane, body.version_key, version)
            cursor.execute("""INSERT INTO suite_annotation_prompt_versions(
                annotation_prompt_version_id,lane_key,version_key,prompt_version,system_prompt,
                general_prompt,lane_prompt,prompt_hash,change_note,idempotency_key,
                approval_agentops_id) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (prompt_id,body.lane,body.version_key,version,body.system_prompt,body.general_prompt,
                 body.lane_prompt,digest,body.change_note,
                 context.request.headers.get("idempotency-key",""),approval["agentops_id"]))
        connection.commit()
    except ApiError:
        connection.rollback(); raise
    except Exception:
        connection.rollback(); raise
    finally:
        connection.close()
    redis = context.config.extensions.get("redis_client")
    from ..read_cache import invalidate_read_namespace
    invalidate_read_namespace(redis,"annotations.static")
    invalidate_read_namespace(redis,f"annotations.estimate.{body.lane}")
    return HandlerResult({"saved":True,"lane":body.lane,"version_key":body.version_key,
        "prompt_version":version,"prompt_hash":digest},201)


def model_choices(context: RequestContext) -> dict[str, object]:
    if context.request.query_params:
        raise ApiError(400, "invalid_annotation_model_choice_request", "model choices take no filters")
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT choice.lane_key,choice.version_key,choice.content_mode,choice.revision,
                       primary_model.provider_model_id AS primary_model_id,
                       backup_model.provider_model_id AS backup_model_id,
                       choice.approval_agentops_id,choice.created_at
                FROM suite_annotation_model_choices_current choice
                JOIN suite_models primary_model ON primary_model.suite_model_id=choice.primary_model_id
                LEFT JOIN suite_models backup_model ON backup_model.suite_model_id=choice.backup_model_id
                WHERE choice.version_key=ANY(%s)
                ORDER BY choice.lane_key,choice.version_key,choice.content_mode
            """, (list(RUNNABLE_ANNOTATION_VERSIONS),))
            rows = [dict(row) for row in cursor.fetchall()]
        connection.rollback()
        return {"rows": rows, "scope": "card_version_content_mode"}
    finally:
        connection.close()


def update_model_choice(context: RequestContext) -> HandlerResult:
    body = context.body
    assert isinstance(body, AnnotationModelChoiceUpdateRequest)
    if body.lane_key not in ENHANCEMENT_ALLOWED:
        raise ApiError(403, "annotation_lane_denied", "This data type is not approved for enhancement", audit=True)
    if body.content_mode == "visual" and not bool(LANES[body.lane_key].get("multimodal")):
        raise ApiError(400, "annotation_visual_not_used", "This card does not use a visual model", audit=True)
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            selected: dict[str, object] = {}
            for role, provider_model_id in (("primary", body.primary_model_id), ("backup", body.backup_model_id)):
                if not provider_model_id:
                    continue
                cursor.execute("""
                    SELECT model.suite_model_id,model.provider_model_id,model.model_maker,
                           model.input_modalities,model.output_modalities
                    FROM suite_models model
                    JOIN suite_model_maker_approvals_current maker
                      ON ltrim(lower(maker.model_maker),'~')=ltrim(lower(model.model_maker),'~')
                     AND maker.is_approved
                    WHERE model.api_provider='openrouter' AND model.availability='available'
                      AND model.provider_model_id=%s AND 'text'=ANY(model.output_modalities)
                """, (provider_model_id,))
                model = cursor.fetchone()
                if model is None:
                    raise ApiError(400, "annotation_model_company_not_approved", "The model company is not approved", audit=True)
                inputs = {str(value).lower() for value in model["input_modalities"]}
                sees_images = bool(inputs & {"image", "images", "vision"})
                if body.content_mode == "text" and ("text" not in inputs or sees_images):
                    raise ApiError(400, "annotation_text_model_invalid", "Choose a text-only model", audit=True)
                if body.content_mode == "visual" and not sees_images:
                    raise ApiError(400, "annotation_visual_model_invalid", "Choose a model that can see images", audit=True)
                selected[role] = model
            if body.backup_model_id and body.backup_model_id == body.primary_model_id:
                raise ApiError(400, "annotation_backup_matches_primary", "Backup must differ from primary", audit=True)
            cursor.execute("""
                SELECT agentops_id FROM agentops
                WHERE logical_key='suite.approval.annotation-card-model-routing'
                ORDER BY version DESC LIMIT 1
            """)
            approval = cursor.fetchone()
            if approval is None:
                raise ApiError(409, "annotation_card_model_approval_missing", "Card model routing approval is missing", audit=True)
            cursor.execute("""
                SELECT annotation_model_choice_version_id,revision
                FROM suite_annotation_model_choice_versions
                WHERE lane_key=%s AND version_key=%s AND content_mode=%s
                ORDER BY revision DESC LIMIT 1 FOR UPDATE
            """, (body.lane_key, body.version_key, body.content_mode))
            previous = cursor.fetchone()
            revision = int(previous["revision"]) + 1 if previous else 1
            choice_id = stable_uuid("servant.annotation.model-choice", body.lane_key,
                                    body.version_key, body.content_mode, revision)
            cursor.execute("""
                INSERT INTO suite_annotation_model_choice_versions(
                  annotation_model_choice_version_id,lane_key,version_key,content_mode,
                  revision,primary_model_id,backup_model_id,approval_agentops_id,
                  idempotency_key,supersedes_annotation_model_choice_version_id
                ) VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (choice_id,body.lane_key,body.version_key,body.content_mode,revision,
                  selected["primary"]["suite_model_id"],
                  selected.get("backup",{}).get("suite_model_id") if selected.get("backup") else None,
                  approval["agentops_id"],context.request.headers.get("idempotency-key",""),
                  previous["annotation_model_choice_version_id"] if previous else None))
        connection.commit()
    except ApiError:
        connection.rollback(); raise
    except Exception:
        connection.rollback(); raise
    finally:
        connection.close()
    from ..read_cache import invalidate_read_namespace
    invalidate_read_namespace(context.config.extensions.get("redis_client"), "annotations.static")
    invalidate_read_namespace(
        context.config.extensions.get("redis_client"),
        f"annotations.estimate.{body.lane_key}",
    )
    return HandlerResult({"saved":True,"lane_key":body.lane_key,"version_key":body.version_key,
        "content_mode":body.content_mode,"revision":revision,"primary_model_id":body.primary_model_id,
        "backup_model_id":body.backup_model_id},201)


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="annotations.overview", method="GET", path="/v2/annotations/overview",
        module="annotations", handler=overview, mutation=False, scopes=(), auth_required=False,
        response_schema="suite-annotation-overview-v2", description="Redis-first Father Annotation overview.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.prompts.get", method="GET", path="/v2/annotations/prompts",
        module="annotations", handler=prompts, mutation=False, scopes=(), auth_required=False,
        response_schema="suite-annotation-prompt-parts-v1", description="Read separate System, General, and data-type prompts.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.prompts.update", method="POST", path="/v2/annotations/prompts",
        module="annotations", handler=update_prompts, mutation=True, scopes=("admin",),
        request_model=AnnotationPromptUpdateRequest,response_schema="suite-annotation-prompt-parts-v1",
        idempotency_required=True,confirmation_required=True,
        description="Append one approved three-part Annotation prompt version.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.versions.list", method="GET",
        path="/v2/annotations/versions", module="annotations",
        handler=versions, mutation=False, scopes=(), auth_required=False,
        response_schema="suite-annotation-history-v1",
        description="Read-only recovered history plus active V3 dense extraction results.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.runs.create", method="POST", path="/v2/annotations/runs",
        module="annotations", handler=run, mutation=True, scopes=("admin", "jobs.write"),
        request_model=AnnotationRunRequest, response_schema="job", idempotency_required=True,
        confirmation_required=True, description="Queue one independent V1, V2, or V3 Annotation run through Kafka.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.quotes.create", method="POST", path="/v2/annotations/quotes",
        module="annotations", handler=request_quote, mutation=True, scopes=("admin", "jobs.write"),
        request_model=AnnotationQuoteRequest, response_schema="suite-annotation-quote-job-v1",
        idempotency_required=True, confirmation_required=True,
        description="Queue a complete no-provider X packet and cost check without blocking a phone request.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.quotes.status", method="GET",
        path="/v2/annotations/quotes/{quote_job_id}", module="annotations",
        handler=quote_status, mutation=False, scopes=(), auth_required=False,
        response_schema="suite-annotation-quote-status-v1",
        description="Read a sanitized complete X no-spend quote without exposing job payloads.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.campaigns.create", method="POST", path="/v2/annotations/campaigns",
        module="annotations", handler=run_campaign, mutation=True, scopes=("admin", "jobs.write", "spend"),
        request_model=AnnotationCampaignRequest, response_schema="suite-annotation-campaign-v1",
        idempotency_required=True, confirmation_required=True,
        description="After an exact user-confirmed quote, queue every pending X Father as its own bounded Kafka job.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.campaigns.status", method="GET",
        path="/v2/annotations/campaigns/{campaign_id}", module="annotations",
        handler=campaign_status, mutation=False, scopes=(), auth_required=False,
        response_schema="suite-annotation-campaign-status-v1",
        description="Read live aggregate status for one X Annotation campaign without exposing job payloads.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.packet.preview", method="GET", path="/v2/annotations/packet-preview",
        module="annotations", handler=packet_preview, mutation=False, scopes=(), auth_required=False,
        response_schema="suite-annotation-packet-preview-v2", description="Read one safe Father packet preview.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.estimate", method="GET", path="/v2/annotations/estimate",
        module="annotations", handler=estimate, mutation=False, scopes=(), auth_required=False,
        response_schema="suite-annotation-estimate-v1",
        description="Price the exact next Father Annotation packets without a provider call.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.candidates.list", method="GET", path="/v2/annotations/candidates",
        module="annotations", handler=candidates, mutation=False, scopes=(), auth_required=False,
        response_schema="suite-annotation-candidates-v1", description="Count independent-version candidates.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.model-choices.list", method="GET", path="/v2/annotations/model-choices",
        module="annotations", handler=model_choices, mutation=False, scopes=(), auth_required=False,
        response_schema="suite-annotation-model-choices-v1",
        description="V3 card and text-or-visual Annotation model choices.",
    ))
    registry.register(RouteSpec(
        route_id="annotations.model-choices.update", method="POST", path="/v2/annotations/model-choices",
        module="annotations", handler=update_model_choice, mutation=True, scopes=("admin",),
        request_model=AnnotationModelChoiceUpdateRequest,
        response_schema="suite-annotation-model-choice-update-v1", idempotency_required=True,
        confirmation_required=True, description="Save one user-selected V3 card/content-mode model choice.",
    ))
