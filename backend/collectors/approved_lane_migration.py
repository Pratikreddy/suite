"""Idempotent user-approved Media and YouTube lane consolidation."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any, Callable

from psycopg2.extras import RealDictCursor

from backend.collectors.contracts import NormalizedRecord
from backend.collectors.registry import LANES, LaneSpec
from backend.collectors.service import _insert_child
from backend.db.ids import palimpsest_id, stable_uuid
from backend.projection.contracts import ChildIdentity, FatherProjection, sha256_json
from backend.projection.service import project_child


YOUTUBE_CREATED_REGISTRY_ID = "fdb4140a-22d2-5af0-80e6-8fbbcb1294aa"
MEDIA_RETIRED_LANES = ("media_library", "pratikr_proof", "screenshots")
YOUTUBE_RETIRED_LANES = ("youtube_takeout",)


def _father(connection: Any, father_id: Any) -> dict[str, Any]:
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT kind, title, summary, body_text, state::text, source_uri,
                   tags, links, metadata, annotation
            FROM palimpsest WHERE palimpsest_id=%s
            """,
            (father_id,),
        )
        row = cursor.fetchone()
    if row is None:
        raise RuntimeError(f"missing Father for approved lane migration: {father_id}")
    return dict(row)


def _projection(row: dict[str, Any], *, old_lane: str) -> FatherProjection:
    metadata = dict(row.get("metadata") or {})
    metadata.pop("_suite_projection", None)
    metadata["lane_consolidation"] = {
        "from_source_lane": old_lane,
        "preserved_not_deleted": True,
    }
    return FatherProjection(
        kind=str(row["kind"]),
        title=str(row["title"]),
        summary=str(row.get("summary") or ""),
        body_text=str(row.get("body_text") or ""),
        privacy_level="private" if str(row["kind"]) == "collector.media" else "internal",
        state="active",
        source_uri=str(row.get("source_uri") or f"suite://lane-consolidation/{old_lane}"),
        tags=tuple(row.get("tags") or ()),
        links=tuple(row.get("links") or ()),
        metadata=metadata,
        annotation=dict(row.get("annotation") or {}),
    )


def _migrate(
    connection: Any,
    *,
    table: str,
    spec: LaneSpec,
    old_lanes: tuple[str, ...],
    typed: Callable[[dict[str, Any]], dict[str, Any]],
) -> tuple[int, int]:
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            f"SELECT * FROM {table} WHERE source_lane_id=ANY(%s) ORDER BY source_lane_id,source_record_id",
            (list(old_lanes),),
        )
        rows = [dict(row) for row in cursor.fetchall()]
    inserted = unchanged = 0
    for row in rows:
        old_lane = str(row["source_lane_id"])
        consolidated_source_id = f"{old_lane}:{row['source_record_id']}"
        father_id = palimpsest_id(
            spec.row_type_registry_id, spec.source_lane_registry_id, consolidated_source_id
        )
        with connection.cursor() as cursor:
            cursor.execute(f"SELECT 1 FROM {table} WHERE palimpsest_id=%s", (father_id,))
            exists = cursor.fetchone() is not None
        if exists:
            unchanged += 1
            continue
        father = _father(connection, row["palimpsest_id"])
        lineage = dict(row.get("lineage") or {})
        lineage["lane_consolidation"] = {
            "from_source_lane": old_lane,
            "to_source_lane": spec.source_lane_id,
            "old_child_id": str(row[spec.id_column]),
            "old_palimpsest_id": str(row["palimpsest_id"]),
            "preserved_not_deleted": True,
        }
        record = NormalizedRecord(
            source_record_id=consolidated_source_id,
            requested_version=int(row["source_version"]),
            event_at=row["event_at"],
            observed_at=row["observed_at"],
            privacy_level=str(row["privacy_level"]),
            title=str(father["title"]),
            summary=str(father.get("summary") or ""),
            body_text=str(father.get("body_text") or ""),
            original_payload=dict(row["original_payload"]),
            typed=typed(row),
        )
        child_hash = sha256_json({
            "original_payload": dict(record.original_payload),
            "typed": dict(record.typed),
            "is_tombstone": False,
        })
        child_id = stable_uuid(
            "collector.child", spec.lane, spec.row_type_registry_id,
            spec.source_lane_registry_id, record.source_record_id, record.requested_version,
        )
        _insert_child(
            connection, spec, child_id=child_id, father_id=father_id,
            source_version=int(record.requested_version or 1), record=record,
            source_cursor=json.dumps(
                {"migration": "approved-lane-consolidation", "source_record_id": record.source_record_id},
                sort_keys=True,
            ),
            content_hash=child_hash, lineage=lineage,
        )
        identity = ChildIdentity(
            child_table=table, child_id=child_id,
            row_type_registry_id=spec.row_type_registry_id,
            source_lane_registry_id=spec.source_lane_registry_id,
            palimpsest_id=father_id, row_type=spec.row_type,
            source_lane_id=spec.source_lane_id, type_stable_id=consolidated_source_id,
            source_system=spec.source_system, source_record_id=record.source_record_id,
            source_version=int(record.requested_version or 1),
            privacy_level=record.privacy_level, event_at=record.event_at,
            captured_at=record.observed_at, content_hash=child_hash, lineage=lineage,
        )
        project_child(connection, identity, _projection(father, old_lane=old_lane))
        if table == "media":
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO suite_media_assets(
                        media_asset_id,media_id,storage_ref,content_type,byte_size,
                        content_hash,provenance
                    )
                    SELECT %s,%s,storage_ref,content_type,byte_size,content_hash,
                           provenance || %s::jsonb
                    FROM suite_media_assets WHERE media_id=%s
                    ON CONFLICT (media_id,receipt_version) DO NOTHING
                    """,
                    (
                        stable_uuid("media.asset", child_id, 1), child_id,
                        json.dumps({"lane_consolidation_from": old_lane}, sort_keys=True),
                        row["media_id"],
                    ),
                )
        inserted += 1
    return inserted, unchanged


def consolidate_approved_lanes(connection: Any) -> dict[str, dict[str, int]]:
    media = LANES["media"]
    youtube = replace(
        LANES["youtube"],
        source_lane_id="youtube_created",
        source_lane_registry_id=__import__("uuid").UUID(YOUTUBE_CREATED_REGISTRY_ID),
        default_provider="google_takeout",
    )
    media_result = _migrate(
        connection,
        table="media",
        spec=media,
        old_lanes=MEDIA_RETIRED_LANES,
        typed=lambda row: {
            "media_kind": row["media_kind"], "mime_type": row["mime_type"],
            "original_sha256": row["original_sha256"], "size_bytes": row["size_bytes"],
            "dimensions": dict(row["dimensions"] or {}),
        },
    )
    youtube_result = _migrate(
        connection,
        table="youtube",
        spec=youtube,
        old_lanes=YOUTUBE_RETIRED_LANES,
        typed=lambda row: {
            "video_id": row["video_id"], "channel_id": row["channel_id"],
            "title": row["title"], "watch_action": "created",
        },
    )
    connection.commit()
    return {
        "media": {"inserted": media_result[0], "unchanged": media_result[1]},
        "youtube_created": {"inserted": youtube_result[0], "unchanged": youtube_result[1]},
    }
