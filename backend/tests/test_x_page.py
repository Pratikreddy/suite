import json
from pathlib import Path

from backend.api_v2.routes.x import _media_index
from backend.aichats.importer import _codex_conversations, _sha256, _web_conversations
from backend.api_v2.routes.jobs import _safe_terminal_summary
from backend.x.jobs import _export_rows


def test_x_export_uses_real_status_id_and_dedupes(tmp_path: Path) -> None:
    export = tmp_path / "threads.jsonl"
    rows = [
        {
            "post_id": 12,
            "post_url": "https://x.com/example/status/2076080795865756104",
            "post_timestamp": "2026-07-11T23:06:48Z",
            "author_handle": "example",
            "chunk_text": "first",
        },
        {
            "post_id": 99,
            "post_url": "https://x.com/example/status/2076080795865756104?ref=duplicate",
            "post_timestamp": "2026-07-11T23:06:48Z",
            "author_handle": "example",
            "chunk_text": "latest",
        },
    ]
    export.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")

    normalized, digest = _export_rows(export)

    assert len(digest) == 64
    assert len(normalized) == 1
    assert normalized[0]["source_record_id"] == "2076080795865756104"
    assert normalized[0]["conversation_id"] == "2076080795865756104"
    assert normalized[0]["post_text"] == "latest"


def test_x_media_index_keeps_downloads_and_screenshots_id_only(tmp_path: Path) -> None:
    media = tmp_path / "data/children/x/runtime/media"
    screenshots = tmp_path / "data/children/x/runtime/screenshots"
    media.mkdir(parents=True)
    screenshots.mkdir(parents=True)
    (media / "2076080795865756104.video1.mp4").write_bytes(b"video")
    (screenshots / "2076080795865756104.png").write_bytes(b"image")

    refs = _media_index(tmp_path)["2076080795865756104"]

    assert {row["kind"] for row in refs} == {"image", "video"}
    assert all(row["path"].startswith("/v2/x/posts/2076080795865756104/media/") for row in refs)
    assert all(str(tmp_path) not in row["path"] for row in refs)


def test_x_pull_status_query_is_strictly_x_only() -> None:
    source = Path("backend/api_v2/routes/x.py").read_text()
    assert "WHERE lane='x_scraper' AND job_type='x.collect_fresh'" in source
    assert "SELECT job_id, job_type, lane, status::text AS status" in source


def test_aichat_local_import_skips_an_unchanged_artifact(tmp_path: Path) -> None:
    session = tmp_path / "session.jsonl"
    session.write_text(json.dumps({"type": "session_meta", "payload": {"id": "session-1"}}) + "\n", encoding="utf-8")
    totals: dict[str, int] = {}
    rows = list(_codex_conversations((tmp_path,), known_artifact_hashes={_sha256(session)}, totals=totals))
    assert rows == []
    assert totals == {"source_files_unchanged": 1}


def test_aichat_web_import_skips_an_unchanged_artifact(tmp_path: Path) -> None:
    export = tmp_path / "conversations.json"
    export.write_text("[]", encoding="utf-8")
    totals: dict[str, int] = {}
    rows = list(_web_conversations(tmp_path, known_artifact_hashes={_sha256(export)}, totals=totals))
    assert rows == []
    assert totals == {"source_files_unchanged": 1}


def test_action_monitor_maps_durable_lanes_to_their_tool() -> None:
    source = Path("frontend/app/index.html").read_text()
    assert 'lane==="x_scraper"' in source
    assert 'lane==="website_events"' in source


def test_terminal_meeting_job_has_a_safe_human_reason() -> None:
    assert _safe_terminal_summary(
        "meeting.extract", "dead_letter", "ValueError: the selected Meeting video was not found in an approved local source", ""
    ) == "Selected video is no longer available in an approved local source."


def test_meeting_monitor_does_not_invent_frame_counts_for_paid_runs() -> None:
    source = Path("frontend/app/index.html").read_text()
    assert 'actionType.includes("paid_transcription")' in source
    assert '"Paid transcript completed."' in source
