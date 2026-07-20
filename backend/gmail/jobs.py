"""Import the existing read-only Gmail export through the typed collector."""

from __future__ import annotations

import gzip
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping

from backend.collectors.providers import FixtureProvider
from backend.collectors.service import run_collector
from backend.jobs.worker import JobContext


def _event_at(row: Mapping[str, Any]) -> str:
    raw = str(row.get("internalDate") or "")
    try:
        return datetime.fromtimestamp(int(raw) / 1000, tz=UTC).isoformat()
    except (TypeError, ValueError, OSError):
        return "1970-01-01T00:00:00+00:00"


def import_local(payload: Mapping[str, Any], context: JobContext) -> dict[str, Any]:
    root = Path(__file__).resolve().parents[2]
    path = root / "data/children/gmail/runtime/gmail-messages.jsonl.gz"
    if not path.is_file():
        raise RuntimeError("saved Gmail export is unavailable")
    records: list[dict[str, Any]] = []
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            headers = row.get("headers") if isinstance(row.get("headers"), dict) else {}
            records.append({
                "source_record_id": str(row.get("id") or ""),
                "message_id": str(row.get("id") or ""),
                "thread_id": str(row.get("threadId") or ""),
                "subject": str(headers.get("Subject") or ""),
                "from_address": str(headers.get("From") or ""),
                "snippet": str(row.get("snippet") or ""),
                "labels": list(row.get("labelIds") or []),
                "body_text": str(row.get("body_text_sample") or ""),
                "event_at": _event_at(row),
                "captured_at": datetime.now(UTC).isoformat(),
                "source_version": 1,
            })
    provider = FixtureProvider(records, provider_name="gmail_api", configuration_key="gmail_api:local_saved_export")
    inserted = unchanged = seen = 0
    father_ids: list[str] = []
    batch = 0
    while seen < len(records):
        batch += 1
        result = run_collector(
            context.connection, "gmail", provider,
            idempotency_key=f"{context.job_id}:batch:{batch}", limit=500,
        )
        inserted += result.records_inserted
        unchanged += result.records_unchanged
        seen += result.records_seen
        father_ids.extend(result.father_ids)
        context.raise_if_cancelled()
        if result.records_seen == 0:
            break
    return {"records_seen":seen,"records_inserted":inserted,"records_unchanged":unchanged,"source_total":len(records),"father_ids":father_ids,"cache_namespace":"tool_page:gmail"}
