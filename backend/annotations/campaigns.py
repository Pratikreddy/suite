"""Bounded X Annotation campaign dispatcher.

The campaign job never calls a model.  It turns one explicitly confirmed,
exactly priced X quote into one idempotent Kafka job per Father so a failure on
one post cannot lose or replay the rest of the campaign.
"""

from __future__ import annotations

import math
from typing import Any, Mapping

from backend.jobs.repository import submit_job


def run(connection: Any, payload: Mapping[str, Any], context: Any) -> dict[str, Any]:
    if str(payload.get("type") or "") != "x" or str(payload.get("target_version") or "") != "v3":
        raise RuntimeError("Only the approved X V3 campaign may dispatch paid Annotation jobs")
    campaign_key = str(payload.get("campaign_key") or "").strip()
    raw_items = payload.get("items")
    if not campaign_key or not isinstance(raw_items, list) or not raw_items:
        raise RuntimeError("X Annotation campaign payload is incomplete")

    created = 0
    replayed = 0
    total = len(raw_items)
    packet_options = payload.get("x_packet_options") if isinstance(payload.get("x_packet_options"), Mapping) else {}
    context.progress("annotation.campaign_started", {
        "campaign_key": campaign_key,
        "planned_items": total,
        "type": "x",
        "version": "v3",
    })
    for index, raw in enumerate(raw_items, start=1):
        context.raise_if_cancelled()
        if not isinstance(raw, Mapping):
            raise RuntimeError("X Annotation campaign item is invalid")
        father_id = str(raw.get("palimpsest_id") or "").strip()
        projected = float(raw.get("projected_cost_usd") or 0)
        maximum = float(raw.get("maximum_cost_usd") or projected)
        # A free primary model produces a real, valid $0 quote.  It must still
        # become an individual durable job instead of being silently skipped.
        if not father_id or projected < 0 or maximum < 0 or maximum > 5:
            raise RuntimeError("X Annotation campaign item has an unsafe identity or cost")
        budget = min(5.0, math.ceil(maximum * 100) / 100)
        _job, was_created = submit_job(connection, {
            "idempotency_key": f"annotation:x:v3:{campaign_key[:24]}:{father_id.replace('-', '')[:32]}",
            "job_type": "annotation.run",
            "lane": "annotation.x",
            "lock_scope": "lane:annotation:x",
            "payload": {
                "type": "x",
                "mode": "real",
                "limit": 1,
                "target_version": "v3",
                "select": "pending",
                "save_as_version": True,
                "validate_only": False,
                "budget_usd": budget,
                "row_ids": [father_id],
                "campaign_key": campaign_key,
                "campaign_item_number": index,
                "campaign_item_count": total,
                "x_packet_options": dict(packet_options),
            },
            "priority": 90,
            # Paid calls are never automatically replayed. A failed Father is
            # visible as one failed child job while later items continue.
            "max_attempts": 1,
            "timeout_seconds": 1800,
        })
        created += int(was_created)
        replayed += int(not was_created)
        if index == total or index % 100 == 0:
            context.progress("annotation.campaign_queued", {
                "campaign_key": campaign_key,
                "queued_items": index,
                "planned_items": total,
            })
    return {
        "campaign_key": campaign_key,
        "planned_items": total,
        "created_jobs": created,
        "idempotent_existing_jobs": replayed,
        "provider_calls_made": 0,
        "cache_namespace": "annotations",
    }
