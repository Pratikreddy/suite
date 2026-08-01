from datetime import UTC, datetime

from backend.collectors.adapters import adapt_webs
from backend.collectors.contracts import CollectorResult
from backend.collectors.registry import lane_spec
from backend.website_events import jobs


def test_pratikr_durable_export_shape_maps_to_website_event_child() -> None:
    event_time = "2026-07-12T09:55:53.839Z"
    record = adapt_webs(
        lane_spec("website_events"),
        {
            "event_id": "evt_c57d7a58a9342688541adbd5e491",
            "name": "pratikr.page_viewed",
            "received_at": event_time,
            "client_timestamp": None,
            "page_url": "https://www.pratikr.com/",
            "referrer": None,
            "user_agent": "Suite-Website-Events-E2E/2026-07-12",
            "ip_address": "203.0.113.10",
            "geo": {"country": "IN", "city": "Hyderabad", "timezone": "Asia/Kolkata"},
            "properties": {"anonymous_visitor_id": "sha256:visitor", "owner_or_test": False},
        },
        datetime(2026, 7, 12, 10, 0, tzinfo=UTC),
    )

    assert record.source_record_id == "evt_c57d7a58a9342688541adbd5e491"
    assert record.event_at == datetime(2026, 7, 12, 9, 55, 53, 839000, tzinfo=UTC)
    assert record.typed["properties"]["ip_address"] == "203.0.113.10"
    assert record.typed["properties"]["geo_country"] == "IN"
    assert record.typed["properties"]["geo_city"] == "Hyderabad"
    assert record.typed["properties"]["owner_or_test"] is False


def test_website_events_job_does_not_turn_collector_failure_green(monkeypatch) -> None:
    monkeypatch.setenv("SUITE_PRATIKR_EVENTS_EXPORT_URL", "https://www.pratikr.com/api/monitoring/export")
    monkeypatch.setenv("SUITE_PRATIKR_EVENTS_EXPORT_TOKEN", "test-token")
    failed = CollectorResult(
        status="failure",
        lane="website_events",
        collector_source_id="source",
        collector_run_id="run",
        idempotency_key="website-events:job",
        cursor_before={},
        cursor_after={},
        records_seen=0,
        records_inserted=0,
        records_unchanged=0,
        records_tombstoned=0,
        error_code="CollectorContractError",
        error_detail="bad remote row",
    )
    monkeypatch.setattr(jobs, "run_collector", lambda *_args, **_kwargs: failed)

    class Context:
        connection = object()
        job_id = "job"

        @staticmethod
        def raise_if_cancelled() -> None:
            return None

    import pytest

    with pytest.raises(RuntimeError, match="CollectorContractError"):
        jobs.pull({"limit": 500}, Context())
