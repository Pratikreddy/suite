from datetime import UTC, datetime
from uuid import uuid4

from backend.api_v2.models import MeetingSourceActionRequest
from backend.meetings.recover import _event_at
from backend.meetings import service


def test_meeting_recording_time_is_recovered_from_source_name():
    value = _event_at(
        "2026-07-09_screen-recording-2026-07-09-at-12-12-59-pm",
        datetime(2026, 7, 9, tzinfo=UTC),
    )
    assert value.isoformat() == "2026-07-09T12:12:59+05:30"


def test_meeting_midnight_fallback_is_not_used_when_name_has_time():
    value = _event_at(
        "2026-06-01_screen-recording-2026-06-01-at-11-03-57-am",
        datetime(2026, 6, 1, tzinfo=UTC),
    )
    assert (value.hour, value.minute, value.second) == (11, 3, 57)


def test_meeting_source_action_defaults_to_paid():
    request = MeetingSourceActionRequest(action="scan_desktop")
    assert request.transcription_mode == "paid"


def test_meeting_video_asset_uses_father_projected_manifest(tmp_path, monkeypatch):
    proxy = tmp_path / "meeting.proxy.mp4"
    proxy.write_bytes(b"video")
    meeting_id = uuid4()
    monkeypatch.setattr(
        service,
        "_meeting_row",
        lambda _connection, _meeting_id: {
            "metadata": {"artifact_manifest": {"artifacts": {"compressed_proxy": str(proxy)}}}
        },
    )

    assert service.meeting_asset(object(), meeting_id, "video", tmp_path) == proxy
