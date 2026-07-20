"""Recover old AI Chat pull receipts as non-replayable servant history."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from psycopg2.extras import Json, RealDictCursor

from backend.db.ids import stable_uuid


def recover_pull_history(source_connection: Any, target_connection: Any) -> dict[str, int]:
    """Append old action summaries without pretending their snapshot time is exact."""

    with source_connection.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute(
            """
            SELECT action_id, status, payload_json, updated_at, finished_at
            FROM suite_actions
            WHERE row_kind = 'action' AND action_type = 'aichat-local-pull'
            ORDER BY action_id
            """
        )
        rows = [dict(row) for row in cursor.fetchall()]
    source_connection.rollback()

    inserted = 0
    skipped = 0
    for row in rows:
        action_id = str(row["action_id"])
        job_id = str(stable_uuid("suite.aichat.recovered-job", action_id))
        idempotency_key = f"aichat-recovered-history:{action_id}"
        request_hash = hashlib.sha256(idempotency_key.encode()).hexdigest()
        try:
            legacy = json.loads(str(row.get("payload_json") or "{}"))
        except json.JSONDecodeError:
            legacy = {}
        completed = max(0, int(legacy.get("completed_count") or 0))
        total = max(0, int(legacy.get("total_count") or completed))
        failed = max(0, int(legacy.get("failed_count") or 0))
        succeeded = str(row.get("status") or "") == "completed" and failed == 0
        status = "succeeded" if succeeded else "dead_letter"
        snapshot_text = str(row.get("finished_at") or row.get("updated_at") or "")
        try:
            snapshot_at = datetime.fromisoformat(snapshot_text.replace("Z", "+00:00"))
        except ValueError:
            snapshot_at = datetime(1970, 1, 1, tzinfo=UTC)
        result = {
            "counts": {"completed": completed, "total": total, "failed": failed},
            "historical_recovery": True,
            "date_confidence": "recovery_snapshot",
            "legacy_action_id": action_id,
            "replayable": False,
        }
        reason = "recovered legacy failure receipt" if not succeeded else ""
        with target_connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO suite_jobs(
                    job_id, idempotency_key, request_hash, job_type, lane, lock_scope,
                    payload, status, max_attempts, timeout_seconds, next_attempt_at,
                    dead_lettered_at, dead_letter_reason, result, created_at, updated_at,
                    completed_at
                ) VALUES (
                    %s,%s,%s,'aichat.historical_import','aichats',%s,%s,%s,1,1,%s,
                    %s,%s,%s,%s,%s,%s
                )
                ON CONFLICT (idempotency_key) DO NOTHING
                """,
                (
                    job_id, idempotency_key, request_hash,
                    f"history:aichats:{action_id}",
                    Json({"mode": "historical_receipt_only", "source_label": "legacy_recovery"}),
                    status, snapshot_at,
                    None if succeeded else snapshot_at, reason, Json(result),
                    snapshot_at, snapshot_at, snapshot_at,
                ),
            )
            if cursor.rowcount:
                inserted += 1
            else:
                skipped += 1
        target_connection.commit()
    return {"found": len(rows), "inserted": inserted, "skipped": skipped}
