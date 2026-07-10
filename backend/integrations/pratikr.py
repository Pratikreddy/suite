"""Approved Father-only public bundle and sanitized pratikr.com event intake."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any, Mapping, Sequence

from psycopg2.extras import RealDictCursor

from backend.collectors.contracts import CollectorBatch, ProviderError, bounded_limit
from backend.collectors.service import run_collector

from .contracts import (
    ExportedFile,
    IntegrationConflict,
    PratikrBundleConfig,
    canonical_json,
    coerce_pratikr_bundle_config,
    require_configured,
    sha256_bytes,
    sha256_json,
)
from .repository import (
    approved_attachment_files,
    assert_replay_matches,
    export_id,
    father_state,
    fetch_approved_public_fathers,
    get_receipt_by_idempotency,
    latest_status,
    lock_lane,
    marker_payload,
    receipt_response,
    record_failure,
    record_success,
    replace_generated_tree,
)


LANE = "pratikr_public_export"
SCHEMA_VERSION = "suite-pratikr-public-bundle-v1"
KIND_MAP = {
    "articles": "collector.articles",
    "charts": "collector.charts",
    "maps": "collector.maps",
    "youtube": "collector.youtube",
}
_LOCAL_PATH = re.compile(r"(?:file:|~[/\\]|/(?:Users|home|private|tmp|var|opt|etc)(?:/|\\)|[A-Za-z]:[/\\])", re.IGNORECASE)
_SECRET = re.compile(r"(?:\bBearer\s+[A-Za-z0-9._~+/=-]{12,}|\b(?:sk|ghp|github_pat|AIza)[-_A-Za-z0-9]{12,})", re.IGNORECASE)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return str(value)


def _public_links(value: Any) -> list[dict[str, str]]:
    result: list[dict[str, str]] = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, Mapping):
            continue
        raw = str(item.get("url") or item.get("href") or "").strip()
        parsed = urllib.parse.urlsplit(raw)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            continue
        result.append({"kind": str(item.get("kind") or "source")[:80], "url": raw[:2048]})
    return result


def _public_text(value: Any) -> str:
    text = str(value or "").strip()
    if _LOCAL_PATH.search(text):
        return "[REDACTED_LOCAL_PATH]"
    if _SECRET.search(text):
        return "[REDACTED]"
    return text


def _record(row: Mapping[str, Any], attachments: Sequence[ExportedFile]) -> dict[str, Any]:
    father_id = str(row["palimpsest_id"])
    return {
        "palimpsest_id": father_id,
        "kind": str(row["kind"]).removeprefix("collector."),
        "title": _public_text(row.get("title")),
        "summary": _public_text(row.get("summary")),
        "body_text": _public_text(row.get("body_text")),
        "source_system": str(row.get("source_system") or ""),
        "source_uri": next(
            (url for url in [str(row.get("source_uri") or "")] if urllib.parse.urlsplit(url).scheme in {"http", "https"}),
            None,
        ),
        "event_at": _iso(row.get("event_at")),
        "captured_at": _iso(row.get("captured_at")),
        "content_hash": str(row["content_hash"]),
        "tags": [str(tag) for tag in row.get("tags") or []],
        "links": _public_links(row.get("links")),
        "attachments": [
            item.relative_path for item in attachments if item.palimpsest_id == father_id
        ],
    }


def _render(
    fathers: Sequence[Mapping[str, Any]],
    config: PratikrBundleConfig,
    *,
    include_media: bool,
    requested_kinds: Sequence[str],
    source_state: Mapping[str, Any],
) -> tuple[tuple[ExportedFile, ...], dict[str, Any], int]:
    media = approved_attachment_files(
        fathers, config.approved_media_roots, public_only=True
    ) if include_media else ()
    records = [_record(row, media) for row in fathers]
    files: list[ExportedFile] = list(media)
    for row, record in zip(fathers, records, strict=True):
        father_id = str(row["palimpsest_id"])
        files.append(
            ExportedFile(
                f"records/{father_id}.json",
                (canonical_json(record) + "\n").encode(),
                "public_record",
                father_id,
            )
        )
    for kind in requested_kinds:
        selected = [row for row in records if row["kind"] == kind]
        payload = {"schema_version": SCHEMA_VERSION, "kind": kind, "records": selected}
        files.append(
            ExportedFile(f"data/{kind}.json", (canonical_json(payload) + "\n").encode(), "base_view")
        )
    bundle = {
        "schema_version": SCHEMA_VERSION,
        "source": "postgresql.palimpsest",
        "source_label": "source: palimpsest father",
        "father_only": True,
        "public_approval_required": True,
        "accepted_trust_only": True,
        "records": records,
    }
    files.append(ExportedFile("bundle.json", (canonical_json(bundle) + "\n").encode(), "base_view"))
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "source": "postgresql.palimpsest",
        "source_father_generation": int(source_state["source_father_generation"]),
        "record_count": len(records),
        "attachment_count": len(media),
        "kinds": list(requested_kinds),
        "items": [
            {"path": item.relative_path, "sha256": item.content_hash, "bytes": item.byte_count}
            for item in files
        ],
    }
    digest = sha256_json(manifest)
    files.append(ExportedFile("manifest.json", (canonical_json(manifest) + "\n").encode(), "manifest"))
    files.append(ExportedFile(".suite-generated.json", marker_payload(LANE, digest), "manifest"))
    return tuple(files), manifest, len(media)


def bundle_status(conn: Any, raw_config: Any) -> dict[str, Any]:
    if raw_config is None:
        return {"schema_version": SCHEMA_VERSION, "state": "unconfigured", "configured": False}
    config = coerce_pratikr_bundle_config(raw_config)
    current = father_state(conn)
    approved = fetch_approved_public_fathers(conn, config.allowed_kinds)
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
        "approved_father_rows": len(approved),
        "latest_bundle": receipt_response(latest) if latest else None,
    }


def create_bundle(
    conn: Any,
    raw_config: Any,
    *,
    kinds: Sequence[str],
    include_media: bool,
    idempotency_key: str,
) -> dict[str, Any]:
    config = coerce_pratikr_bundle_config(raw_config)
    require_configured(config, "pratikr_bundle_unconfigured")
    selected = tuple(sorted(dict.fromkeys(kinds)))
    internal_kinds = tuple(KIND_MAP[kind] for kind in selected)
    if any(kind not in config.allowed_kinds for kind in internal_kinds):
        raise ValueError("requested kind is not enabled for public export")
    request_hash = sha256_json(
        {"schema_version": SCHEMA_VERSION, "kinds": selected, "include_media": include_media}
    )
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
                raise IntegrationConflict("prior_export_failed", "the prior bundle attempt failed")
            conn.rollback()
            return {**receipt_response(existing), "replayed": True}
        source = father_state(conn)
        fathers = fetch_approved_public_fathers(conn, internal_kinds)
        files, manifest, attachment_count = _render(
            fathers, config, include_media=include_media,
            requested_kinds=selected, source_state=source,
        )
        replace_generated_tree(config.output_root, LANE, files, durable_export_id=durable_id)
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


class PratikrEventsProvider:
    """Bounded server-configured HTTP reader for the sanitized site export."""

    provider_name = "pratikr_events_api"
    configuration_key = "pratikr:monitoring_export"

    def __init__(self, url: str, token: str) -> None:
        parsed = urllib.parse.urlsplit(url.strip())
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("Pratikr events URL must be a credential-free HTTPS URL")
        self._url = urllib.parse.urlunsplit(parsed)
        self._token = token.strip()
        self.configured = bool(self._token)
        self.configuration_fingerprint = sha256_json(
            {"provider": self.provider_name, "url_hash": sha256_bytes(self._url.encode()),
             "token_hash": sha256_bytes(self._token.encode()), "contract_version": 1}
        )

    def collect(self, cursor: Mapping[str, Any], limit: int) -> CollectorBatch:
        bounded_limit(limit)
        if not self.configured:
            raise ProviderError("Pratikr events provider is unconfigured")
        since = str(cursor.get("cursor") or "")
        query = urllib.parse.urlencode({"since": since, "limit": limit})
        request = urllib.request.Request(
            f"{self._url}{'&' if '?' in self._url else '?'}{query}",
            headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                content = response.read(5_000_001)
                if len(content) > 5_000_000:
                    raise ProviderError("Pratikr event response exceeded 5 MB")
                payload = json.loads(content)
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise ProviderError(f"Pratikr event fetch failed: {type(exc).__name__}") from exc
        if not isinstance(payload, Mapping) or payload.get("schema_version") != "pratikr-monitoring-export-v1":
            raise ProviderError("Pratikr event response has an unsupported schema")
        rows = payload.get("events")
        if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
            raise ProviderError("Pratikr event response records are invalid")
        if len(rows) > limit:
            raise ProviderError("Pratikr event response exceeded the requested limit")
        return CollectorBatch(
            records=tuple(rows), next_cursor={"cursor": str(payload.get("next_cursor") or since)},
            provider_metadata={"store": str(payload.get("store") or ""), "bounded": True},
        )


def event_status(conn: Any, provider: Any | None) -> dict[str, Any]:
    configured = bool(provider and provider.configured)
    row = None
    if provider is not None:
        with conn.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(
                """
                SELECT source.status::text, source.last_started_at, source.last_finished_at,
                       source.last_error_code, checkpoint.cursor,
                       checkpoint.generation, checkpoint.last_successful_run_id
                FROM collector_sources AS source
                LEFT JOIN collector_checkpoints AS checkpoint USING(collector_source_id)
                WHERE source.lane = 'website_events' AND source.provider = %s
                  AND source.configuration_key = %s
                """,
                (provider.provider_name, provider.configuration_key),
            )
            row = cursor.fetchone()
    conn.rollback()
    return {
        "schema_version": "pratikr-events-status-v1",
        "state": str(row["status"]) if row else ("configured" if configured else "unconfigured"),
        "configured": configured,
        "source_label": "source: child table/internal",
        "last_started_at": _iso(row["last_started_at"]) if row else None,
        "last_finished_at": _iso(row["last_finished_at"]) if row else None,
        "last_error_code": str(row["last_error_code"] or "") if row else "",
        "checkpoint_generation": int(row["generation"] or 0) if row else 0,
        "last_successful_run_id": str(row["last_successful_run_id"]) if row and row["last_successful_run_id"] else None,
    }


def pull_events(conn: Any, provider: Any, *, limit: int, idempotency_key: str) -> dict[str, Any]:
    if provider is None or not provider.configured:
        raise ProviderError("Pratikr events provider is unconfigured")
    return asdict(run_collector(conn, "website_events", provider, idempotency_key=idempotency_key, limit=limit))
