"""Kafka-run Matrix collection followed by Whis Child/Father synchronization."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping

from backend.children.communications import matrix_collect
from backend.collectors.contracts import CollectorBatch
from backend.collectors.service import run_collector


class WhisEventsProvider:
    provider_name = "matrix_api"
    configuration_key = "matrix:whis:live-v2"
    configured = True

    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows
        self.configuration_fingerprint = hashlib.sha256(b"matrix-whis-postgresql-v1").hexdigest()

    def collect(self, cursor: Mapping[str, Any], limit: int) -> CollectorBatch:
        offset = max(0, int(cursor.get("offset") or 0))
        selected = tuple(self.rows[offset:offset + limit])
        return CollectorBatch(records=selected,next_cursor={"offset":offset+len(selected)},provider_metadata={"bounded":True,"available":len(self.rows)})


def _rows() -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for path in (matrix_collect.EVENTS_INDEX, matrix_collect.WHIS_AGENT_EVENTS_INDEX if hasattr(matrix_collect,"WHIS_AGENT_EVENTS_INDEX") else matrix_collect.COMM_ROOT / "whis-agent-events.jsonl"):
        if not Path(path).is_file():
            continue
        for line in Path(path).read_text(encoding="utf-8",errors="replace").splitlines():
            try: raw=json.loads(line)
            except json.JSONDecodeError: continue
            event_id=str(raw.get("event_id") or raw.get("send_event_id") or raw.get("id") or "")
            event_at=raw.get("happened_at") or raw.get("sent_at") or raw.get("created_at") or raw.get("captured_at")
            if not event_id or not event_at: continue
            body=str(raw.get("transcript_text") or raw.get("reply_body") or raw.get("body") or raw.get("formatted_body") or "")
            attachments=[]
            for item in raw.get("media_items") or []:
                if not isinstance(item,dict): continue
                name=Path(str(item.get("stored_path") or "")).name
                if name:
                    attachments.append({"path":f"/v2/communications/media/{name}","media_type":str(item.get("media_type") or item.get("mime_type") or "media"),"title":str(item.get("title") or item.get("media_id") or name),"transcription_status":str(item.get("transcription_status") or raw.get("transcription_status") or "")})
            by_id[event_id]={"source_record_id":event_id,"event_at":event_at,"privacy_level":"private",
                "conversation_id":str(raw.get("conversation_id") or raw.get("room_id") or "matrix"),"event_id":event_id,
                "sender":str(raw.get("sender") or raw.get("reply_name") or ""),"message_type":str(raw.get("message_type") or "m.text"),
                "body_text":body,"attachments":attachments,"title":body[:120] or f"Whis {event_id}"}
    return list(by_id.values())


def sync(payload: Mapping[str, Any], context: Any) -> Mapping[str, Any]:
    args=argparse.Namespace(homeserver="",username="",password="",ensure_room="",interval=10.0,limit=max(1,min(int(payload.get("limit") or 100),500)),materialize=False,transcribe=True,command="once")
    context.raise_if_cancelled()
    collected=matrix_collect.run_once(args)
    rows=_rows(); totals={"seen":0,"inserted":0,"unchanged":0}; father_ids=[]; batch=0
    while True:
        result=run_collector(context.connection,"communications",WhisEventsProvider(rows),idempotency_key=f"whis:{context.job_id}:{batch}",limit=1000)
        totals["seen"]+=result.records_seen;totals["inserted"]+=result.records_inserted;totals["unchanged"]+=result.records_unchanged;father_ids.extend(result.father_ids);batch+=1
        if result.records_seen<1000:break
    return {"ok":True,"matrix":collected,"counts":totals,"cache_namespace":"communications","father_ids":list(dict.fromkeys(father_ids))}
