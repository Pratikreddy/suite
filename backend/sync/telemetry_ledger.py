#!/usr/bin/env python3
"""Durable global cost/latency/CPU telemetry ledger (Postgres, no ClickHouse).

The read API already normalizes six telemetry sources (annotation LLM events,
AI-chat model usage, API request latency, action history, action CPU/RSS
samples, process snapshots) into one event shape -- but until this module,
those normalized events were rebuilt on every request and never persisted.
This is the durable home: one Postgres table, idempotent ingest keyed on
event_id, so cost/latency/CPU by feature/surface/workflow/model/actor
survives restarts and can be queried without re-parsing logs.

ClickHouse is explicitly out of scope per operator decision (2026-07-02).
Postgres remains the single durable truth for telemetry, same as everything
else.
"""

from __future__ import annotations

import argparse
import json
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator, Mapping

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api import db as suite_db  # noqa: E402

SCHEMA_VERSION = "suite-global-telemetry-event-v1"
TABLE = "suite_telemetry_ledger"

COLUMNS = (
    "event_id", "event_time", "source_kind", "feature_key", "surface", "endpoint",
    "workflow_id", "run_id", "action_id", "actor_id", "model", "provider", "status",
    "cost_usd", "input_tokens", "output_tokens", "total_tokens",
    "latency_ms", "model_latency_ms", "cpu_percent", "rss_bytes",
    "palimpsest_id", "source_system", "source_lane_id", "tool_key",
    "metadata_json", "recorded_at",
)


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@contextmanager
def _conn() -> Iterator[Any]:
    with suite_db.connect_postgres() as conn:
        yield conn


def ensure_schema(conn: Any) -> None:
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {TABLE} (
            event_id TEXT PRIMARY KEY,
            event_time TEXT NOT NULL DEFAULT '',
            source_kind TEXT NOT NULL DEFAULT '',
            feature_key TEXT NOT NULL DEFAULT '',
            surface TEXT NOT NULL DEFAULT '',
            endpoint TEXT NOT NULL DEFAULT '',
            workflow_id TEXT NOT NULL DEFAULT '',
            run_id TEXT NOT NULL DEFAULT '',
            action_id TEXT NOT NULL DEFAULT '',
            actor_id TEXT NOT NULL DEFAULT '',
            model TEXT NOT NULL DEFAULT '',
            provider TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT '',
            cost_usd DOUBLE PRECISION NOT NULL DEFAULT 0,
            input_tokens BIGINT NOT NULL DEFAULT 0,
            output_tokens BIGINT NOT NULL DEFAULT 0,
            total_tokens BIGINT NOT NULL DEFAULT 0,
            latency_ms BIGINT NOT NULL DEFAULT 0,
            model_latency_ms BIGINT NOT NULL DEFAULT 0,
            cpu_percent DOUBLE PRECISION,
            rss_bytes BIGINT,
            palimpsest_id TEXT NOT NULL DEFAULT '',
            source_system TEXT NOT NULL DEFAULT '',
            source_lane_id TEXT NOT NULL DEFAULT '',
            tool_key TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{{}}',
            recorded_at TEXT NOT NULL DEFAULT ''
        )
        """
    )
    for index_sql in (
        f"CREATE INDEX IF NOT EXISTS ix_{TABLE}_event_time ON {TABLE}(event_time)",
        f"CREATE INDEX IF NOT EXISTS ix_{TABLE}_source_kind ON {TABLE}(source_kind)",
        f"CREATE INDEX IF NOT EXISTS ix_{TABLE}_feature ON {TABLE}(feature_key)",
        f"CREATE INDEX IF NOT EXISTS ix_{TABLE}_model ON {TABLE}(model)",
        f"CREATE INDEX IF NOT EXISTS ix_{TABLE}_workflow ON {TABLE}(workflow_id)",
    ):
        conn.execute(index_sql)
    conn.commit()


def _normalized_row(event: Mapping[str, Any]) -> dict[str, Any] | None:
    event_id = str(event.get("event_id") or "").strip()
    if not event_id:
        return None
    actor_id = str(event.get("actor_id") or "").strip()
    source_kind = str(event.get("source_kind") or "")
    if not actor_id and source_kind == "annotation_palimpsest_event":
        # Suite's own AI requests are annotation runs; the acting principal is the
        # annotation worker executing on the operator's explicit run request.
        actor_id = "annotation_worker"
    metadata = event.get("metadata")
    return {
        "event_id": event_id,
        "event_time": str(event.get("event_time") or ""),
        "source_kind": source_kind,
        "feature_key": str(event.get("feature_key") or ""),
        "surface": str(event.get("surface") or ""),
        "endpoint": str(event.get("endpoint") or ""),
        "workflow_id": str(event.get("workflow_id") or ""),
        "run_id": str(event.get("run_id") or ""),
        "action_id": str(event.get("action_id") or ""),
        "actor_id": actor_id,
        "model": str(event.get("model") or ""),
        "provider": str(event.get("provider") or ""),
        "status": str(event.get("status") or ""),
        "cost_usd": float(event.get("cost_usd") or 0.0),
        "input_tokens": int(event.get("input_tokens") or 0),
        "output_tokens": int(event.get("output_tokens") or 0),
        "total_tokens": int(event.get("total_tokens") or 0),
        "latency_ms": int(event.get("latency_ms") or 0),
        "model_latency_ms": int(event.get("model_latency_ms") or 0),
        "cpu_percent": event.get("cpu_percent"),
        "rss_bytes": event.get("rss_bytes"),
        "palimpsest_id": str(event.get("palimpsest_id") or ""),
        "source_system": str(event.get("source_system") or ""),
        "source_lane_id": str(event.get("source_lane_id") or ""),
        "tool_key": str(event.get("tool_key") or ""),
        "metadata_json": json.dumps(metadata if isinstance(metadata, Mapping) else {}, ensure_ascii=False, sort_keys=True, default=str),
        "recorded_at": utc_now(),
    }


def ingest_events(events: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Idempotent append: rows keyed on event_id, conflicts skipped."""
    rows = [row for row in (_normalized_row(event) for event in events) if row]
    if not rows:
        return {"status": "ok", "seen": len(events), "inserted": 0, "skipped_no_id": len(events)}
    placeholders = ", ".join(f":{column}" for column in COLUMNS)
    sql = f"INSERT INTO {TABLE}({', '.join(COLUMNS)}) VALUES({placeholders}) ON CONFLICT(event_id) DO NOTHING"
    with _conn() as conn:
        ensure_schema(conn)
        before = int(conn.execute(f"SELECT count(*) AS n FROM {TABLE}").fetchone()["n"])
        for row in rows:
            conn.execute(sql, row)
        conn.commit()
        after = int(conn.execute(f"SELECT count(*) AS n FROM {TABLE}").fetchone()["n"])
    return {
        "status": "ok",
        "seen": len(events),
        "normalized": len(rows),
        "inserted": after - before,
        "duplicates_skipped": len(rows) - (after - before),
        "table_rows": after,
    }


def dimension_coverage() -> dict[str, Any]:
    """Per-dimension proof read straight from the durable table, not from memory."""
    with _conn() as conn:
        ensure_schema(conn)
        total = int(conn.execute(f"SELECT count(*) AS n FROM {TABLE}").fetchone()["n"])
        by_source = {
            str(row["source_kind"]): int(row["n"])
            for row in conn.execute(f"SELECT source_kind, count(*) AS n FROM {TABLE} GROUP BY source_kind").fetchall()
        }
        cost_full_dims = int(
            conn.execute(
                f"""
                SELECT count(*) AS n FROM {TABLE}
                WHERE cost_usd > 0 AND feature_key <> '' AND surface <> ''
                  AND workflow_id <> '' AND model <> '' AND actor_id <> ''
                """
            ).fetchone()["n"]
        )
        latency_sources = {
            str(row["source_kind"])
            for row in conn.execute(f"SELECT DISTINCT source_kind FROM {TABLE} WHERE latency_ms > 0 OR model_latency_ms > 0").fetchall()
        }
        cpu_rows = int(conn.execute(f"SELECT count(*) AS n FROM {TABLE} WHERE cpu_percent IS NOT NULL").fetchone()["n"])
        cpu_action_rows = int(
            conn.execute(f"SELECT count(*) AS n FROM {TABLE} WHERE cpu_percent IS NOT NULL AND action_id <> ''").fetchone()["n"]
        )
        latest = str((conn.execute(f"SELECT max(event_time) AS m FROM {TABLE}").fetchone() or {}).get("m") or "")
    cost_ok = cost_full_dims > 0
    latency_ok = bool({"read_api_request_latency", "annotation_palimpsest_event"} <= latency_sources) and bool(
        latency_sources & {"action_json_history", "action_resource_sample"}
    )
    cpu_ok = cpu_rows > 0 and cpu_action_rows > 0
    return {
        "schema_version": SCHEMA_VERSION,
        "table": TABLE,
        "durable": True,
        "storage": "postgres",
        "table_rows": total,
        "by_source": by_source,
        "latest_event_time": latest,
        "cost_events_with_all_dimensions": cost_full_dims,
        "latency_source_kinds": sorted(latency_sources),
        "cpu_sample_rows": cpu_rows,
        "cpu_action_sample_rows": cpu_action_rows,
        "global_cost_by_feature_page_workflow_model_user": cost_ok,
        "global_latency_by_endpoint_workflow_model": latency_ok,
        "global_cpu_process_extent_by_action": cpu_ok,
        "scope_note": (
            "CPU extent covers actions since resource sampling shipped (start/poll/end samples) plus service snapshots; "
            "actions that finished before sampling existed cannot retroactively grow CPU data."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage", action="store_true", help="Print durable dimension coverage")
    args = parser.parse_args(argv)
    if args.coverage:
        print(json.dumps(dimension_coverage(), indent=2, default=str))
        return 0
    parser.error("pass --coverage (ingest happens via the read API's ledger materialization)")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
