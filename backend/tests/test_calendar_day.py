from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import UUID

from backend.api_v2.read_cache import calendar_day_cache_key, invalidate_calendar_days
from backend.projection.timeline import calendar_day, timeline_items


class Cursor:
    def __init__(self, rows):
        self.rows = rows
        self.description = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def execute(self, query, _params):
        if "SELECT father.palimpsest_id" in query:
            names = (
                "palimpsest_id", "row_type_registry_id", "source_lane_registry_id",
                "kind", "title", "summary", "source_system",
                "source_record_id", "source_uri", "event_at", "tags", "links", "metadata",
            )
            self.description = [SimpleNamespace(name=name) for name in names]

    def fetchall(self):
        return self.rows


class Connection:
    def __init__(self, rows):
        self.rows = rows
        self.rollbacks = 0

    def cursor(self):
        return Cursor(self.rows)

    def rollback(self):
        self.rollbacks += 1


def test_calendar_day_keeps_source_time_and_refuses_fake_midnight():
    rows = [
        (
            UUID("11111111-1111-5111-8111-111111111111"),
            UUID("aaaaaaaa-aaaa-5aaa-8aaa-aaaaaaaaaaaa"),
            UUID("bbbbbbbb-bbbb-5bbb-8bbb-bbbbbbbbbbbb"),
            "collector.x", "Timed post", "body",
            "x", "post-1", "https://x.com/example/status/1",
            datetime(2026, 7, 10, 7, 15, tzinfo=UTC), ["x"], [], {},
        ),
        (
            UUID("22222222-2222-5222-8222-222222222222"),
            UUID("cccccccc-cccc-5ccc-8ccc-cccccccccccc"),
            UUID("dddddddd-dddd-5ddd-8ddd-dddddddddddd"),
            "agentops.decision", "Date-only decision", "body",
            "agentops", "decision-1", None,
            datetime(2026, 7, 10, 0, 0, tzinfo=UTC), ["agentops"], [], {},
        ),
    ]
    payload = calendar_day(Connection(rows), day="2026-07-10")
    assert payload["source_label"] == "source: palimpsest father"
    assert payload["total"] == 2
    assert payload["pull_date_fallback_count"] == 0
    by_title = {row["title"]: row for row in payload["rows"]}
    assert by_title["Timed post"]["time_label"] == "12:45"
    assert by_title["Timed post"]["time_bucket"] == "12:00"
    assert by_title["Date-only decision"]["time_label"] == "Time unknown"
    assert by_title["Date-only decision"]["time_bucket"] == "date_only"
    assert {group["time_label"] for group in payload["groups"]} == {"12:00", "Time unknown"}


def test_timeline_items_returns_exact_father_ids_for_one_stream():
    rows = [
        (
            UUID("11111111-1111-5111-8111-111111111111"),
            UUID("aaaaaaaa-aaaa-5aaa-8aaa-aaaaaaaaaaaa"),
            UUID("bbbbbbbb-bbbb-5bbb-8bbb-bbbbbbbbbbbb"),
            "collector.media", "One media item", "body", "media", "media-1", None,
            datetime(2026, 7, 10, 7, 15, tzinfo=UTC), ["media"], [], {},
        ),
        (
            UUID("22222222-2222-5222-8222-222222222222"),
            UUID("cccccccc-cccc-5ccc-8ccc-cccccccccccc"),
            UUID("dddddddd-dddd-5ddd-8ddd-dddddddddddd"),
            "collector.x", "One post", "body", "x", "post-1", None,
            datetime(2026, 7, 10, 8, 15, tzinfo=UTC), ["x"], [], {},
        ),
    ]
    payload = timeline_items(Connection(rows), stream="media", date_from="2026-07-10", date_to="2026-07-10")
    assert payload["total"] == 1
    assert payload["rows"][0]["palimpsest_id"] == "11111111-1111-5111-8111-111111111111"


class InvalidationCursor:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def execute(self, _query, _params):
        return None

    def fetchall(self):
        return [("2026-07-10", "collector.x")]


class InvalidationConnection:
    def cursor(self):
        return InvalidationCursor()

    def rollback(self):
        return None


class Redis:
    def __init__(self):
        self.keys = []

    def delete(self, key):
        self.keys.append(key)
        return 1


def test_calendar_invalidation_deletes_only_affected_day_keys():
    redis = Redis()
    result = invalidate_calendar_days(
        redis,
        InvalidationConnection(),
        ["11111111-1111-5111-8111-111111111111"],
    )
    assert result == {"status": "invalidated", "keys": 2, "deleted": 2}
    assert set(redis.keys) == {
        calendar_day_cache_key("2026-07-10", "Asia/Kolkata", ""),
        calendar_day_cache_key("2026-07-10", "Asia/Kolkata", "x"),
    }
