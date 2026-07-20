"""Kafka-run first-party website event pull."""

from __future__ import annotations

import os
import json
from pathlib import Path
from dataclasses import asdict
from typing import Any, Mapping

from backend.collectors.contracts import CollectorBatch
from backend.collectors.service import run_collector
from backend.integrations.pratikr import PratikrEventsProvider


class LocalWebsiteEventsProvider:
    provider_name = "pratikr_events_api"
    configuration_key = "pratikr:monitoring_export"
    configuration_fingerprint = "9d17168841a781c0ffdc556a4f43fab813a87e9daec711ae451e305225f4a99c"
    configured = True

    def __init__(self, root: Path) -> None:
        self.paths = (
            Path.home() / "Desktop/main/pratikr/frontend/.data/monitoring-events.jsonl",
            root / "data/children/webs/runtime/inbox-events.jsonl",
        )

    def collect(self, cursor: Mapping[str, Any], limit: int) -> CollectorBatch:
        by_id: dict[str, dict[str, Any]] = {}
        for path in self.paths:
            if not path.is_file():
                continue
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue
                event_id = str(row.get("event_id") or "")
                if not event_id:
                    continue
                properties = dict(row.get("properties") or {})
                if isinstance(row.get("geo"), dict):
                    properties["geo"] = row["geo"]
                by_id[event_id] = {
                    "source_record_id": event_id, "event_at": row.get("client_timestamp") or row.get("received_at"),
                    "event_name": row.get("name"), "page_url": row.get("page_url"), "referrer": row.get("referrer"),
                    "properties": properties, "privacy_level": "private",
                }
        rows = list(by_id.values())
        offset = max(0, int(cursor.get("offset") or 0))
        selected = tuple(rows[offset:offset + limit])
        return CollectorBatch(records=selected, next_cursor={"offset":offset + len(selected)},
            provider_metadata={"store":"local_jsonl","bounded":True,"available":len(rows)})


def pull(payload: Mapping[str, Any], context: Any) -> Mapping[str, Any]:
    url = os.environ.get("SUITE_PRATIKR_EVENTS_EXPORT_URL", "").strip()
    token = os.environ.get("SUITE_PRATIKR_EVENTS_EXPORT_TOKEN", "").strip()
    provider = PratikrEventsProvider(url, token) if url and token else LocalWebsiteEventsProvider(Path(os.environ.get("SUITE_ROOT") or Path.cwd()).resolve())
    context.raise_if_cancelled()
    result = run_collector(context.connection, "website_events", provider,
        idempotency_key=f"website-events:{context.job_id}", limit=max(1,min(int(payload.get("limit") or 500),500)))
    if result.status == "failure":
        raise RuntimeError(
            f"website events collector failed: {result.error_code or 'collector_failure'}"
        )
    return {**asdict(result),"cache_namespace":"website_events","father_ids":list(result.father_ids)}
