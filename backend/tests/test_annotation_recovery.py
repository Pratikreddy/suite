from __future__ import annotations

import json

from backend.annotations.recovery import ANNOTATION_MARKER, scan_snapshot


def test_snapshot_scan_separates_complete_and_partial_bodies(tmp_path) -> None:
    complete = {
        "source_record_id": "10",
        "palimpsest_id": "old:10",
        "text": "Father\n\n" + ANNOTATION_MARKER + json.dumps(
            {"v": 1, "type": "tool", "tags": ["one"]}
        ) + "\n\nATTACHED_MEDIA:\nimage.png",
    }
    partial = {
        "source_record_id": "11",
        "palimpsest_id": "old:11",
        "text": "Father\n\n" + ANNOTATION_MARKER + '{"annotation_version":"x-v2-dense-relational-20260703",',
    }
    path = tmp_path / "meta.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in (complete, partial)) + "\n")

    result = scan_snapshot(path)

    assert result.total_rows == 2
    assert result.marked_rows == 2
    assert len(result.complete) == 1
    assert result.complete[0].source_record_id == "10"
    assert result.complete[0].version_key == "v1"
    assert len(result.partial) == 1
    assert result.partial[0].source_record_id == "11"
    assert result.partial[0].version_key == "v2"


def test_snapshot_scan_accepts_text_v1_marker(tmp_path) -> None:
    path = tmp_path / "meta.jsonl"
    path.write_text(
        json.dumps(
            {
                "source_record_id": "12",
                "palimpsest_id": "old:12",
                "text": ANNOTATION_MARKER + json.dumps(
                    {"v": "1", "gist": "A post discussing a possible V2 design"}
                ),
            }
        )
        + "\n"
    )

    result = scan_snapshot(path)

    assert result.complete[0].version_key == "v1"


def test_snapshot_scan_rejects_conflicting_complete_bodies(tmp_path) -> None:
    rows = [
        {
            "source_record_id": "10",
            "palimpsest_id": "old:10",
            "text": ANNOTATION_MARKER + json.dumps({"v": 1, "gist": gist}),
        }
        for gist in ("first", "second")
    ]
    path = tmp_path / "meta.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in rows) + "\n")

    try:
        scan_snapshot(path)
    except ValueError as exc:
        assert "conflicting recovered annotations" in str(exc)
    else:
        raise AssertionError("conflicting recovery bodies were accepted")
