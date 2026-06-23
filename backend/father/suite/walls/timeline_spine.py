"""Deterministic SQL row contract for the Palimpsest timeline spine."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
import re
from types import MappingProxyType
from typing import Any, Mapping, Sequence


TIMELINE_TABLE_NAME = "palimpsest_timeline_spine"
TIMELINE_ID_VERSION = "timeline-v1"
JSON_COLUMNS = ("lineage_refs", "tags", "metadata")
RAW_PAYLOAD_KEYS = frozenset(
    {
        "raw_text",
        "content",
        "body",
        "transcript",
        "transcript_text",
        "messages",
        "message_text",
        "text",
        "media",
        "binary_media",
        "audio",
        "video",
        "image",
        "screenshot",
    }
)
COMMON_COLUMNS = (
    "timeline_id",
    "project_id",
    "source_system",
    "source_ref",
    "data_type",
    "event_at",
    "captured_at",
    "ingested_at",
    "lineage_refs",
    "privacy",
    "data_health",
    "tags",
    "metadata",
)


class TimelineSpineError(ValueError):
    """Raised when a timeline row cannot be normalized into the SQL contract."""


@dataclass(frozen=True)
class TimelineSpineRow:
    timeline_id: str
    project_id: str
    source_system: str
    source_ref: str
    data_type: str
    event_at: str
    captured_at: str
    ingested_at: str
    lineage_refs: tuple[str, ...]
    privacy: str
    data_health: str
    tags: tuple[str, ...] = ()
    metadata: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def to_sql_row(self) -> dict[str, str]:
        """Return a SQLite-ready row with JSON values encoded as text."""
        return {
            "timeline_id": self.timeline_id,
            "project_id": self.project_id,
            "source_system": self.source_system,
            "source_ref": self.source_ref,
            "data_type": self.data_type,
            "event_at": self.event_at,
            "captured_at": self.captured_at,
            "ingested_at": self.ingested_at,
            "lineage_refs": _json_text(self.lineage_refs),
            "privacy": self.privacy,
            "data_health": self.data_health,
            "tags": _json_text(self.tags),
            "metadata": _json_text(self.metadata),
        }


def normalize_timeline_row(row: Mapping[str, Any]) -> TimelineSpineRow:
    """Validate and normalize one future-storage row without opening a DB."""
    values = {
        key: _required_text(row, key)
        for key in ("project_id", "source_system", "source_ref", "data_type", "privacy", "data_health")
    }
    event_at = _required_timestamp(row, "event_at")
    captured_at = _required_timestamp(row, "captured_at")
    ingested_at = _required_timestamp(row, "ingested_at")
    lineage_refs = _required_text_tuple(row.get("lineage_refs"), "lineage_refs")
    tags = _text_tuple(row.get("tags"), "tags")
    metadata = _metadata(row.get("metadata"))
    timeline_id = generate_timeline_id(
        project_id=values["project_id"],
        source_system=values["source_system"],
        source_ref=values["source_ref"],
        data_type=values["data_type"],
        event_at=event_at,
    )
    supplied_id = _optional_text(row.get("timeline_id"))
    if supplied_id and supplied_id != timeline_id:
        raise TimelineSpineError("timeline_id must be software-generated from stable row fields")
    return TimelineSpineRow(
        timeline_id=timeline_id,
        event_at=event_at,
        captured_at=captured_at,
        ingested_at=ingested_at,
        lineage_refs=lineage_refs,
        tags=tags,
        metadata=MappingProxyType(metadata),
        **values,
    )


def generate_timeline_id(*, project_id: str, source_system: str, source_ref: str, data_type: str, event_at: str) -> str:
    """Return the stable software id for the timeline backbone."""
    clean_project = _slug(project_id)
    clean_type = _slug(data_type)
    basis = "|".join((TIMELINE_ID_VERSION, project_id, source_system, source_ref, data_type, event_at))
    digest = hashlib.sha256(basis.encode()).hexdigest()[:20]
    return f"timeline_{clean_project}_{clean_type}_{digest}"


def timeline_spine_ddl() -> str:
    """Return SQLite DDL for the future table; callers decide when to execute it."""
    return f"""
CREATE TABLE IF NOT EXISTS {TIMELINE_TABLE_NAME} (
    timeline_id TEXT PRIMARY KEY NOT NULL,
    project_id TEXT NOT NULL,
    source_system TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    data_type TEXT NOT NULL,
    event_at TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    ingested_at TEXT NOT NULL,
    lineage_refs TEXT NOT NULL CHECK (json_valid(lineage_refs)),
    privacy TEXT NOT NULL,
    data_health TEXT NOT NULL,
    tags TEXT NOT NULL CHECK (json_valid(tags)),
    metadata TEXT NOT NULL CHECK (json_valid(metadata)),
    UNIQUE (project_id, source_system, source_ref, data_type, event_at)
);
CREATE INDEX IF NOT EXISTS idx_palimpsest_timeline_project_event
    ON {TIMELINE_TABLE_NAME} (project_id, event_at);
CREATE INDEX IF NOT EXISTS idx_palimpsest_timeline_source
    ON {TIMELINE_TABLE_NAME} (source_system, source_ref);
""".strip()


def timeline_spine_ddl_statements() -> list[str]:
    """Return split SQLite statements for migration runners that prefer lists."""
    return [statement.strip() + ";" for statement in timeline_spine_ddl().split(";") if statement.strip()]


def _required_text(row: Mapping[str, Any], key: str) -> str:
    value = _optional_text(row.get(key))
    if not value:
        raise TimelineSpineError(f"{key} is required")
    return value


def _optional_text(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    return str(value).strip()


def _required_timestamp(row: Mapping[str, Any], key: str) -> str:
    value = _required_text(row, key)
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise TimelineSpineError(f"{key} must be an ISO timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise TimelineSpineError(f"{key} must include a timezone")
    return parsed.isoformat()


def _required_text_tuple(value: Any, key: str) -> tuple[str, ...]:
    items = _text_tuple(value, key)
    if not items:
        raise TimelineSpineError(f"{key} is required")
    return items


def _text_tuple(value: Any, key: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        raw_items: Sequence[Any] = (value,)
    elif isinstance(value, Sequence):
        raw_items = value
    else:
        raise TimelineSpineError(f"{key} must be a list of text values")
    items = tuple(dict.fromkeys(_optional_text(item) for item in raw_items if _optional_text(item)))
    return items


def _metadata(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise TimelineSpineError("metadata must be a mapping")
    _reject_raw_payload(value)
    try:
        json.dumps(value, sort_keys=True, separators=(",", ":"))
    except (TypeError, ValueError) as exc:
        raise TimelineSpineError("metadata must be JSON serializable") from exc
    return dict(value)


def _reject_raw_payload(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if str(key) in RAW_PAYLOAD_KEYS and item not in (None, "", (), [], {}):
                raise TimelineSpineError(f"raw timeline payload field is not allowed: {key}")
            _reject_raw_payload(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_raw_payload(item)


def _json_text(value: Any) -> str:
    if isinstance(value, Mapping):
        value = dict(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")[:32] or "row"
