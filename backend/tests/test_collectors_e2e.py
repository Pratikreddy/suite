from __future__ import annotations

import hashlib
import json
import os
import shutil
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from backend.collectors import FakeProvider, UnconfiguredProvider, preflight_collector, run_collector
from backend.collectors.adapters import ADAPTERS, adapt_record
from backend.collectors.contracts import CollectorContractError
from backend.collectors.cli import main as collector_cli
from backend.collectors.registry import LANES, LaneSpec
from backend.db.connection import connect
from backend.db.migrate import MIGRATIONS_DIR, apply_migrations, verify_database
from backend.db.scratch import temporary_scratch_database
from backend.projection import AdminReadContext, read_child_admin, read_father


OBSERVED_AT = datetime(2026, 7, 10, 0, 0, tzinfo=UTC)
EVENT_AT = datetime(2026, 7, 9, 0, 0, tzinfo=UTC)

ACTIVE_SOURCE_LANES = {
    "aichats": {"chatgpt_web", "claude_local", "claude_web", "codex_local"},
    "articles": {"article_intake"},
    "charts": {"chart_intake"},
    "communications": {"matrix", "whis"},
    "finances": {"phonepe", "union_bank"},
    "gmail": {"gmail_api"},
    "maps": {"map_intake"},
    "media": {"local_media"},
    "meetings": {"desktop_meetings"},
    "switchboard": {"agentops_control", "task_ledger"},
    "website_events": {"pratikr_web"},
    "x": {"x_scraper"},
    "youtube": {"youtube_created", "youtube_music_history", "youtube_watch_history"},
}


def test_collector_registry_is_closed_and_every_lane_has_one_adapter() -> None:
    assert set(ADAPTERS) == set(LANES)
    assert {spec.table for spec in LANES.values()} == set(LANES)
    assert len({spec.row_type_registry_id for spec in LANES.values()}) == len(LANES)
    assert len({spec.source_lane_registry_id for spec in LANES.values()}) == len(LANES)
    for lane, spec in LANES.items():
        assert spec.lane == lane
        assert spec.table == lane
        assert spec.default_provider
        assert spec.typed_columns
        assert callable(ADAPTERS[lane])


def test_collector_adapter_rejects_local_paths_before_database_write() -> None:
    row = fixture_record("x", 1)
    row["source_path"] = "/Users/operator/private-source.json"
    with pytest.raises(CollectorContractError, match="path"):
        adapt_record(LANES["x"], row, OBSERVED_AT)


def _common(lane: str, index: int, *, deleted: bool = False) -> dict[str, Any]:
    version = 2 if deleted else 1
    source_index = 1 if deleted else index
    return {
        "id": f"{lane}-source-{source_index}",
        "source_record_id": f"{lane}-source-{source_index}",
        "source_version": version,
        "event_at": (EVENT_AT + timedelta(hours=index + int(deleted))).isoformat(),
        "title": f"{lane.title()} record {source_index}",
        "summary": f"bounded {lane} fixture {source_index}",
        "deleted": deleted,
    }


def fixture_record(lane: str, index: int, *, deleted: bool = False) -> dict[str, Any]:
    row = _common(lane, index, deleted=deleted)
    suffix = 1 if deleted else index
    if lane == "x":
        row.update(author_handle="operator", post_text=f"post text {suffix}", conversation_id="thread-1", metrics={"likes": suffix})
    elif lane == "meetings":
        row.update(subject=f"Meeting {suffix}", transcript_text=f"transcript {suffix}", duration_seconds=120, artifact_manifest={"artifact_ids": [f"transcript-{suffix}"]})
    elif lane == "media":
        row.update(media_kind="image", mime_type="image/png", original_sha256=hashlib.sha256(f"media-{suffix}".encode()).hexdigest(), size_bytes=2048, dimensions={"width": 800, "height": 600})
    elif lane == "finances":
        row.update(description_text=f"Transaction {suffix}", amount_minor=-1000 * suffix, currency="INR", account_ref="account-hash-1")
    elif lane == "gmail":
        row.update(message_id=f"gmail-message-{suffix}", thread_id="gmail-thread-1", subject=f"Mail {suffix}", from_address="sender@example.test", snippet=f"snippet {suffix}", labels=["INBOX"])
    elif lane == "communications":
        row.update(conversation_id="matrix-room-1", event_id=f"matrix-event-{suffix}", sender="@operator:example.test", message_type="m.text", body_text=f"message {suffix}", attachments=[])
    elif lane == "switchboard":
        row.update(origin="agentops", control_event_type="task_status", subject_key=f"task-{suffix}", actor="collector-test", status_from="pending", status_to="complete", details={"agentops_id": f"agentops-{suffix}"})
    elif lane == "notes":
        row.update(apple_note_id=f"apple-note-{suffix}", folder_name="Suite", body_text=f"note body {suffix}", attachment_count=0)
    elif lane == "articles":
        row.update(canonical_url=f"https://example.test/articles/{suffix}?tracking=removed", author="Operator", article_text=f"article body {suffix}", published_at=row["event_at"])
    elif lane == "maps":
        row.update(map_key=f"map-{suffix}", subject=f"Map {suffix}", geo_scope="India", annotations=[{"label": "sample"}])
    elif lane == "charts":
        row.update(chart_key=f"chart-{suffix}", subject=f"Chart {suffix}", chart_type="line", series=[{"x": 1, "y": suffix}])
    elif lane == "youtube":
        row.update(video_id=f"video-{suffix}", channel_id="channel-1", watch_action="observed")
    elif lane == "website_events":
        row.update(event_name="page_view", page_url=f"https://pratikr.com/work/{suffix}?secret=query#fragment", referrer="https://search.example.test/results?q=private", visitor_id=f"raw-visitor-{suffix}", properties={"device": "desktop", "prompt_text": "must redact"})
    elif lane == "aichats":
        row.update(session_id="new-session-1", message_id=f"new-message-{suffix}", role="user" if suffix == 1 else "assistant", model="test-model", content_text=f"new chat message {suffix}", is_new_session=True)
    else:  # pragma: no cover - closed registry invariant
        raise AssertionError(lane)
    return row


def bad_record(lane: str) -> dict[str, Any]:
    row = fixture_record(lane, 90)
    if lane == "switchboard":
        row["origin"] = "tasks-completed.md"
    elif lane == "aichats":
        row["is_new_session"] = False
        row["historical_export"] = True
    elif lane == "website_events":
        row["page_url"] = "file:///Users/p/private.html"
    else:
        row.pop("event_at")
    return row


def _provider(
    spec: LaneSpec,
    records: list[dict[str, Any]],
    config: str,
    *,
    failure: str = "",
) -> FakeProvider:
    return FakeProvider(
        records,
        provider_name=spec.default_provider,
        configuration_key=config,
        failure=failure,
    )


@pytest.mark.skipif(
    not os.environ.get("SUITE_TEST_ADMIN_DSN"),
    reason="SUITE_TEST_ADMIN_DSN is required for collector scratch tests",
)
def test_every_collector_lane_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    admin_dsn = os.environ["SUITE_TEST_ADMIN_DSN"]
    migrations = tmp_path / "task7_migrations"
    migrations.mkdir()
    migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    for source in migration_files:
        shutil.copy2(source, migrations / source.name)
    with temporary_scratch_database(admin_dsn) as (_, dsn):
        applied = apply_migrations(dsn, migrations)
        assert applied["current_version"] == len(migration_files)
        assert verify_database(dsn, migrations)["status"] == "ok"
        assert apply_migrations(dsn, migrations)["applied_now"] == []
        conn = connect(dsn)
        try:
            with conn.cursor() as cursor:
                cursor.execute(
                    "SELECT to_regclass('public.suite_collector_child_template')"
                )
                assert cursor.fetchone()[0] is None
                cursor.execute(
                    """
                    SELECT registry_level::text, count(*)
                    FROM suite_data_registry
                    WHERE child_table = ANY(%s) AND is_active
                    GROUP BY registry_level
                    ORDER BY registry_level
                    """,
                    (list(LANES),),
                )
                registry_counts = dict(cursor.fetchall())
                assert registry_counts["source_lane"] == sum(map(len, ACTIVE_SOURCE_LANES.values()))
                assert registry_counts["row_type"] == len(LANES) + 1
                assert "consumption_lane" not in registry_counts
                cursor.execute(
                    """
                    SELECT consumption_lane_id
                    FROM suite_data_registry
                    WHERE registry_level='consumption_lane'
                      AND child_table='palimpsest' AND is_active
                      AND rules->>'destination' LIKE 'tools.%'
                    ORDER BY consumption_lane_id
                    """
                )
                assert {row[0] for row in cursor.fetchall()} == {
                    "ai_chats_tool", "meetings_tool", "x_tool", "website_events_tool",
                    "finances_tool", "media_tool", "gmail_tool", "whis_tool",
                    "switchboard_tool", "notes_tool", "articles_tool", "maps_tool",
                    "charts_tool", "youtube_tool",
                }
                cursor.execute(
                    """
                    SELECT child_table, source_lane_id
                    FROM suite_data_registry
                    WHERE child_table = ANY(%s)
                      AND registry_level = 'source_lane' AND is_active
                    ORDER BY child_table, source_lane_id
                    """,
                    (list(LANES),),
                )
                assert {(table, lane) for table, lane in cursor.fetchall()} == {
                    (table, lane)
                    for table, lanes in ACTIVE_SOURCE_LANES.items()
                    for lane in lanes
                }
            for lane, spec in LANES.items():
                records = [
                    fixture_record(lane, 1),
                    fixture_record(lane, 2),
                    fixture_record(lane, 2),
                    fixture_record(lane, 3, deleted=True),
                ]
                config = f"test:{lane}:main"
                provider = _provider(spec, records, config)

                assert preflight_collector(conn, lane, provider) == "configured"
                first = run_collector(
                    conn,
                    lane,
                    provider,
                    idempotency_key=f"test:{lane}:run:0001",
                    limit=1,
                    observed_at=OBSERVED_AT,
                )
                assert first.status == "success"
                assert first.records_inserted == 1
                assert first.cursor_before == {}
                assert first.cursor_after == {"offset": 1}
                assert provider.calls == 1

                replay = run_collector(
                    conn,
                    lane,
                    provider,
                    idempotency_key=f"test:{lane}:run:0001",
                    limit=1,
                    observed_at=OBSERVED_AT,
                )
                assert replay.replayed is True
                assert provider.calls == 1

                restarted = _provider(spec, records, config)
                second = run_collector(
                    conn,
                    lane,
                    restarted,
                    idempotency_key=f"test:{lane}:run:0002",
                    limit=1,
                    observed_at=OBSERVED_AT,
                )
                assert second.cursor_before == {"offset": 1}
                assert second.cursor_after == {"offset": 2}
                assert second.records_inserted == 1

                duplicate = run_collector(
                    conn,
                    lane,
                    restarted,
                    idempotency_key=f"test:{lane}:run:0003",
                    limit=1,
                    observed_at=OBSERVED_AT,
                )
                assert duplicate.status == "success"
                assert duplicate.records_unchanged == 1
                assert duplicate.records_inserted == 0

                tombstone = run_collector(
                    conn,
                    lane,
                    restarted,
                    idempotency_key=f"test:{lane}:run:0004",
                    limit=1,
                    observed_at=OBSERVED_AT,
                )
                assert tombstone.status == "success", (lane, tombstone)
                assert tombstone.records_tombstoned == 1

                empty = run_collector(
                    conn,
                    lane,
                    restarted,
                    idempotency_key=f"test:{lane}:run:0005",
                    limit=1,
                    observed_at=OBSERVED_AT,
                )
                assert empty.status == "empty"
                assert empty.cursor_before == {"offset": 4}
                assert empty.cursor_after == {"offset": 4}

                bad = run_collector(
                    conn,
                    lane,
                    _provider(spec, [bad_record(lane)], f"test:{lane}:bad"),
                    idempotency_key=f"test:{lane}:bad:0001",
                    observed_at=OBSERVED_AT,
                )
                assert bad.status == "failure"
                assert bad.error_code == "CollectorContractError"
                assert "/Users/" not in bad.error_detail

                unsafe = fixture_record(lane, 91)
                unsafe["privacy_level"] = (
                    "invalid" if spec.privacy_default == "public_safe" else "public_safe"
                )
                privacy = run_collector(
                    conn,
                    lane,
                    _provider(spec, [unsafe], f"test:{lane}:privacy"),
                    idempotency_key=f"test:{lane}:privacy:0001",
                    observed_at=OBSERVED_AT,
                )
                assert privacy.status == "failure"
                assert "privacy" in privacy.error_detail.lower()

                provider_failure = run_collector(
                    conn,
                    lane,
                    _provider(
                        spec,
                        [],
                        f"test:{lane}:failure",
                        failure="simulated external provider outage",
                    ),
                    idempotency_key=f"test:{lane}:failure:0001",
                    observed_at=OBSERVED_AT,
                )
                assert provider_failure.status == "failure"
                assert provider_failure.error_code == "ProviderError"

                unconfigured_provider = UnconfiguredProvider(
                    provider_name=spec.default_provider,
                    configuration_key=f"test:{lane}:unconfigured",
                )
                assert preflight_collector(conn, lane, unconfigured_provider) == "unconfigured"
                unconfigured = run_collector(
                    conn,
                    lane,
                    unconfigured_provider,
                    idempotency_key=f"test:{lane}:unconfigured:0001",
                    observed_at=OBSERVED_AT,
                )
                assert unconfigured.status == "unconfigured"
                assert unconfigured_provider.calls == 0

                father = read_father(conn, first.father_ids[0])
                assert father is not None
                assert father["source_label"] == "source: palimpsest father"
                if lane == "aichats":
                    assert father["state"] == "active"
                    assert father["metadata"]["message_count"] == 1
                else:
                    assert father["state"] == "deleted"
                assert father["privacy_level"] == spec.privacy_default
                assert "original_payload" not in father["metadata"]

                admin = read_child_admin(
                    conn,
                    spec.table,
                    AdminReadContext(
                        actor="collector-e2e",
                        reason=f"prove {lane} immutable source versions",
                    ),
                )
                expected_source_id = (
                    f"{spec.source_lane_id}:new-session-1:new-message-1"
                    if lane == "aichats" else f"{lane}-source-1"
                )
                source_one = sorted([
                    row
                    for row in admin.rows
                    if row["source_record_id"] == expected_source_id
                ], key=lambda row: row["source_version"])
                assert [row["source_version"] for row in source_one] == [1, 2]
                assert source_one[0]["is_tombstone"] is False
                assert source_one[1]["is_tombstone"] is True
                assert source_one[0]["event_at"] != source_one[0]["observed_at"]

                with conn.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT cursor, generation
                        FROM collector_checkpoints cp
                        JOIN collector_sources cs USING (collector_source_id)
                        WHERE cs.lane = %s AND cs.configuration_key = %s
                        """,
                        (lane, config),
                    )
                    checkpoint = cursor.fetchone()
                    assert checkpoint == ({"offset": 4}, 5)

                if lane == "website_events":
                    for row in source_one:
                        serialized = str(row["original_payload"])
                        assert "raw-visitor" not in serialized
                        assert "?secret=" not in serialized
                        assert "q=private" not in serialized
                        assert row["referrer_host"] == "search.example.test"
                        assert row["properties"]["prompt_text"] == "[redacted]"

            with conn.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM collector_runs")
                assert cursor.fetchone()[0] == len(LANES) * 9
                cursor.execute("SELECT count(*) FROM collector_checkpoints")
                assert cursor.fetchone()[0] == len(LANES)
                cursor.execute(
                    "SELECT count(*) FROM collector_runs WHERE status = 'failure'"
                )
                assert cursor.fetchone()[0] == len(LANES) * 3

            from psycopg2 import DatabaseError

            with pytest.raises(DatabaseError) as child_mutation:
                with conn.cursor() as cursor:
                    cursor.execute("UPDATE x SET post_text = 'rewritten'")
            assert child_mutation.value.pgcode == "55000"
            conn.rollback()
            with pytest.raises(DatabaseError) as run_mutation:
                with conn.cursor() as cursor:
                    cursor.execute("UPDATE collector_runs SET records_seen = 999")
            assert run_mutation.value.pgcode == "55000"
            conn.rollback()

            cli_input = tmp_path / "bounded-x.json"
            cli_input.write_text(
                json.dumps([fixture_record("x", 3)]),
                encoding="utf-8",
            )
            assert collector_cli(
                [
                    "--dsn",
                    dsn,
                    "run-json",
                    "--lane",
                    "x",
                    "--input",
                    str(cli_input),
                    "--config-key",
                    "test:x:cli",
                    "--idempotency-key",
                    "test:x:cli:0001",
                    "--observed-at",
                    OBSERVED_AT.isoformat(),
                ]
            ) == 0
            cli_payload = json.loads(capsys.readouterr().out)
            assert cli_payload["status"] == "success"
            assert cli_payload["records_inserted"] == 1
        finally:
            conn.rollback()
            conn.close()
