"""Direct-write meetings into the live palimpsest spine.

Every extracted meeting in meetings_index.json is upserted straight into the
palimpsest table the UI reads — no full rebuild, no frozen snapshot. Idempotent:
meetings already in the spine are left untouched; only missing ones are inserted.
This is the same "write straight to the DB" pattern AI chats already use.
"""
from __future__ import annotations

import hashlib
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import suite_db  # noqa: E402
import suite_read_api as R  # noqa: E402


def meeting_rows_from_index() -> list[dict]:
    idx = R.load_json(R.MEETING_INDEX_PATH, {"meetings": []})
    meetings = idx.get("meetings", []) if isinstance(idx, dict) else []
    rows = []
    for record in meetings:
        meeting_id = str(record.get("meeting_id") or "")
        if len(meeting_id) < 10:
            continue
        try:
            event = date.fromisoformat(meeting_id[:10])
        except ValueError:
            continue
        manifest = R.load_json(Path(str(record.get("manifest") or "")), {}) if record.get("manifest") else {}
        counts = (manifest.get("counts") or manifest.get("manifest_summary", {}).get("counts") or {}) if isinstance(manifest, dict) else {}
        tc = int(counts.get("transcript_chars") or 0)
        ss = int(counts.get("screenshots") or 0)
        fr = int(counts.get("frames_10s") or counts.get("frames") or 0)
        summary = (f"transcript {tc:,} chars · " if tc else "no transcript · ") + f"{ss} screenshots · {fr} frames"
        title = meeting_id[11:].replace("-", " ").strip() or meeting_id
        lib = R.MEETING_EXTRACTOR_ROOT / "library" / meeting_id
        rows.append({
            "meeting_id": meeting_id,
            "item": {
                "item_type": "meeting",
                "item_title": title[:240],
                "item_summary": summary[:1000],
                "item_status": "active",
                "source_name": "meetings",
                "source_table": "meeting_index_direct",
                "source_id": meeting_id,
                "source_path": str(lib),
                "happened_at": f"{event.isoformat()}T00:00:00+00:00",
                "captured_at": f"{event.isoformat()}T00:00:00+00:00",
                "privacy_level": "private",
                "node_id": "suite-v1.5-local-manager",
                "content_hash": hashlib.md5(("meeting:" + meeting_id).encode()).hexdigest()[:24],
                "metadata_json": "{}",
            },
        })
    return rows


def sync(insert_only_missing: bool = True) -> dict:
    conn = suite_db.connect_postgres() if suite_db.is_postgres() else None
    if conn is None:
        import sqlite3
        conn = sqlite3.connect(R.ROOT / "runtime" / "suite-v1.5.sqlite3")
        conn.row_factory = sqlite3.Row
    inserted, skipped, errors = [], [], []
    for row in meeting_rows_from_index():
        mid = row["meeting_id"]
        existing = conn.execute(
            "SELECT palimpsest_id FROM palimpsest WHERE kind = 'meeting' AND source_record_id = ?",
            (mid,),
        ).fetchone()
        if existing and insert_only_missing:
            skipped.append(mid)
            continue
        pid = (existing["palimpsest_id"] if existing else "item:" + hashlib.md5(("meeting:" + mid).encode()).hexdigest())
        try:
            R._insert_item_core(conn, {"item_id": pid, **row["item"]})
            inserted.append(mid)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{mid}: {exc}")
    try:
        conn.commit()
    except Exception:  # noqa: BLE001
        pass
    return {"inserted": inserted, "skipped": skipped, "errors": errors}


if __name__ == "__main__":
    result = sync()
    print("inserted:", result["inserted"])
    print("skipped (already in spine):", result["skipped"])
    print("errors:", result["errors"])
