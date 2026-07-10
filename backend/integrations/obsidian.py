"""Disposable Obsidian vault generated only from Father and relationship truth."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping, Sequence

from .contracts import (
    ExportedFile,
    IntegrationConflict,
    ObsidianVaultConfig,
    canonical_json,
    coerce_obsidian_config,
    require_configured,
    sha256_json,
)
from .repository import (
    approved_attachment_files,
    assert_replay_matches,
    export_id,
    father_state,
    fetch_active_fathers,
    fetch_current_relationships,
    get_receipt_by_idempotency,
    latest_status,
    lock_lane,
    marker_payload,
    receipt_response,
    record_failure,
    record_success,
    replace_generated_tree,
)


LANE = "obsidian"
SCHEMA_VERSION = "suite-obsidian-export-v1"


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if hasattr(value, "hex") and type(value).__name__ == "UUID":
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _wikilink(father_id: str, title: str) -> str:
    """Render an internal note link without allowing title text to alter syntax."""

    alias = " ".join(str(title).replace("|", " ").replace("[", " ").replace("]", " ").split())
    return f"[[notes/{father_id}|{alias or father_id}]]"


def _note(
    row: Mapping[str, Any],
    media: Sequence[ExportedFile],
    related: Sequence[str],
) -> bytes:
    father_id = str(row["palimpsest_id"])
    properties = {
        "suite_palimpsest_id": father_id,
        "suite_kind": str(row["kind"]),
        "suite_source_system": str(row["source_system"]),
        "suite_privacy_level": str(row["privacy_level"]),
        "suite_event_at": _json_safe(row["event_at"]),
        "suite_tags": list(row.get("tags") or []),
        "suite_content_hash": str(row["content_hash"]),
        "suite_generated": True,
        "suite_source_of_truth": False,
    }
    title = str(row.get("title") or "Untitled Father record").strip()
    body = str(row.get("body_text") or row.get("summary") or "").strip()
    lines = ["---"]
    lines.extend(f"{key}: {canonical_json(value)}" for key, value in properties.items())
    lines.extend(["---", "", f"# {title}", ""])
    if body:
        lines.extend([body, ""])
    attached = [item for item in media if item.palimpsest_id == father_id]
    if attached:
        lines.append("## Attachments")
        lines.extend(f"- ![[{item.relative_path}]]" for item in attached)
        lines.append("")
    if related:
        lines.append("## Related records")
        lines.extend(related)
        lines.append("")
    lines.extend(["---", "Generated from Palimpsest Father. Editing this file does not change Suite.", ""])
    return "\n".join(lines).encode("utf-8")


def _base() -> bytes:
    """Return a native Obsidian Bases view over generated Father notes."""

    return b'''filters:
  and:
    - 'file.ext == "md"'
    - 'file.inFolder("notes")'
properties:
  file.name:
    displayName: Note
  suite_kind:
    displayName: Kind
  suite_source_system:
    displayName: Source
  suite_privacy_level:
    displayName: Privacy
  suite_event_at:
    displayName: Event time
views:
  - type: table
    name: Father records
    order:
      - file.name
      - suite_kind
      - suite_source_system
      - suite_privacy_level
      - suite_event_at
'''


def _render(
    fathers: Sequence[Mapping[str, Any]],
    relationships: Sequence[Mapping[str, Any]],
    config: ObsidianVaultConfig,
    *,
    include_media: bool,
    source_state: Mapping[str, Any],
) -> tuple[tuple[ExportedFile, ...], dict[str, Any], int]:
    media = approved_attachment_files(
        fathers, config.approved_media_roots, public_only=False
    ) if include_media else ()
    files: list[ExportedFile] = []
    title_by_id = {
        str(row["palimpsest_id"]): str(row.get("title") or row["palimpsest_id"]).strip()
        for row in fathers
    }
    related_by_id: dict[str, list[str]] = {father_id: [] for father_id in title_by_id}
    for relationship in relationships:
        from_id = str(relationship["from_palimpsest_id"])
        to_id = str(relationship["to_palimpsest_id"])
        relationship_type = str(relationship["relationship_type"])
        if from_id in related_by_id and to_id in title_by_id:
            related_by_id[from_id].append(
                f"- `{relationship_type}` → {_wikilink(to_id, title_by_id[to_id])}"
            )
        if to_id in related_by_id and from_id in title_by_id:
            related_by_id[to_id].append(
                f"- ← `{relationship_type}` — {_wikilink(from_id, title_by_id[from_id])}"
            )
    index = [
        "# Suite",
        "",
        "Generated from Palimpsest Father. This folder is disposable.",
        "",
        "![[Suite Records.base]]",
        "",
        "## Notes",
    ]
    for row in fathers:
        father_id = str(row["palimpsest_id"])
        relative = f"notes/{father_id}.md"
        index.append(f"- {_wikilink(father_id, title_by_id[father_id])}")
        files.append(
            ExportedFile(
                relative,
                _note(row, media, tuple(sorted(related_by_id[father_id]))),
                "father_note",
                father_id,
            )
        )
    relationship_rows = [_json_safe(row) for row in relationships]
    files.extend(media)
    files.append(ExportedFile("index.md", ("\n".join(index) + "\n").encode(), "base_view"))
    files.append(ExportedFile("Suite Records.base", _base(), "base_view"))
    files.append(
        ExportedFile(
            "relationships.json",
            (canonical_json({"schema_version": SCHEMA_VERSION, "rows": relationship_rows}) + "\n").encode(),
            "relationship_index",
        )
    )
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "source": "postgresql.palimpsest",
        "source_label": "source: palimpsest father",
        "source_of_truth": False,
        "source_father_generation": int(source_state["source_father_generation"]),
        "record_count": len(fathers),
        "relationship_count": len(relationships),
        "attachment_count": len(media),
        "items": [
            {"path": item.relative_path, "sha256": item.content_hash, "bytes": item.byte_count}
            for item in files
        ],
    }
    digest = sha256_json(manifest)
    files.append(ExportedFile("manifest.json", (canonical_json(manifest) + "\n").encode(), "manifest"))
    files.append(ExportedFile(".suite-generated.json", marker_payload(LANE, digest), "manifest"))
    return tuple(files), manifest, len(media)


def status(conn: Any, raw_config: Any) -> dict[str, Any]:
    if raw_config is None:
        return {"schema_version": SCHEMA_VERSION, "state": "unconfigured", "configured": False}
    config = coerce_obsidian_config(raw_config)
    current = father_state(conn)
    latest = latest_status(conn, LANE)
    conn.rollback()
    return {
        "schema_version": SCHEMA_VERSION,
        "state": "ready" if config.configured else "unconfigured",
        "configured": config.configured,
        "target_label": config.target_label,
        "source": "postgresql.palimpsest",
        "source_label": "source: palimpsest father",
        "source_father_generation": int(current["source_father_generation"]),
        "active_father_rows": int(current["active_count"]),
        "latest_export": receipt_response(latest) if latest else None,
    }


def create_export(
    conn: Any,
    raw_config: Any,
    *,
    include_media: bool,
    idempotency_key: str,
) -> dict[str, Any]:
    config = coerce_obsidian_config(raw_config)
    require_configured(config, "obsidian_unconfigured")
    request_hash = sha256_json({"schema_version": SCHEMA_VERSION, "include_media": include_media})
    durable_id = export_id(LANE, idempotency_key)
    started = datetime.now(UTC)
    source: Mapping[str, Any] | None = None
    try:
        with conn.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        lock_lane(conn, LANE)
        existing = get_receipt_by_idempotency(conn, LANE, idempotency_key)
        if existing:
            assert_replay_matches(existing, request_hash, config.fingerprint)
            if str(existing["status"]) == "failed":
                raise IntegrationConflict("prior_export_failed", "the prior export attempt failed")
            conn.rollback()
            return {**receipt_response(existing), "replayed": True}
        source = father_state(conn)
        fathers = fetch_active_fathers(conn)
        relationships = fetch_current_relationships(conn, (str(row["palimpsest_id"]) for row in fathers))
        files, manifest, attachment_count = _render(
            fathers, relationships, config, include_media=include_media, source_state=source
        )
        replace_generated_tree(config.managed_root, LANE, files, durable_export_id=durable_id)
        receipt = record_success(
            conn, lane=LANE, durable_export_id=durable_id, idempotency_key=idempotency_key,
            request_hash=request_hash, configuration_fingerprint=config.fingerprint,
            source_state=source, schema_version=SCHEMA_VERSION, target_label=config.target_label,
            manifest=manifest, files=files, record_count=len(fathers),
            attachment_count=attachment_count, started_at=started, completed_at=datetime.now(UTC),
        )
        return {**receipt_response(receipt), "replayed": False}
    except Exception as exc:
        conn.rollback()
        if source is not None and get_receipt_by_idempotency(conn, LANE, idempotency_key) is None:
            try:
                record_failure(
                    conn, lane=LANE, durable_export_id=durable_id, idempotency_key=idempotency_key,
                    request_hash=request_hash, configuration_fingerprint=config.fingerprint,
                    source_state=source, schema_version=SCHEMA_VERSION, target_label=config.target_label,
                    failure_code="export_failed", failure_detail=type(exc).__name__,
                    started_at=started, completed_at=datetime.now(UTC),
                )
            except Exception:
                conn.rollback()
        raise
