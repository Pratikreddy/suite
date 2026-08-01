"""Versioned Meeting Child writes for paid transcripts and human speaker labels."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping
from uuid import UUID

from psycopg2.extras import Json, RealDictCursor

from backend.db.ids import stable_uuid


class MeetingWriteError(ValueError):
    pass


def current_meeting(connection: Any, meeting_id: UUID, *, for_update: bool = False) -> dict[str, Any] | None:
    suffix = " FOR UPDATE OF child" if for_update else ""
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT child.*, father.title AS father_title, father.metadata AS father_metadata
            FROM meetings child
            JOIN palimpsest father ON father.palimpsest_id = child.palimpsest_id
            WHERE (
                child.palimpsest_id = %s OR EXISTS (
                    SELECT 1 FROM meetings requested
                    WHERE requested.meeting_id = %s
                      AND requested.palimpsest_id = child.palimpsest_id
                )
              ) AND child.state = 'active'
              AND child.is_tombstone = false
            ORDER BY child.source_version DESC
            LIMIT 1
            """ + suffix,
            (meeting_id, meeting_id),
        )
        row = cursor.fetchone()
    return dict(row) if row else None


def refresh_father_projection(connection: Any, palimpsest_id: UUID) -> None:
    """Project current Meeting detail into Father for normal product reads."""

    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT meeting_id,source_version,transcript_text,artifact_manifest,created_at
            FROM meetings
            WHERE palimpsest_id=%s AND state='active' AND is_tombstone=false
            ORDER BY source_version DESC
            """,
            (palimpsest_id,),
        )
        versions = [dict(row) for row in cursor.fetchall()]
        cursor.execute("SELECT metadata FROM palimpsest WHERE palimpsest_id=%s", (palimpsest_id,))
        father = cursor.fetchone()
    if not versions or father is None:
        return
    current = versions[0]
    manifest = dict(current.get("artifact_manifest") or {})
    metadata = dict(father.get("metadata") or {})
    metadata.update({
        "meeting_projection_version": 1,
        "current_meeting_child_id": str(current["meeting_id"]),
        "artifact_manifest": manifest,
        "speaker_assignments": dict(manifest.get("speaker_assignments") or {}),
        "transcript_versions": [
            {
                "source_version": int(row["source_version"]),
                "source": str((row.get("artifact_manifest") or {}).get("transcript_source") or "local"),
                "provider_model_id": str((row.get("artifact_manifest") or {}).get("transcript_model") or ""),
                "chars": len(str(row.get("transcript_text") or "")),
                "created_at": row["created_at"].isoformat() if hasattr(row.get("created_at"), "isoformat") else str(row.get("created_at") or ""),
                "current": index == 0,
            }
            for index, row in enumerate(versions)
        ],
    })
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE palimpsest SET metadata=%s,updated_at=clock_timestamp() WHERE palimpsest_id=%s",
            (Json(metadata), palimpsest_id),
        )


def _append(
    connection: Any,
    current: Mapping[str, Any],
    *,
    transcript_text: str,
    manifest: Mapping[str, Any],
    reason: str,
) -> dict[str, Any]:
    version = int(current["source_version"]) + 1
    payload = {
        "source_record_id": str(current["source_record_id"]),
        "source_version": version,
        "transcript_sha256": hashlib.sha256(transcript_text.encode()).hexdigest(),
        "manifest": manifest,
        "reason": reason,
    }
    content_hash = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
    child_id = stable_uuid(
        "collector.child", "meetings", current["row_type_registry_id"],
        current["source_lane_registry_id"], current["source_record_id"], version,
    )
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO meetings(
              meeting_id,row_type_registry_id,source_lane_registry_id,palimpsest_id,row_type,
              source_lane_id,type_stable_id,source_system,source_record_id,source_version,
              privacy_level,state,is_tombstone,event_at,observed_at,captured_at,tombstoned_at,
              source_cursor,content_hash,lineage,original_payload,source_meeting_id,subject,
              transcript_text,duration_seconds,artifact_manifest
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'active',false,%s,clock_timestamp(),clock_timestamp(),NULL,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """,
            (
                child_id, current["row_type_registry_id"], current["source_lane_registry_id"],
                current["palimpsest_id"], current["row_type"], current["source_lane_id"],
                current["type_stable_id"], current["source_system"], current["source_record_id"],
                version, current["privacy_level"], current["event_at"],
                f"meeting-version:{version}:{reason}", content_hash,
                Json({"supersedes_meeting_id": str(current["meeting_id"]), "reason": reason}),
                Json({"source_record_id": str(current["source_record_id"]), "version_reason": reason, "content_hash": content_hash}),
                current["source_meeting_id"], current["subject"], transcript_text,
                current["duration_seconds"], Json(dict(manifest)),
            ),
        )
    father_metadata = dict(current.get("father_metadata") or {})
    father_metadata.update({
        "meeting_source_record_id": str(current["source_record_id"]),
        "current_meeting_child_version": version,
        "transcript_chars": len(transcript_text),
        "transcript_source": str(manifest.get("transcript_source") or "local"),
        "speaker_people": sorted({
            str(value.get("display_name") or "")
            for value in dict(manifest.get("speaker_assignments") or {}).values()
            if isinstance(value, Mapping) and value.get("display_name")
        }),
    })
    summary = (
        f"transcript {len(transcript_text):,} chars · "
        f"{int(manifest.get('artifacts', {}).get('selected_screenshots') or 0):,} screenshots · "
        f"{str(manifest.get('transcript_source') or 'local')} transcript"
    )
    father_hash = hashlib.sha256(json.dumps({
        "title": current["subject"], "summary": summary, "body": transcript_text,
        "event_at": str(current["event_at"]), "metadata": father_metadata,
    }, sort_keys=True, default=str).encode()).hexdigest()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE palimpsest SET title=%s,summary=%s,body_text=%s,content_hash=%s,
                metadata=%s,captured_at=clock_timestamp(),updated_at=clock_timestamp()
            WHERE palimpsest_id=%s
            """,
            (current["subject"], summary, transcript_text, father_hash, Json(father_metadata), current["palimpsest_id"]),
        )
    refresh_father_projection(connection, current["palimpsest_id"])
    return {"meeting_id": str(child_id), "palimpsest_id": str(current["palimpsest_id"]), "source_version": version}


def append_paid_transcript(
    connection: Any,
    meeting_id: UUID,
    *,
    transcript_text: str,
    provider: str,
    provider_model_id: str,
    model_call_receipt_id: UUID,
) -> dict[str, Any]:
    current = current_meeting(connection, meeting_id, for_update=True)
    if current is None:
        raise MeetingWriteError("meeting was not found")
    manifest = dict(current.get("artifact_manifest") or {})
    manifest.update({
        "transcript_source": "paid",
        "transcript_provider": provider,
        "transcript_model": provider_model_id,
        "model_call_receipt_id": str(model_call_receipt_id),
        "local_transcript_preserved_in_version": int(current["source_version"]),
    })
    result = _append(connection, current, transcript_text=transcript_text, manifest=manifest, reason="paid_transcript")
    connection.commit()
    return result


def assign_speaker(
    connection: Any,
    meeting_id: UUID,
    *,
    speaker_label: str,
    suite_person_id: UUID,
) -> dict[str, Any]:
    label = speaker_label.strip()
    if not label or len(label) > 80:
        raise MeetingWriteError("speaker label is invalid")
    current = current_meeting(connection, meeting_id, for_update=True)
    if current is None:
        raise MeetingWriteError("meeting was not found")
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            "SELECT suite_person_id,display_name,self_label,aliases FROM suite_people WHERE suite_person_id=%s AND is_active",
            (suite_person_id,),
        )
        person = cursor.fetchone()
    if person is None:
        raise MeetingWriteError("registered person was not found")
    manifest = dict(current.get("artifact_manifest") or {})
    assignments = dict(manifest.get("speaker_assignments") or {})
    assignments[label] = {
        "suite_person_id": str(person["suite_person_id"]),
        "display_name": str(person["display_name"]),
        "self_label": str(person["self_label"] or ""),
        "aliases": list(person["aliases"] or []),
        "confirmed_by": "suite_ui_human",
    }
    manifest["speaker_assignments"] = assignments
    result = _append(
        connection, current, transcript_text=str(current["transcript_text"] or ""),
        manifest=manifest, reason="speaker_assignment",
    )
    result["speaker_label"] = label
    result["person"] = dict(assignments[label])
    connection.commit()
    return result


def list_people(connection: Any) -> dict[str, Any]:
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            "SELECT suite_person_id,display_name,self_label,aliases,gender,gender_source FROM suite_people WHERE is_active ORDER BY display_name"
        )
        rows = [dict(row) for row in cursor.fetchall()]
    connection.rollback()
    return {"schema_version": "suite-people-v1", "source": "servant:suite_people", "rows": rows, "total": len(rows)}


def register_person(
    connection: Any,
    *,
    display_name: str,
    self_label: str = "",
    aliases: list[str] | None = None,
) -> dict[str, Any]:
    name = " ".join(display_name.split()).strip()
    if not name or len(name) > 160:
        raise MeetingWriteError("person name is invalid")
    clean_aliases = sorted({" ".join(value.split()).strip() for value in (aliases or []) if value.strip()})
    person_id = stable_uuid("servant.person", name.casefold())
    with connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            INSERT INTO suite_people(suite_person_id,display_name,self_label,aliases,metadata)
            VALUES (%s,%s,%s,%s,%s)
            ON CONFLICT (display_name) DO UPDATE SET
              self_label=CASE WHEN EXCLUDED.self_label<>'' THEN EXCLUDED.self_label ELSE suite_people.self_label END,
              aliases=(SELECT ARRAY(SELECT DISTINCT value FROM unnest(suite_people.aliases || EXCLUDED.aliases) value ORDER BY value)),
              is_active=true
            RETURNING suite_person_id,display_name,self_label,aliases,gender,gender_source
            """,
            (person_id, name, self_label.strip()[:80], clean_aliases, Json({"registered_by":"suite_ui_human"})),
        )
        row = dict(cursor.fetchone())
    connection.commit()
    return row
