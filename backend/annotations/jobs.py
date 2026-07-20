"""Kafka worker for independent Annotation versions.

The proven prompt and provider code stays in the restored legacy engine.  This
module only supplies the PostgreSQL Father packet and append-only servant writes.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping

from psycopg2.extras import Json, RealDictCursor

from backend.api_v2.routes.annotations import ENHANCEMENT_DENIED, _father_kind_clause
from backend.annotations.chunking import merge_fragment_annotations, split_text_packet
from backend.annotations.prompts import annotation_version_slot, prompt_parts
from backend.annotations.packets import build_packet
from backend.children._shared.annotation import (
    LANES, OpenRouterAnnotationResponseError, _annotation_response_format, _call_openrouter_annotation,
    _openrouter_api_key, _max_output_tokens,
)
from backend.db.ids import stable_uuid


def _slot(value: object) -> str:
    try:
        return annotation_version_slot(value)
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc


def _catalogue_cost(model: Mapping[str, Any], usage: Mapping[str, Any]) -> float:
    """Calculate from the provider-neutral servant catalogue used by the chosen card."""

    input_tokens = int(usage.get("input_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or 0)
    input_rate = float(model.get("input_price_per_million") or 0)
    output_rate = float(model.get("output_price_per_million") or 0)
    return (input_tokens * input_rate + output_tokens * output_rate) / 1_000_000


def _actual_cost(model: Mapping[str, Any], usage: Mapping[str, Any]) -> tuple[float, str]:
    reported = usage.get("provider_reported_cost")
    if isinstance(reported, (int, float)) and not isinstance(reported, bool) and float(reported) >= 0:
        return float(reported), "openrouter response usage.cost"
    return _catalogue_cost(model, usage), "suite_models catalogue price at call time"


def _cost_safety_multiplier(connection: Any, model: Mapping[str, Any]) -> float:
    """Calibrate catalogue estimates against recent provider-reported receipts."""

    input_rate = float(model.get("input_price_per_million") or 0)
    output_rate = float(model.get("output_price_per_million") or 0)
    if input_rate <= 0 and output_rate <= 0:
        return 5.0
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT max(cost_amount / NULLIF(
                (input_tokens * %s + output_tokens * %s) / 1000000.0, 0
            ))
            FROM (
                SELECT input_tokens, output_tokens, cost_amount
                FROM model_call_receipts
                WHERE suite_model_id=%s AND status='succeeded' AND cost_amount>0
                ORDER BY created_at DESC LIMIT 25
            ) recent
            """,
            (input_rate, output_rate, model["suite_model_id"]),
        )
        observed = cursor.fetchone()[0]
    connection.rollback()
    return min(10.0, max(1.25, float(observed or 1.0) * 1.15))


def _projected_fragment_cost(
    model: Mapping[str, Any], *, lane: str, fragment: Mapping[str, Any],
    system_prompt: str, combined_prompt: str, output_tokens: int, multiplier: float,
) -> float:
    usage = _projected_fragment_usage(
        lane=lane, fragment=fragment, system_prompt=system_prompt,
        combined_prompt=combined_prompt, output_tokens=output_tokens,
    )
    return _catalogue_cost(model, usage) * multiplier


def _projected_fragment_usage(
    *, lane: str, fragment: Mapping[str, Any], system_prompt: str,
    combined_prompt: str, output_tokens: int,
) -> dict[str, int]:
    directive = _fragment_coverage_directive(lane, fragment)
    schema_chars = len(json.dumps(_annotation_response_format(lane), sort_keys=True))
    request_chars = (
        len(json.dumps(fragment, sort_keys=True, default=str))
        + len(system_prompt) + len(combined_prompt) + len(directive) + schema_chars
    )
    return {
        "input_tokens": max(1, (request_chars + 3) // 4),
        "output_tokens": output_tokens,
    }


def _provider_packets(
    lane: str,
    packet: Mapping[str, Any],
    *,
    model: Mapping[str, Any] | None,
    system_prompt: str,
    combined_prompt: str,
    output_tokens: int,
) -> list[dict[str, Any]]:
    """Plan provider calls from the selected model's real context window.

    An X Father object is one multimodal request by default: all text,
    comments, repository evidence, and media travel together.  The legacy
    bounded splitter is only a last resort when the exact combined request
    would exceed the chosen model's recorded context window.
    """

    whole = dict(packet)
    if lane in {"x", "aichats"}:
        context_size = int((model or {}).get("context_size") or 0)
        usage = _projected_fragment_usage(
            lane=lane,
            fragment=whole,
            system_prompt=system_prompt,
            combined_prompt=combined_prompt,
            output_tokens=output_tokens,
        )
        if context_size <= 0 or int(usage["input_tokens"]) + output_tokens <= context_size:
            return [whole]
        return split_text_packet(lane, packet)
    return [whole]


def _planned_output_tokens(
    lane: str,
    packet: Mapping[str, Any],
    model: Mapping[str, Any] | None,
) -> int:
    """Choose one honest completion ceiling for both quoting and execution.

    Most X objects fit comfortably in one combined multimodal call.  A small
    post should not inherit the maximum allowance needed by a long thread, but
    it also must not be trapped at the old 16k ceiling.  The selected model's
    catalogue limit always wins when it is lower.
    """

    lane_default = _max_output_tokens(lane)
    if lane != "x":
        target = lane_default
    else:
        counts = packet.get("evidence_counts")
        counts = counts if isinstance(counts, Mapping) else {}
        comment_count = int(counts.get("comments") or counts.get("comment_rows") or 0)
        media_count = int(counts.get("media") or len(packet.get("media_refs") or []))
        repository_count = int(
            counts.get("repositories") or len(packet.get("repository_evidence") or [])
        )
        text_chars = len(str(packet.get("text_body") or ""))
        rich_packet = (
            comment_count > 12
            or media_count > 4
            or repository_count > 1
            or text_chars > 40_000
        )
        target = 32_000 if rich_packet else 24_000

    capabilities = (model or {}).get("capabilities")
    capabilities = capabilities if isinstance(capabilities, Mapping) else {}
    model_limit = int(
        capabilities.get("max_completion_tokens")
        or (model or {}).get("max_completion_tokens")
        or 0
    )
    return max(1, min(target, model_limit)) if model_limit > 0 else target


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(len(ordered) - 1, lower + 1)
    share = position - lower
    return ordered[lower] * (1 - share) + ordered[upper] * share


def _historical_cost_profile(
    connection: Any, model: Mapping[str, Any], *, lane: str, content_mode: str,
) -> dict[str, Any]:
    """Deduplicated real receipts used only to make the no-spend quote less naive."""

    gate = "annotation_visual" if content_mode == "visual" else "annotation_text"
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT input_tokens,output_tokens,cost_amount,created_at,metadata
            FROM model_call_receipts
            WHERE suite_model_id=%s AND gate_key=%s AND status='succeeded'
              AND output_tokens>0 AND metadata->>'annotation_lane'=%s
            ORDER BY created_at DESC LIMIT 100
            """,
            (model["suite_model_id"], gate, lane),
        )
        raw_rows = [dict(row) for row in cursor.fetchall()]
    connection.rollback()
    deduplicated: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in raw_rows:
        metadata = row.get("metadata") if isinstance(row.get("metadata"), Mapping) else {}
        key = (
            str(metadata.get("source_packet_hash") or row.get("created_at") or ""),
            str(metadata.get("fragment_index") or "1"),
        )
        if key in seen:
            continue
        seen.add(key)
        deduplicated.append(row)
    inputs = [float(row.get("input_tokens") or 0) for row in deduplicated]
    outputs = [float(row.get("output_tokens") or 0) for row in deduplicated]
    ratios: list[float] = []
    input_rate = float(model.get("input_price_per_million") or 0)
    output_rate = float(model.get("output_price_per_million") or 0)
    for row in deduplicated:
        metadata = row.get("metadata") if isinstance(row.get("metadata"), Mapping) else {}
        if not str(metadata.get("cost_source") or "").startswith("openrouter response"):
            continue
        catalogue = (
            int(row.get("input_tokens") or 0) * input_rate
            + int(row.get("output_tokens") or 0) * output_rate
        ) / 1_000_000
        if catalogue > 0 and float(row.get("cost_amount") or 0) > 0:
            ratios.append(float(row["cost_amount"]) / catalogue)
    return {
        "sample_count": len(deduplicated),
        "provider_cost_sample_count": len(ratios),
        "input_tokens_p50": int(round(_percentile(inputs, 0.50))),
        "input_tokens_p90": int(round(_percentile(inputs, 0.90))),
        "output_tokens_p50": int(round(_percentile(outputs, 0.50))),
        "output_tokens_p90": int(round(_percentile(outputs, 0.90))),
        "observed_cost_ratio_p50": round(_percentile(ratios, 0.50), 4) if ratios else 1.0,
        "observed_cost_ratio_p90": round(_percentile(ratios, 0.90), 4) if ratios else 1.0,
        "observed_cost_ratio_max": round(max(ratios), 4) if ratios else 1.0,
        "basis": "deduplicated model receipts" if deduplicated else "catalogue fallback",
    }


def _fragment_coverage_directive(lane: str, fragment: Mapping[str, Any]) -> str:
    """Make the exact evidence anchors impossible to mistake for optional prose."""

    manifest = fragment.get("fragment_manifest") if isinstance(fragment.get("fragment_manifest"), Mapping) else {}
    if lane == "x":
        if manifest.get("evidence_kind") == "x_post_and_comments":
            start = int(manifest.get("evidence_start") or 0)
            end = int(manifest.get("evidence_end") or -1)
            anchor_numbers = list(range(start, end + 1))
        else:
            anchor_numbers = sorted({
                int(match.group(1))
                for match in re.finditer(r"(?m)^\[(\d+)\]\s", str(fragment.get("text_body") or ""))
            })
        anchors = [f"[{value}]" for value in anchor_numbers]
        if anchors:
            return (
                "REQUIRED SOURCE COVERAGE FOR THIS X FATHER ITEM:\n"
                "Before completing the JSON, fields.comment_evidence MUST contain one separate "
                "string for every anchor below. Each string MUST start with its exact anchor. "
                "Do not merge, renumber, skip, or treat any comment as unimportant. If a comment "
                "adds no new claim, still record that fact.\nRequired anchors: " + ", ".join(anchors)
            )
    if lane == "aichats":
        anchors = [
            str(row.get("evidence_anchor") or row.get("message_id") or "").strip()
            for row in fragment.get("child_detail", [])
            if isinstance(row, Mapping)
            and str(row.get("evidence_anchor") or row.get("message_id") or "").strip()
        ]
        if anchors:
            return (
                "REQUIRED SOURCE COVERAGE FOR THIS FRAGMENT:\n"
                "Before completing the JSON, fields.message_evidence MUST contain one separate "
                "string for every anchor below. Each string MUST start with the exact anchor in "
                "square brackets. Do not merge, shorten, or skip any user or assistant message.\n"
                "Required anchors: " + ", ".join(f"[{value}]" for value in anchors)
            )
    if lane == "meetings":
        current = str(fragment.get("current_meeting_id") or fragment.get("father_id") or "").strip()
        if current:
            return (
                "MEETING APPEND-ONLY GATE:\n"
                "fields.timeline_entries must contain only new entries for the current meeting. "
                f"Every entry must begin exactly '[new:{current}]'. Existing timeline entries are read-only "
                "context and must not be repeated, edited, reordered, or returned."
            )
    return ""


def _fragment_coverage_failure(
    lane: str, fragment: Mapping[str, Any], envelope: Mapping[str, Any]
) -> str:
    """Return a concise failure when required source anchors are absent."""

    fields = envelope.get("fields") if isinstance(envelope.get("fields"), Mapping) else {}
    manifest = fragment.get("fragment_manifest") if isinstance(fragment.get("fragment_manifest"), Mapping) else {}
    if lane == "x":
        if manifest.get("evidence_kind") == "x_post_and_comments":
            expected = set(range(int(manifest.get("evidence_start") or 0), int(manifest.get("evidence_end") or -1) + 1))
        else:
            expected = {
                int(match.group(1))
                for match in re.finditer(r"(?m)^\[(\d+)\]\s", str(fragment.get("text_body") or ""))
            }
        values = fields.get("comment_evidence") if isinstance(fields.get("comment_evidence"), list) else []
        observed = {
            int(match.group(1))
            for value in values
            if (match := re.match(r"^\[(\d+)\]", str(value).strip()))
        }
        missing = sorted(expected - observed)
        if missing:
            return "missing_comment_anchors:" + ",".join(str(value) for value in missing)
    if lane == "aichats":
        rows = [row for row in fragment.get("child_detail", []) if isinstance(row, Mapping)]
        expected = {
            str(row.get("evidence_anchor") or row.get("message_id") or "").strip()
            for row in rows
            if str(row.get("evidence_anchor") or row.get("message_id") or "").strip()
        }
        values = fields.get("message_evidence") if isinstance(fields.get("message_evidence"), list) else []
        observed = {
            match.group(1)
            for value in values
            if (match := re.match(r"^\[([^\]]+)\]", str(value).strip()))
        }
        missing = sorted(expected - observed)
        if missing:
            return "missing_message_anchors:" + ",".join(missing[:12])
    if lane == "meetings":
        current = str(fragment.get("current_meeting_id") or fragment.get("father_id") or "").strip()
        values = fields.get("timeline_entries") if isinstance(fields.get("timeline_entries"), list) else []
        prefix = f"[new:{current}]"
        if not current or not values:
            return "missing_current_meeting_timeline_entries"
        if any(not str(value).strip().startswith(prefix) for value in values):
            return "meeting_timeline_entry_not_current_append"
        prior_entry_bodies = {
            re.sub(r"^\[new:[^\]]+\]\s*", "", str(entry).strip())
            for row in fragment.get("existing_timeline", [])
            if isinstance(row, Mapping)
            for entry in (row.get("timeline_entries") if isinstance(row.get("timeline_entries"), list) else [])
            if str(entry).strip()
        }
        new_entry_bodies = {
            re.sub(r"^\[new:[^\]]+\]\s*", "", str(value).strip())
            for value in values
        }
        if any(body and body in new_entry_bodies for body in prior_entry_bodies):
            return "meeting_response_repeated_read_only_timeline_id"
    return ""


def _record_model_call(
    connection: Any, *, job_id: str, model: Mapping[str, Any], lane: str, slot: str,
    gate: str, request_hash: str, source_packet_hash: str,
    fragment_index: int, fragment_count: int, started: datetime,
    completed_at: datetime, latency_ms: int, usage: Mapping[str, Any],
    status: str, failure_code: str = "",
) -> str:
    """Append one actual provider-call receipt immediately.

    Fragment receipts remain durable even if a later fragment fails, so a paid
    call can never disappear behind a failed aggregate annotation.
    """

    receipt_id = stable_uuid(
        "servant.model_call", "openrouter", job_id, request_hash, lane, slot,
        fragment_index, fragment_count, started.isoformat(),
    )
    cost, cost_source = _actual_cost(model, usage) if usage else (0.0, "failed call before usage")
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO model_call_receipts(
              model_call_receipt_id,suite_model_id,api_provider,provider_model_id,
              provider_request_id,gate_key,request_hash,input_tokens,output_tokens,total_tokens,
              cost_amount,currency,latency_ms,status,failure_code,started_at,completed_at,metadata
            ) VALUES (%s,%s,'openrouter',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (model_call_receipt_id) DO NOTHING
            """,
            (
                receipt_id, model["suite_model_id"], model["provider_model_id"],
                str(usage.get("provider_request_id") or ""), gate,
                request_hash, int(usage.get("input_tokens") or 0),
                int(usage.get("output_tokens") or 0), int(usage.get("total_tokens") or 0),
                cost, str(model.get("currency") or "USD"), latency_ms, status,
                failure_code[:240], started, completed_at,
                Json({
                    "annotation_lane": lane,
                    "annotation_version": slot,
                    "content_mode": "visual" if gate == "annotation_visual" else "text",
                    "job_id": job_id,
                    "fragment_index": fragment_index,
                    "fragment_count": fragment_count,
                    "source_packet_hash": source_packet_hash,
                    "cost_source": cost_source,
                    "finish_reason": str(usage.get("finish_reason") or ""),
                    "reasoning_tokens": int(usage.get("reasoning_tokens") or 0),
                    "input_price_per_million": str(model.get("input_price_per_million") or 0),
                    "output_price_per_million": str(model.get("output_price_per_million") or 0),
                }),
            ),
    )
    connection.commit()
    return str(receipt_id)


def _coerce_fragment_count(value: Any) -> int:
    try:
        count = int(value)
    except (TypeError, ValueError):
        return 0
    return count if count >= 0 else 0


def run(connection: Any, payload: Mapping[str, Any], context: Any) -> dict[str, Any]:
    lane = str(payload.get("type") or "").lower()
    if lane not in LANES or lane in ENHANCEMENT_DENIED:
        raise RuntimeError("Annotation lane is not approved")
    limit = max(1, min(int(payload.get("limit") or 1), 50))
    slot = _slot(payload.get("target_version"))
    validate_only = bool(payload.get("validate_only"))
    budget_usd = max(0.0, float(payload.get("budget_usd") or 0.25))
    x_packet_options = payload.get("x_packet_options") if isinstance(payload.get("x_packet_options"), Mapping) else None
    kinds = list(_father_kind_clause(lane))
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("""
            SELECT annotation_contract_id FROM suite_annotation_contract_versions
            WHERE lane_key=%s AND version_key=%s LIMIT 1
        """, (lane, slot))
        contract = cursor.fetchone()
        if contract is None:
            raise RuntimeError(
                f"No approved {slot.upper()} Annotation contract exists for {lane}; "
                "the worker will not self-approve a paid lane"
            )
        cursor.execute("""
            SELECT annotation_contract_id FROM suite_annotation_contract_versions
            WHERE lane_key=%s AND version_key=%s
        """, (lane, slot))
        contract_id = cursor.fetchone()["annotation_contract_id"]
        row_ids = [str(value) for value in payload.get("row_ids", []) if str(value)]
        cursor.execute("""
            SELECT p.palimpsest_id,p.kind,p.title,p.summary,p.body_text,p.source_system,
                   p.source_record_id,p.event_at,p.captured_at,p.tags,p.links,p.metadata
            FROM palimpsest p
            WHERE p.state='active' AND p.kind=ANY(%s)
              AND (%s::uuid[]='{}'::uuid[] OR p.palimpsest_id=ANY(%s::uuid[]))
              AND NOT EXISTS (
                SELECT 1 FROM annotation_versions_current a
                WHERE a.palimpsest_id=p.palimpsest_id AND a.lane_key=%s AND a.version_key=%s
              )
            ORDER BY p.event_at DESC,p.palimpsest_id LIMIT %s
        """, (kinds, row_ids, row_ids, lane, slot, limit))
        fathers = [dict(row) for row in cursor.fetchall()]
        choice_models: dict[str, dict[str, Any]] = {}
        if not validate_only:
            cursor.execute("""
                SELECT choice.content_mode,
                       primary_model.suite_model_id,primary_model.provider_model_id,
                       primary_model.input_price_per_million,
                       primary_model.output_price_per_million,primary_model.currency,
                       primary_model.context_size,primary_model.capabilities,
                       backup_model.suite_model_id AS backup_suite_model_id,
                       backup_model.provider_model_id AS backup_provider_model_id,
                       backup_model.input_price_per_million AS backup_input_price_per_million,
                       backup_model.output_price_per_million AS backup_output_price_per_million,
                       backup_model.currency AS backup_currency,
                       backup_model.context_size AS backup_context_size,
                       backup_model.capabilities AS backup_capabilities
                FROM suite_annotation_model_choices_current choice
                JOIN suite_models primary_model ON primary_model.suite_model_id=choice.primary_model_id
                JOIN suite_model_maker_approvals_current maker
                  ON ltrim(lower(maker.model_maker),'~')=ltrim(lower(primary_model.model_maker),'~')
                 AND maker.is_approved
                LEFT JOIN suite_models backup_model ON backup_model.suite_model_id=choice.backup_model_id
                WHERE choice.lane_key=%s AND choice.version_key=%s
            """, (lane, slot))
            for raw in cursor.fetchall():
                row = dict(raw)
                backup = None
                if row.get("backup_suite_model_id"):
                    backup = {
                        "suite_model_id": row["backup_suite_model_id"],
                        "provider_model_id": row["backup_provider_model_id"],
                        "input_price_per_million": row["backup_input_price_per_million"],
                        "output_price_per_million": row["backup_output_price_per_million"],
                        "currency": row["backup_currency"],
                        "context_size": row["backup_context_size"],
                        "capabilities": row["backup_capabilities"],
                    }
                choice_models[str(row["content_mode"])] = {
                    "primary": {
                        "suite_model_id": row["suite_model_id"],
                        "provider_model_id": row["provider_model_id"],
                        "input_price_per_million": row["input_price_per_million"],
                        "output_price_per_million": row["output_price_per_million"],
                        "currency": row["currency"],
                        "context_size": row["context_size"],
                        "capabilities": row["capabilities"],
                    },
                    "backup": backup,
                }
        validation_packet = None
        if validate_only and fathers:
            validation_packet = build_packet(
                connection, lane, fathers[0],
                Path(os.environ.get("SUITE_ROOT") or ".").resolve(),
                x_packet_options=x_packet_options if lane == "x" else None,
            )
    connection.rollback()
    if validate_only:
        return {
            "validated": True,
            "lane": lane,
            "version": slot,
            "candidate_rows": len(fathers),
            "packet_schema": (validation_packet or {}).get("schema_version", ""),
            "evidence_counts": (validation_packet or {}).get("evidence_counts", {}),
            "cache_namespace": "annotations",
        }
    key = _openrouter_api_key()
    if not key:
        raise RuntimeError("OpenRouter Wallet key is not configured")
    completed: list[str] = []
    total_cost = 0.0
    parts = prompt_parts(connection, lane, slot)
    if not bool(parts.get("configured")):
        raise RuntimeError(f"No approved {slot.upper()} prompt exists for this Annotation card")
    system_prompt = str(parts["system_prompt"])
    combined_prompt = "\n\n".join((str(parts["general_prompt"]), str(parts["lane_prompt"])))
    connection.rollback()
    for index, father in enumerate(fathers, start=1):
        context.raise_if_cancelled()
        fragment_count = 0
        packet = build_packet(
            connection, lane, father,
            Path(os.environ.get("SUITE_ROOT") or ".").resolve(),
            x_packet_options=x_packet_options if lane == "x" else None,
        )
        if lane == "media" and not packet.get("media_refs"):
            raise RuntimeError(
                "This Media object has no readable asset; repair its source before annotation"
            )
        packet_hash = hashlib.sha256(json.dumps(packet, sort_keys=True, default=str).encode()).hexdigest()
        single_mode = "visual" if packet.get("media_refs") else "text"
        single_selection = choice_models.get(single_mode)
        single_model = dict(single_selection["primary"]) if single_selection else None
        planned_output_tokens = _planned_output_tokens(lane, packet, single_model)
        fragments = _provider_packets(
            lane,
            packet,
            model=single_model,
            system_prompt=system_prompt,
            combined_prompt=combined_prompt,
            output_tokens=planned_output_tokens,
        )
        fragment_count = _coerce_fragment_count(len(fragments))
        fragment_count_value = fragment_count
        fragment_output_tokens = min(
            planned_output_tokens,
            12_000 if fragment_count > 1 else planned_output_tokens,
        )
        fragment_plans: list[dict[str, Any]] = []
        for fragment in fragments:
            content_mode = "visual" if fragment.get("media_refs") else "text"
            selection = choice_models.get(content_mode)
            if selection is None:
                raise RuntimeError(
                    f"No approved {content_mode} model is selected for this card and version"
                )
            model = dict(selection["primary"])
            multiplier = _cost_safety_multiplier(connection, model)
            fragment_plans.append({
                "fragment": fragment,
                "content_mode": content_mode,
                "model": model,
                "backup_model": selection.get("backup"),
                "gate": "annotation_visual" if content_mode == "visual" else "annotation_text",
                "cost_safety_multiplier": multiplier,
                "projected_cost": _projected_fragment_cost(
                    model, lane=lane, fragment=fragment,
                    system_prompt=system_prompt, combined_prompt=combined_prompt,
                    output_tokens=fragment_output_tokens, multiplier=multiplier,
                ),
            })
        projected_costs = [float(plan["projected_cost"]) for plan in fragment_plans]
        projected_cost = sum(projected_costs)
        content_modes = sorted({str(plan["content_mode"]) for plan in fragment_plans})
        model_ids = sorted({str(plan["model"]["provider_model_id"]) for plan in fragment_plans})
        cost_multipliers = [float(plan["cost_safety_multiplier"]) for plan in fragment_plans]
        if total_cost + projected_cost > budget_usd:
            raise RuntimeError(
                f"Projected Annotation cost exceeds the run budget: "
                f"${total_cost + projected_cost:.6f} > ${budget_usd:.6f}"
            )
        connection.rollback()
        context.progress("annotation.item_started", {
            "lane": lane,
            "version": slot,
            "item_number": index,
            "planned_items": len(fathers),
            "father_id": str(father["palimpsest_id"]),
            "data_id": str(father.get("source_record_id") or ""),
            "title": str(father.get("title") or "")[:180],
            "models": model_ids,
            "content_modes": content_modes,
            "fragment_count": fragment_count_value,
            "evidence_counts": dict(packet.get("evidence_counts") or {}),
            "projected_cost_usd": round(projected_cost, 8),
            "cost_safety_multiplier": round(max(cost_multipliers, default=1.0), 3),
        })
        item_tick = time.monotonic()
        item_cost = 0.0
        fragment_envelopes: list[dict[str, Any]] = []
        receipt_ids: list[str] = []
        fragment_hashes: list[str] = []
        completed_at = datetime.now(UTC)
        for fragment_index, plan in enumerate(fragment_plans, start=1):
            context.raise_if_cancelled()
            fragment = dict(plan["fragment"])
            model = dict(plan["model"])
            backup_model = dict(plan["backup_model"]) if plan.get("backup_model") else None
            gate = str(plan["gate"])
            content_mode = str(plan["content_mode"])
            next_projection = projected_costs[fragment_index - 1]
            if total_cost + next_projection > budget_usd:
                raise RuntimeError(
                    "Projected next Annotation fragment exceeds the remaining run budget: "
                    f"${total_cost + next_projection:.6f} > ${budget_usd:.6f}"
                )
            fragment_hash = hashlib.sha256(
                json.dumps(fragment, sort_keys=True, default=str).encode()
            ).hexdigest()
            fragment_hashes.append(fragment_hash)
            started = datetime.now(UTC)
            fragment_tick = time.monotonic()
            coverage_directive = _fragment_coverage_directive(lane, fragment)
            fragment_prompt = "\n\n".join(
                value for value in (combined_prompt, coverage_directive) if value
            )
            try:
                fragment_envelope, usage, _model_ms = _call_openrouter_annotation(
                    api_key=key, model=str(model["provider_model_id"]), type_key=lane,
                    packet=fragment, prompt=fragment_prompt, system_prompt=system_prompt,
                    max_tokens=fragment_output_tokens,
                )
            except Exception as primary_error:
                completed_at = datetime.now(UTC)
                failure_usage = (
                    primary_error.usage
                    if isinstance(primary_error, OpenRouterAnnotationResponseError)
                    else {}
                )
                receipt_ids.append(_record_model_call(
                    connection, job_id=str(context.job_id), model=model, lane=lane, slot=slot, gate=gate,
                    request_hash=fragment_hash, source_packet_hash=packet_hash,
                    fragment_index=fragment_index, fragment_count=fragment_count_value,
                    started=started, completed_at=completed_at,
                    latency_ms=int((time.monotonic() - fragment_tick) * 1000),
                    usage=failure_usage, status="failed",
                    failure_code=f"{type(primary_error).__name__}: {primary_error}",
                ))
                context.progress("annotation.fragment_failed", {
                    "lane": lane, "version": slot,
                    "father_id": str(father["palimpsest_id"]),
                    "fragment_index": fragment_index,
                    "fragment_count": fragment_count_value,
                    "model": str(model["provider_model_id"]),
                    "content_mode": content_mode,
                })
                if backup_model is None:
                    raise
                fallback_projected = _projected_fragment_cost(
                    backup_model, lane=lane, fragment=fragment,
                    system_prompt=system_prompt, combined_prompt=combined_prompt,
                    output_tokens=fragment_output_tokens, multiplier=1.25,
                )
                if total_cost + fallback_projected > budget_usd:
                    raise RuntimeError(
                        "Primary Annotation model failed and the approved backup would exceed "
                        f"this job's wallet-safe budget: ${total_cost + fallback_projected:.6f} > ${budget_usd:.6f}"
                    ) from primary_error
                context.progress("annotation.fragment_fallback", {
                    "lane": lane, "version": slot,
                    "father_id": str(father["palimpsest_id"]),
                    "fragment_index": fragment_index,
                    "fragment_count": fragment_count_value,
                    "primary_model": str(model["provider_model_id"]),
                    "backup_model": str(backup_model["provider_model_id"]),
                })
                model = backup_model
                started = datetime.now(UTC)
                fragment_tick = time.monotonic()
                try:
                    fragment_envelope, usage, _model_ms = _call_openrouter_annotation(
                        api_key=key, model=str(model["provider_model_id"]), type_key=lane,
                        packet=fragment, prompt=fragment_prompt, system_prompt=system_prompt,
                        max_tokens=fragment_output_tokens,
                    )
                except Exception as backup_error:
                    completed_at = datetime.now(UTC)
                    failure_usage = (
                        backup_error.usage
                        if isinstance(backup_error, OpenRouterAnnotationResponseError)
                        else {}
                    )
                    receipt_ids.append(_record_model_call(
                        connection, job_id=str(context.job_id), model=model, lane=lane, slot=slot, gate=gate,
                        request_hash=fragment_hash, source_packet_hash=packet_hash,
                        fragment_index=fragment_index, fragment_count=fragment_count_value,
                        started=started, completed_at=completed_at,
                        latency_ms=int((time.monotonic() - fragment_tick) * 1000),
                        usage=failure_usage, status="failed",
                        failure_code=f"{type(backup_error).__name__}: {backup_error}",
                    ))
                    raise RuntimeError("Both approved Annotation models failed for this fragment") from backup_error
            completed_at = datetime.now(UTC)
            finish_reason = str(usage.get("finish_reason") or "").strip().lower()
            if finish_reason in {"length", "max_tokens", "max_output_tokens"}:
                receipt_ids.append(_record_model_call(
                    connection, job_id=str(context.job_id), model=model, lane=lane, slot=slot, gate=gate,
                    request_hash=fragment_hash, source_packet_hash=packet_hash,
                    fragment_index=fragment_index, fragment_count=fragment_count_value,
                    started=started, completed_at=completed_at,
                    latency_ms=int((time.monotonic() - fragment_tick) * 1000),
                    usage=usage, status="failed", failure_code="output_truncated",
                ))
                context.progress("annotation.fragment_failed", {
                    "lane": lane, "version": slot,
                    "father_id": str(father["palimpsest_id"]),
                    "fragment_index": fragment_index,
                    "fragment_count": fragment_count_value,
                    "model": str(model["provider_model_id"]),
                    "failure_code": "output_truncated",
                })
                raise RuntimeError(
                    "Annotation provider stopped at the output-token limit; refusing to store an incomplete result"
                )
            coverage_failure = _fragment_coverage_failure(lane, fragment, fragment_envelope)
            if coverage_failure:
                receipt_ids.append(_record_model_call(
                    connection, job_id=str(context.job_id), model=model, lane=lane, slot=slot, gate=gate,
                    request_hash=fragment_hash, source_packet_hash=packet_hash,
                    fragment_index=fragment_index, fragment_count=fragment_count_value,
                    started=started, completed_at=completed_at,
                    latency_ms=int((time.monotonic() - fragment_tick) * 1000),
                    usage=usage, status="failed", failure_code="coverage_incomplete",
                ))
                context.progress("annotation.fragment_failed", {
                    "lane": lane, "version": slot,
                    "father_id": str(father["palimpsest_id"]),
                    "fragment_index": fragment_index,
                    "fragment_count": fragment_count_value,
                    "model": str(model["provider_model_id"]),
                    "failure_code": "coverage_incomplete",
                    "coverage_failure": coverage_failure,
                })
                raise RuntimeError(
                    "Annotation response omitted required source anchors; refusing to store an incomplete result: "
                    + coverage_failure
                )
            fragment_cost, _cost_source = _actual_cost(model, usage)
            item_cost += fragment_cost
            total_cost += fragment_cost
            receipt_ids.append(_record_model_call(
                connection, job_id=str(context.job_id), model=model, lane=lane, slot=slot, gate=gate,
                request_hash=fragment_hash, source_packet_hash=packet_hash,
                fragment_index=fragment_index, fragment_count=fragment_count_value,
                started=started, completed_at=completed_at,
                latency_ms=int((time.monotonic() - fragment_tick) * 1000),
                usage=usage, status="succeeded",
            ))
            fragment_envelopes.append(fragment_envelope)
            context.progress("annotation.fragment_finished", {
                "lane": lane, "version": slot,
                "father_id": str(father["palimpsest_id"]),
                "fragment_index": fragment_index,
                "fragment_count": fragment_count_value,
                "model": str(model["provider_model_id"]),
                "cost_usd": round(fragment_cost, 8),
            })
        envelope = merge_fragment_annotations(
            lane, fragment_envelopes, source_packet_sha256=packet_hash,
        )
        annotation_id = stable_uuid("servant.annotation.version", father["palimpsest_id"], lane, slot, 1)
        envelope = {
            **envelope,
            "v": int(slot.removeprefix("v")),
            "by": "openrouter",
            "model": model_ids[0] if len(model_ids) == 1 else "mixed:" + ",".join(model_ids),
            "at": completed_at.isoformat(),
        }
        fields = envelope.get("fields") if isinstance(envelope.get("fields"), dict) else {}
        if lane == "x":
            fields["annotation_version"] = {
                "v1": "annotation-v1",
                "v2": "x-v2-dense-relational-20260703",
                "v3": "x-v3-dense-extraction-20260715",
            }[slot]
            envelope["fields"] = fields
        tags = [str(value)[:80] for value in envelope.get("tags", []) if str(value)][:100]
        labels = {"type": envelope.get("type", ""), "confidence": envelope.get("confidence", 0), "annotation_version": slot}
        with connection.cursor() as cursor:
            cursor.execute("""
                INSERT INTO annotation_versions(
                  annotation_version_id,palimpsest_id,annotation_contract_id,revision,
                  annotation,labels,tags,model_call_receipt_id,source_kind,idempotency_key,provenance
                ) VALUES (%s,%s,%s,1,%s,%s,%s,%s,'model_run',%s,%s)
                ON CONFLICT (idempotency_key) DO NOTHING
            """, (annotation_id, father["palimpsest_id"], contract_id, Json(envelope), Json(labels), tags,
                  receipt_ids[-1], f"annotation:{lane}:{slot}:{father['palimpsest_id']}:{packet_hash}",
                  Json({"source_packet_hash": packet_hash, "prompt_version": parts.get("prompt_version",0),
                        "prompt_hash": parts.get("prompt_hash",""), "independent": True,
                        "lossless_fragment_count": fragment_count_value,
                        "fragment_hashes": fragment_hashes,
                        "model_call_receipt_ids": receipt_ids,
                        "merge_policy": "deterministic_preserve_fragment_evidence"})))
        connection.commit()
        completed.append(str(father["palimpsest_id"]))
        context.progress("annotation.item_finished", {
            "lane": lane,
            "version": slot,
            "item_number": index,
            "planned_items": len(fathers),
            "father_id": str(father["palimpsest_id"]),
            "data_id": str(father.get("source_record_id") or ""),
            "title": str(father.get("title") or "")[:180],
            "models": model_ids,
            "content_modes": content_modes,
            "fragment_count": fragment_count_value,
            "cost_usd": round(item_cost, 8),
            "latency_ms": int((time.monotonic()-item_tick)*1000),
            "completed_items": len(completed),
        })
    return {"lane": lane, "version": slot, "annotated": len(completed), "spend_usd": round(total_cost, 8), "father_ids": completed, "cache_namespace": "annotations"}
