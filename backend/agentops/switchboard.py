"""Approved Agent Ops task -> short Switchboard Child/Father projection."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from backend.collectors.contracts import NormalizedRecord
from backend.collectors.registry import LANES
from backend.collectors.service import _insert_child
from backend.db.ids import palimpsest_id, stable_uuid
from backend.projection import ChildIdentity, FatherProjection, project_child
from backend.projection.contracts import sha256_json


def _short(value: str, limit: int = 500) -> str:
    plain = re.sub(r"[`*_>#\[\]()]", " ", str(value or ""))
    return re.sub(r"\s+", " ", plain).strip()[:limit]


def sync_agentops_task(connection: Any, entry: Any) -> str:
    """Write one immutable Switchboard version inside the Agent Ops transaction."""

    if str(entry.entry_type) != "task":
        return "not_applicable"
    spec = LANES["switchboard"]
    event_at = datetime.fromisoformat(str(entry.effective_at).replace("Z", "+00:00"))
    source_record_id = str(entry.logical_key)
    version = int(entry.version)
    father_id = palimpsest_id(
        spec.row_type_registry_id, spec.source_lane_registry_id, source_record_id
    )
    child_id = stable_uuid(
        "collector.child", spec.lane, spec.row_type_registry_id,
        spec.source_lane_registry_id, source_record_id, version,
    )
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT status_to FROM switchboard
            WHERE source_lane_id='agentops_control' AND source_record_id=%s
              AND source_version < %s
            ORDER BY source_version DESC LIMIT 1
            """,
            (source_record_id, version),
        )
        prior = cursor.fetchone()
    prior_status = str(prior["status_to"] if isinstance(prior, dict) else prior[0]) if prior else ""
    summary = _short(entry.content_markdown)
    details = {
        "agentops_id": str(entry.agentops_id),
        "agentops_logical_key": source_record_id,
        "agentops_version": version,
        "title": str(entry.title),
        "summary": summary,
        "durable_detail_source": "postgresql.agentops",
    }
    record = NormalizedRecord(
        source_record_id=source_record_id,
        requested_version=version,
        event_at=event_at,
        observed_at=event_at,
        privacy_level=str(entry.privacy_level),
        title=str(entry.title),
        summary=summary,
        body_text=summary,
        original_payload={
            "agentops_id": str(entry.agentops_id),
            "logical_key": source_record_id,
            "version": version,
        },
        typed={
            "control_event_type": "agentops_task",
            "subject_key": source_record_id,
            "actor": str(entry.owner_id),
            "status_from": prior_status,
            "status_to": str(entry.status),
            "details": details,
        },
    )
    lineage = {
        "source": "postgresql.agentops",
        "agentops_id": str(entry.agentops_id),
        "agentops_version": version,
        "full_detail_not_copied": True,
    }
    content_hash = sha256_json({
        "original_payload": dict(record.original_payload),
        "typed": dict(record.typed),
        "is_tombstone": False,
    })
    _insert_child(
        connection, spec, child_id=child_id, father_id=father_id,
        source_version=version, record=record,
        source_cursor=f"agentops:{entry.agentops_id}",
        content_hash=content_hash, lineage=lineage,
    )
    identity = ChildIdentity(
        child_table="switchboard", child_id=child_id,
        row_type_registry_id=spec.row_type_registry_id,
        source_lane_registry_id=spec.source_lane_registry_id,
        palimpsest_id=father_id, row_type=spec.row_type,
        source_lane_id=spec.source_lane_id, type_stable_id=source_record_id,
        source_system=spec.source_system, source_record_id=source_record_id,
        source_version=version, privacy_level=record.privacy_level,
        event_at=event_at, captured_at=event_at,
        content_hash=content_hash, lineage=lineage,
    )
    project_child(
        connection,
        identity,
        FatherProjection(
            kind="collector.switchboard",
            title=str(entry.title), summary=summary, body_text=summary,
            privacy_level=record.privacy_level,
            source_uri=f"suite://switchboard/agentops/{source_record_id}",
            tags=("switchboard", "agentops-task"),
            metadata={
                "agentops_id": str(entry.agentops_id),
                "agentops_version": version,
                "status": str(entry.status),
                "full_detail_source": "postgresql.agentops",
            },
        ),
    )
    return "synced"
