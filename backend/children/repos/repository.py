"""Transactional PostgreSQL service for repository evidence and derived state."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Mapping, Sequence
from uuid import UUID

from backend.db.ids import palimpsest_id, registry_id

from .models import (
    SOURCE_LANES,
    RepositoryReviewRequired,
    RepositoryURL,
    RepositoryValidationError,
    canonical_json,
    checkout_id,
    mention_dedupe_key,
    mention_id,
    parse_repository_url,
    pattern_id,
    repository_id,
    sha256_payload,
    validate_git_hash,
    validate_relative_checkout_path,
)


REPO_ROW_REGISTRY_ID = registry_id("row_type", "repos", "repo")
REPO_SOURCE_REGISTRY_ID = registry_id("source_lane", "repos", "repository_identity")
MENTION_ROW_REGISTRY_ID = registry_id("row_type", "repo_mentions", "repo_mention")
CHECKOUT_ROW_REGISTRY_ID = registry_id("row_type", "repo_checkouts", "repo_checkout")
PATTERN_ROW_REGISTRY_ID = registry_id("row_type", "repo_patterns", "repo_pattern")

CHECKOUT_SOURCE_REGISTRY_IDS = {
    lane: registry_id("source_lane", "repo_checkouts", lane)
    for lane in ("local_inventory", "checkout_worker")
}
MENTION_SOURCE_REGISTRY_IDS = {
    kind: registry_id("source_lane", "repo_mentions", lane)
    for kind, lane in SOURCE_LANES.items()
}
PATTERN_SOURCE_REGISTRY_ID = registry_id("source_lane", "repo_patterns", "pattern_review")

_URL_STATUS_RANK = {"validated": 0, "corrected": 1, "verified": 2}
_PRIVACY_RANK = {"private": 0, "internal": 1, "public_safe": 2}


class RepositoryDatabaseError(RuntimeError):
    """A transactional repository operation failed."""


class RepositoryConflictError(RepositoryDatabaseError):
    """An idempotency, correction, or state-transition contract was violated."""


def _now() -> datetime:
    return datetime.now(UTC)


def _timestamp(value: datetime | str | None, field_name: str) -> datetime:
    if value is None:
        return _now()
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise RepositoryValidationError(f"{field_name} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise RepositoryValidationError(f"{field_name} must include a timezone")
    return parsed.astimezone(UTC)


def _privacy(value: str) -> str:
    privacy = str(value or "").strip().lower()
    if privacy not in _PRIVACY_RANK:
        raise RepositoryValidationError(f"unsupported privacy level: {value!r}")
    return privacy


def _metadata(value: Mapping[str, Any] | None) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, Mapping):
        raise RepositoryValidationError("metadata must be an object")
    return {str(key): item for key, item in value.items()}


def _row(cursor: Any, value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    names = [column.name if hasattr(column, "name") else column[0] for column in cursor.description]
    return dict(zip(names, value, strict=True))


def _ensure_idle(connection: Any) -> None:
    try:
        from psycopg2.extensions import TRANSACTION_STATUS_IDLE
    except ImportError as exc:  # pragma: no cover
        raise RepositoryDatabaseError("psycopg2 is required for repository writes") from exc
    if connection.get_transaction_status() != TRANSACTION_STATUS_IDLE:
        raise RepositoryDatabaseError("repository operation requires an idle PostgreSQL connection")


def _father_write(
    cursor: Any,
    *,
    father_id: UUID,
    row_registry_id: UUID,
    source_registry_id: UUID,
    stable_id: str,
    kind: str,
    title: str,
    summary: str,
    body_text: str,
    event_at: datetime,
    privacy_level: str,
    content_hash: str,
    tags: Sequence[str] = (),
    links: Sequence[Mapping[str, Any]] = (),
    metadata: Mapping[str, Any] | None = None,
    source_record_id: str | None = None,
) -> None:
    from psycopg2.extras import Json

    effective_source_record_id = str(source_record_id or stable_id)
    cursor.execute(
        """
        INSERT INTO palimpsest(
            palimpsest_id, row_type_registry_id, source_lane_registry_id,
            type_stable_id, kind, title, summary, body_text, state,
            source_system, source_record_id, event_at, captured_at,
            privacy_level, content_hash, tags, links, metadata
        ) VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, 'active',
            'repos', %s, %s, GREATEST(clock_timestamp(), %s),
            %s, %s, %s, %s, %s
        )
        ON CONFLICT (palimpsest_id) DO UPDATE SET
            title = EXCLUDED.title,
            summary = EXCLUDED.summary,
            body_text = EXCLUDED.body_text,
            state = 'active',
            event_at = EXCLUDED.event_at,
            captured_at = GREATEST(palimpsest.captured_at, EXCLUDED.captured_at),
            privacy_level = EXCLUDED.privacy_level,
            content_hash = EXCLUDED.content_hash,
            tags = EXCLUDED.tags,
            links = EXCLUDED.links,
            metadata = EXCLUDED.metadata,
            updated_at = clock_timestamp()
        """,
        (
            father_id,
            row_registry_id,
            source_registry_id,
            stable_id,
            kind,
            title,
            summary,
            body_text,
            effective_source_record_id,
            event_at,
            event_at,
            privacy_level,
            content_hash,
            list(tags),
            Json(list(links), dumps=canonical_json),
            Json(dict(metadata or {}), dumps=canonical_json),
        ),
    )


def _repository_payload(
    repository: RepositoryURL,
    *,
    url_status: str,
    description_text: str,
    default_branch: str,
    license_spdx: str,
    archived: bool,
    privacy_level: str,
    metadata: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "repo_id": str(repository_id(repository)),
        "host": repository.host,
        "owner": repository.owner,
        "name": repository.name,
        "canonical_url": repository.canonical_url,
        "clone_url": repository.clone_url,
        "url_status": url_status,
        "description_text": description_text,
        "default_branch": default_branch,
        "license_spdx": license_spdx,
        "archived": bool(archived),
        "privacy_level": privacy_level,
        "metadata": dict(metadata),
    }


def _upsert_repository(
    cursor: Any,
    repository: RepositoryURL,
    *,
    url_status: str,
    metadata: Mapping[str, Any] | None,
    privacy_level: str,
    event_at: datetime,
) -> dict[str, Any]:
    from psycopg2.extras import Json, RealDictCursor

    if url_status not in _URL_STATUS_RANK:
        raise RepositoryValidationError(f"unsupported URL status: {url_status!r}")
    child_id = repository_id(repository)
    cursor.execute("SELECT * FROM repos WHERE repo_id = %s FOR UPDATE", (child_id,))
    existing_raw = cursor.fetchone()
    existing = _row(cursor, existing_raw) if existing_raw is not None else None
    incoming_metadata = _metadata(metadata)
    effective_status = url_status
    merged_metadata = incoming_metadata
    description = str(incoming_metadata.get("description") or "").strip()[:4000]
    license_spdx = str(incoming_metadata.get("license_spdx") or "NOASSERTION").strip()[:80]
    archived = bool(incoming_metadata.get("archived", False))
    default_branch = str(incoming_metadata.get("default_branch") or "").strip()[:240]
    effective_privacy = privacy_level
    if existing is not None:
        if (
            existing["host"],
            existing["owner"],
            existing["name"],
            existing["canonical_url"],
        ) != (repository.host, repository.owner, repository.name, repository.canonical_url):
            raise RepositoryConflictError("deterministic repo_id is already bound to another identity")
        effective_status = max(
            (str(existing["url_status"]), url_status), key=lambda item: _URL_STATUS_RANK[item]
        )
        merged_metadata = {**dict(existing.get("metadata_json") or {}), **incoming_metadata}
        description = description or str(existing.get("description_text") or "")
        license_spdx = (
            license_spdx
            if license_spdx != "NOASSERTION"
            else str(existing.get("license_spdx") or "NOASSERTION")
        )
        archived = bool(incoming_metadata.get("archived", existing.get("archived", False)))
        default_branch = default_branch or str(existing.get("default_branch") or "")
        effective_privacy = min(
            (str(existing.get("privacy_level")), privacy_level),
            key=lambda item: _PRIVACY_RANK[item],
        )

    payload = _repository_payload(
        repository,
        url_status=effective_status,
        description_text=description,
        default_branch=default_branch,
        license_spdx=license_spdx,
        archived=archived,
        privacy_level=effective_privacy,
        metadata=merged_metadata,
    )
    content_hash = sha256_payload(payload)
    father_id = palimpsest_id(REPO_ROW_REGISTRY_ID, REPO_SOURCE_REGISTRY_ID, str(child_id))
    _father_write(
        cursor,
        father_id=father_id,
        row_registry_id=REPO_ROW_REGISTRY_ID,
        source_registry_id=REPO_SOURCE_REGISTRY_ID,
        stable_id=str(child_id),
        kind="repos.repo",
        title=repository.full_name,
        summary=description or repository.canonical_url,
        body_text=repository.canonical_url,
        event_at=event_at,
        privacy_level=effective_privacy,
        content_hash=content_hash,
        tags=("repository", repository.host),
        links=({"kind": "canonical", "url": repository.canonical_url},),
        metadata={**payload, "durable_source": "postgresql.repos"},
    )
    cursor.execute(
        """
        INSERT INTO repos(
            repo_id, registry_id, source_lane_registry_id, palimpsest_id,
            host, owner, name, canonical_url, clone_url, url_status,
            default_branch, description_text, license_spdx, archived,
            metadata_json, privacy_level, content_hash
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                  %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (repo_id) DO UPDATE SET
            url_status = EXCLUDED.url_status,
            default_branch = EXCLUDED.default_branch,
            description_text = EXCLUDED.description_text,
            license_spdx = EXCLUDED.license_spdx,
            archived = EXCLUDED.archived,
            metadata_json = EXCLUDED.metadata_json,
            privacy_level = EXCLUDED.privacy_level,
            content_hash = EXCLUDED.content_hash
        RETURNING *
        """,
        (
            child_id,
            REPO_ROW_REGISTRY_ID,
            REPO_SOURCE_REGISTRY_ID,
            father_id,
            repository.host,
            repository.owner,
            repository.name,
            repository.canonical_url,
            repository.clone_url,
            effective_status,
            default_branch,
            description,
            license_spdx,
            archived,
            Json(merged_metadata),
            effective_privacy,
            content_hash,
        ),
    )
    return _row(cursor, cursor.fetchone())


def record_mention(
    connection: Any,
    *,
    source_kind: str,
    source_record_id: str,
    source_palimpsest_id: UUID | str,
    raw_url: str,
    source_parent_type: str = "",
    source_parent_id: str = "",
    source_author: str = "",
    candidate_text: str = "",
    mentioned_at: datetime | str | None = None,
    captured_at: datetime | str | None = None,
    privacy_level: str = "internal",
    metadata: Mapping[str, Any] | None = None,
    force_review_reason: str = "",
    resolved_url_status: str = "validated",
) -> tuple[dict[str, Any], bool]:
    """Record one exact source occurrence and resolve only unambiguous URLs."""

    if source_kind not in MENTION_SOURCE_REGISTRY_IDS:
        raise RepositoryValidationError(f"unsupported source kind: {source_kind!r}")
    source_record = str(source_record_id or "").strip()
    if not source_record:
        raise RepositoryValidationError("source_record_id is required")
    source_father_id = UUID(str(source_palimpsest_id))
    raw = str(raw_url or "").strip()
    child_id = mention_id(source_kind, source_record, raw)
    dedupe = mention_dedupe_key(source_kind, source_record, raw)
    mentioned = _timestamp(mentioned_at, "mentioned_at")
    captured = _timestamp(captured_at, "captured_at")
    privacy = _privacy(privacy_level)
    mention_metadata = _metadata(metadata)
    if resolved_url_status not in _URL_STATUS_RANK:
        raise RepositoryValidationError(f"unsupported resolved URL status: {resolved_url_status!r}")

    repository: RepositoryURL | None = None
    review_reason = str(force_review_reason or "").strip()
    if not review_reason:
        try:
            repository = parse_repository_url(raw)
        except RepositoryReviewRequired as exc:
            review_reason = exc.reason
    resolution = "linked" if repository is not None else "review"

    _ensure_idle(connection)
    try:
        from psycopg2.extras import Json, RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SET LOCAL statement_timeout = 30000")
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (f"repos:mention:{dedupe}",),
            )
            cursor.execute("SELECT * FROM repo_mentions WHERE mention_id = %s", (child_id,))
            prior_raw = cursor.fetchone()
            if prior_raw is not None:
                prior = _row(cursor, prior_raw)
                if (
                    str(prior["source_palimpsest_id"]) != str(source_father_id)
                    or str(prior["dedupe_key"]) != dedupe
                ):
                    raise RepositoryConflictError("mention identity is already bound to different source evidence")
                connection.commit()
                return prior, False

            resolved: dict[str, Any] | None = None
            if repository is not None:
                resolved = _upsert_repository(
                    cursor,
                    repository,
                    url_status=resolved_url_status,
                    metadata=mention_metadata.get("repository")
                    if isinstance(mention_metadata.get("repository"), Mapping)
                    else {},
                    privacy_level=privacy,
                    event_at=mentioned,
                )
            payload = {
                "mention_id": str(child_id),
                "source_kind": source_kind,
                "source_record_id": source_record,
                "source_palimpsest_id": str(source_father_id),
                "source_parent_type": source_parent_type,
                "source_parent_id": source_parent_id,
                "source_author": source_author,
                "raw_url": raw,
                "candidate_text": candidate_text,
                "normalized_url": repository.canonical_url if repository else None,
                "resolution": resolution,
                "review_reason": review_reason,
                "metadata": mention_metadata,
            }
            content_hash = sha256_payload(payload)
            cursor.execute(
                """
                INSERT INTO repo_mentions(
                    mention_id, registry_id, source_lane_registry_id,
                    source_palimpsest_id, repo_id, resolved_repo_palimpsest_id,
                    source_kind, source_record_id, source_parent_type, source_parent_id,
                    source_author, raw_url, candidate_text, normalized_url, resolution,
                    review_reason, correction_json, dedupe_key, mentioned_at, captured_at,
                    privacy_level, metadata_json, content_hash
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, '{}'::jsonb, %s, %s, %s,
                    %s, %s, %s
                )
                RETURNING *
                """,
                (
                    child_id,
                    MENTION_ROW_REGISTRY_ID,
                    MENTION_SOURCE_REGISTRY_IDS[source_kind],
                    source_father_id,
                    resolved["repo_id"] if resolved else None,
                    resolved["palimpsest_id"] if resolved else None,
                    source_kind,
                    source_record,
                    str(source_parent_type or "").strip(),
                    str(source_parent_id or "").strip(),
                    str(source_author or "").strip()[:240],
                    raw,
                    str(candidate_text or "")[:8000],
                    repository.canonical_url if repository else None,
                    resolution,
                    review_reason,
                    dedupe,
                    mentioned,
                    captured,
                    privacy,
                    Json(mention_metadata),
                    content_hash,
                ),
            )
            created = _row(cursor, cursor.fetchone())
        connection.commit()
        return created, True
    except (RepositoryValidationError, RepositoryConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise RepositoryDatabaseError(f"recording repository mention failed: {exc}") from exc


def correct_mention(
    connection: Any,
    *,
    mention_id_value: UUID | str,
    corrected_url: str,
    corrected_by: str,
    reason: str,
    metadata: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Resolve a review row while retaining its raw URL and source Father."""

    child_id = UUID(str(mention_id_value))
    repository = parse_repository_url(corrected_url)
    actor = str(corrected_by or "").strip()
    correction_reason = str(reason or "").strip()
    if not actor or not correction_reason:
        raise RepositoryValidationError("corrected_by and reason are required")
    correction_metadata = _metadata(metadata)
    _ensure_idle(connection)
    try:
        from psycopg2.extras import Json, RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SELECT * FROM repo_mentions WHERE mention_id = %s FOR UPDATE", (child_id,))
            raw = cursor.fetchone()
            if raw is None:
                raise RepositoryConflictError(f"unknown repo mention: {child_id}")
            mention = _row(cursor, raw)
            if mention["resolution"] == "linked":
                if mention["normalized_url"] != repository.canonical_url:
                    raise RepositoryConflictError("linked mention cannot be silently corrected to another repo")
                cursor.execute("SELECT * FROM repos WHERE repo_id = %s", (mention["repo_id"],))
                resolved_existing = _row(cursor, cursor.fetchone())
                connection.commit()
                return mention, resolved_existing

            resolved = _upsert_repository(
                cursor,
                repository,
                url_status="corrected",
                metadata=correction_metadata,
                privacy_level=str(mention["privacy_level"]),
                event_at=mention["mentioned_at"],
            )
            correction = {
                "corrected_url": repository.canonical_url,
                "corrected_by": actor,
                "reason": correction_reason,
                "corrected_at": _now().isoformat(),
                "metadata": correction_metadata,
            }
            payload = {
                "mention_id": str(child_id),
                "source_kind": str(mention["source_kind"]),
                "source_record_id": mention["source_record_id"],
                "source_palimpsest_id": str(mention["source_palimpsest_id"]),
                "raw_url": mention["raw_url"],
                "normalized_url": repository.canonical_url,
                "resolution": "linked",
                "correction": correction,
                "metadata": dict(mention["metadata_json"] or {}),
            }
            cursor.execute(
                """
                UPDATE repo_mentions SET
                    repo_id = %s,
                    resolved_repo_palimpsest_id = %s,
                    normalized_url = %s,
                    resolution = 'linked',
                    review_reason = '',
                    correction_json = %s,
                    content_hash = %s
                WHERE mention_id = %s
                RETURNING *
                """,
                (
                    resolved["repo_id"],
                    resolved["palimpsest_id"],
                    repository.canonical_url,
                    Json(correction),
                    sha256_payload(payload),
                    child_id,
                ),
            )
            updated = _row(cursor, cursor.fetchone())
        connection.commit()
        return updated, resolved
    except (RepositoryValidationError, RepositoryConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise RepositoryDatabaseError(f"correcting repository mention failed: {exc}") from exc


def ensure_inventory_source_father(
    connection: Any,
    *,
    source_record_id: str,
    raw_url: str,
    observation: Mapping[str, Any],
    observed_at: datetime | str | None = None,
    privacy_level: str = "internal",
) -> UUID:
    """Create one local-path source receipt, not a repository identity Father."""

    source_record = str(source_record_id or "").strip()
    child_id = mention_id("local_inventory", source_record, str(raw_url).strip())
    row_registry = MENTION_ROW_REGISTRY_ID
    source_registry = MENTION_SOURCE_REGISTRY_IDS["local_inventory"]
    father_id = palimpsest_id(row_registry, source_registry, str(child_id))
    event_at = _timestamp(observed_at, "observed_at")
    privacy = _privacy(privacy_level)
    payload = {
        "kind": "local_repository_inventory_source",
        "source_record_id": source_record,
        "raw_url": str(raw_url).strip(),
        "observation": dict(observation),
    }
    content_hash = sha256_payload(payload)
    _ensure_idle(connection)
    try:
        with connection.cursor() as cursor:
            cursor.execute("BEGIN")
            _father_write(
                cursor,
                father_id=father_id,
                row_registry_id=row_registry,
                source_registry_id=source_registry,
                stable_id=str(child_id),
                kind="repos.inventory_source",
                title=f"Local repository inventory · {source_record}",
                summary="Read-only local Git inventory source receipt.",
                body_text=str(raw_url).strip(),
                event_at=event_at,
                privacy_level=privacy,
                content_hash=content_hash,
                tags=("repository", "local-inventory", "source-receipt"),
                metadata={**payload, "is_repository_identity": False},
                source_record_id=source_record,
            )
        connection.commit()
        return father_id
    except Exception as exc:
        connection.rollback()
        raise RepositoryDatabaseError(f"creating inventory source Father failed: {exc}") from exc


def _checkout_payload(values: Mapping[str, Any]) -> dict[str, Any]:
    keys = (
        "checkout_id",
        "repo_id",
        "relative_path",
        "requested_ref",
        "expected_commit_sha",
        "observed_remote_url",
        "commit_sha",
        "tree_hash",
        "size_bytes",
        "file_count",
        "status",
        "attempt_count",
        "max_attempts",
        "last_error",
        "scan_json",
    )
    return {key: values.get(key) for key in keys}


def _write_checkout_father(cursor: Any, values: Mapping[str, Any]) -> None:
    status = str(values["status"])
    child_id = UUID(str(values["checkout_id"]))
    row_registry = UUID(str(values["registry_id"]))
    source_registry = UUID(str(values["source_lane_registry_id"]))
    father_id = UUID(str(values["palimpsest_id"]))
    _father_write(
        cursor,
        father_id=father_id,
        row_registry_id=row_registry,
        source_registry_id=source_registry,
        stable_id=str(child_id),
        kind="repos.repo_checkout",
        title=f"Repository checkout · {values['relative_path']}",
        summary=f"Derived local checkout status: {status}",
        body_text=str(values.get("last_error") or values.get("observed_remote_url") or ""),
        event_at=_now(),
        privacy_level=str(values["privacy_level"]),
        content_hash=str(values["content_hash"]),
        tags=("repository", "checkout", status),
        metadata={**_checkout_payload(values), "durable_truth": False},
    )


def queue_checkout(
    connection: Any,
    *,
    repo_id_value: UUID | str,
    requested_by_mention_id: UUID | str | None = None,
    requested_ref: str = "HEAD",
    expected_commit_sha: str | None = None,
    max_attempts: int = 3,
) -> tuple[dict[str, Any], bool]:
    """Create an idempotent disabled-by-default checkout work item."""

    child_repo_id = UUID(str(repo_id_value))
    expected_commit = (
        validate_git_hash(expected_commit_sha, "expected_commit_sha") if expected_commit_sha else None
    )
    attempts = int(max_attempts)
    if attempts < 1 or attempts > 5:
        raise RepositoryValidationError("max_attempts must be between 1 and 5")
    requested_ref = str(requested_ref or "HEAD").strip()
    if (
        not requested_ref
        or requested_ref.startswith("-")
        or len(requested_ref) > 240
        or any(ch.isspace() for ch in requested_ref)
    ):
        raise RepositoryValidationError("requested_ref is invalid")
    _ensure_idle(connection)
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SELECT * FROM repos WHERE repo_id = %s FOR SHARE", (child_repo_id,))
            repo_raw = cursor.fetchone()
            if repo_raw is None:
                raise RepositoryConflictError(f"unknown canonical repository: {child_repo_id}")
            repo = _row(cursor, repo_raw)
            repository = parse_repository_url(repo["canonical_url"])
            relative = validate_relative_checkout_path(repository.relative_checkout_path)
            child_id = checkout_id(child_repo_id, relative)
            source_registry = CHECKOUT_SOURCE_REGISTRY_IDS["checkout_worker"]
            father_id = palimpsest_id(CHECKOUT_ROW_REGISTRY_ID, source_registry, str(child_id))
            values: dict[str, Any] = {
                "checkout_id": child_id,
                "registry_id": CHECKOUT_ROW_REGISTRY_ID,
                "source_lane_registry_id": source_registry,
                "palimpsest_id": father_id,
                "repo_id": child_repo_id,
                "requested_by_mention_id": UUID(str(requested_by_mention_id))
                if requested_by_mention_id
                else None,
                "relative_path": relative,
                "requested_ref": requested_ref,
                "expected_commit_sha": expected_commit,
                "observed_remote_url": "",
                "commit_sha": None,
                "tree_hash": None,
                "size_bytes": 0,
                "file_count": 0,
                "status": "queued",
                "attempt_count": 0,
                "max_attempts": attempts,
                "last_error": "",
                "scan_json": {},
                "privacy_level": str(repo["privacy_level"]),
            }
            values["content_hash"] = sha256_payload(_checkout_payload(values))
            cursor.execute("SELECT * FROM repo_checkouts WHERE checkout_id = %s", (child_id,))
            prior_raw = cursor.fetchone()
            if prior_raw is not None:
                prior = _row(cursor, prior_raw)
                if (
                    prior["requested_ref"] != requested_ref
                    or prior["expected_commit_sha"] != expected_commit
                ):
                    raise RepositoryConflictError("checkout identity already exists with another ref/commit")
                connection.commit()
                return prior, False
            _write_checkout_father(cursor, values)
            cursor.execute(
                """
                INSERT INTO repo_checkouts(
                    checkout_id, registry_id, source_lane_registry_id, palimpsest_id,
                    repo_id, requested_by_mention_id, relative_path, requested_ref,
                    expected_commit_sha, status, max_attempts, privacy_level, content_hash
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'queued', %s, %s, %s)
                RETURNING *
                """,
                (
                    child_id,
                    CHECKOUT_ROW_REGISTRY_ID,
                    source_registry,
                    father_id,
                    child_repo_id,
                    values["requested_by_mention_id"],
                    relative,
                    requested_ref,
                    expected_commit,
                    attempts,
                    values["privacy_level"],
                    values["content_hash"],
                ),
            )
            created = _row(cursor, cursor.fetchone())
        connection.commit()
        return created, True
    except (RepositoryValidationError, RepositoryConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise RepositoryDatabaseError(f"queueing repository checkout failed: {exc}") from exc


def begin_checkout_attempt(connection: Any, checkout_id_value: UUID | str) -> tuple[dict[str, Any], bool]:
    """Atomically claim one queued/failed checkout; verified rows are idempotent."""

    child_id = UUID(str(checkout_id_value))
    _ensure_idle(connection)
    try:
        from psycopg2.extras import RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SELECT * FROM repo_checkouts WHERE checkout_id = %s FOR UPDATE", (child_id,))
            raw = cursor.fetchone()
            if raw is None:
                raise RepositoryConflictError(f"unknown checkout: {child_id}")
            current = _row(cursor, raw)
            if current["status"] == "verified":
                connection.commit()
                return current, False
            if current["status"] not in {"queued", "failed", "missing"}:
                raise RepositoryConflictError(f"checkout cannot start from {current['status']}")
            if int(current["attempt_count"]) >= int(current["max_attempts"]):
                raise RepositoryConflictError("checkout retry limit reached")
            current.update(
                status="in_progress",
                attempt_count=int(current["attempt_count"]) + 1,
                started_at=_now(),
                last_error="",
                verified_at=None,
            )
            current["content_hash"] = sha256_payload(_checkout_payload(current))
            _write_checkout_father(cursor, current)
            cursor.execute(
                """
                UPDATE repo_checkouts SET
                    status = 'in_progress', attempt_count = %s, started_at = %s,
                    last_error = '', verified_at = NULL, content_hash = %s
                WHERE checkout_id = %s
                RETURNING *
                """,
                (current["attempt_count"], current["started_at"], current["content_hash"], child_id),
            )
            claimed = _row(cursor, cursor.fetchone())
        connection.commit()
        return claimed, True
    except (RepositoryValidationError, RepositoryConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise RepositoryDatabaseError(f"claiming repository checkout failed: {exc}") from exc


def finish_checkout_attempt(
    connection: Any,
    *,
    checkout_id_value: UUID | str,
    status: str,
    observed_remote_url: str = "",
    commit_sha: str | None = None,
    tree_hash: str | None = None,
    size_bytes: int = 0,
    file_count: int = 0,
    last_error: str = "",
    scan: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if status not in {"verified", "failed", "review_required", "missing"}:
        raise RepositoryValidationError(f"unsupported checkout finish status: {status!r}")
    commit = validate_git_hash(commit_sha, "commit_sha") if commit_sha else None
    tree = validate_git_hash(tree_hash, "tree_hash") if tree_hash else None
    if status == "verified" and (not observed_remote_url or not commit or not tree or last_error):
        raise RepositoryValidationError("verified checkout requires remote, commit, tree, and no error")
    if status in {"failed", "review_required"} and not str(last_error or "").strip():
        raise RepositoryValidationError(f"{status} checkout requires an error")
    child_id = UUID(str(checkout_id_value))
    scan_json = _metadata(scan)
    _ensure_idle(connection)
    try:
        from psycopg2.extras import Json, RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SELECT * FROM repo_checkouts WHERE checkout_id = %s FOR UPDATE", (child_id,))
            raw = cursor.fetchone()
            if raw is None:
                raise RepositoryConflictError(f"unknown checkout: {child_id}")
            current = _row(cursor, raw)
            if current["status"] != "in_progress" and not (
                current["source_lane_registry_id"] == CHECKOUT_SOURCE_REGISTRY_IDS["local_inventory"]
            ):
                raise RepositoryConflictError(f"checkout cannot finish from {current['status']}")
            finished_at = _now()
            current.update(
                status=status,
                observed_remote_url=str(observed_remote_url or "")[:2048],
                commit_sha=commit,
                tree_hash=tree,
                size_bytes=max(0, int(size_bytes)),
                file_count=max(0, int(file_count)),
                last_error=str(last_error or "")[:4000],
                scan_json=scan_json,
                scanned_at=finished_at,
                verified_at=finished_at if status == "verified" else None,
            )
            current["content_hash"] = sha256_payload(_checkout_payload(current))
            _write_checkout_father(cursor, current)
            cursor.execute(
                """
                UPDATE repo_checkouts SET
                    status = %s, observed_remote_url = %s, commit_sha = %s, tree_hash = %s,
                    size_bytes = %s, file_count = %s, last_error = %s, scan_json = %s,
                    scanned_at = %s, verified_at = %s, content_hash = %s
                WHERE checkout_id = %s
                RETURNING *
                """,
                (
                    status,
                    current["observed_remote_url"],
                    commit,
                    tree,
                    current["size_bytes"],
                    current["file_count"],
                    current["last_error"],
                    Json(scan_json),
                    finished_at,
                    current["verified_at"],
                    current["content_hash"],
                    child_id,
                ),
            )
            finished = _row(cursor, cursor.fetchone())
        connection.commit()
        return finished
    except (RepositoryValidationError, RepositoryConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise RepositoryDatabaseError(f"finishing repository checkout failed: {exc}") from exc


def record_inventory_checkout(
    connection: Any,
    *,
    repo_id_value: UUID | str,
    mention_id_value: UUID | str,
    observed_remote_url: str,
    commit_sha: str,
    tree_hash: str,
    size_bytes: int,
    file_count: int,
    scan: Mapping[str, Any],
) -> tuple[dict[str, Any], bool]:
    """Reconcile one verified pre-existing checkout without cloning or running it."""

    child_repo_id = UUID(str(repo_id_value))
    commit = validate_git_hash(commit_sha, "commit_sha")
    tree = validate_git_hash(tree_hash, "tree_hash")
    _ensure_idle(connection)
    try:
        from psycopg2.extras import Json, RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SELECT * FROM repos WHERE repo_id = %s FOR SHARE", (child_repo_id,))
            raw_repo = cursor.fetchone()
            if raw_repo is None:
                raise RepositoryConflictError(f"unknown canonical repository: {child_repo_id}")
            repo = _row(cursor, raw_repo)
            relative = parse_repository_url(repo["canonical_url"]).relative_checkout_path
            child_id = checkout_id(child_repo_id, relative)
            source_registry = CHECKOUT_SOURCE_REGISTRY_IDS["local_inventory"]
            father_id = palimpsest_id(CHECKOUT_ROW_REGISTRY_ID, source_registry, str(child_id))
            now = _now()
            cursor.execute("SELECT * FROM repo_checkouts WHERE checkout_id = %s FOR UPDATE", (child_id,))
            prior_raw = cursor.fetchone()
            created = prior_raw is None
            prior = _row(cursor, prior_raw) if prior_raw is not None else {}
            values: dict[str, Any] = {
                "checkout_id": child_id,
                "registry_id": prior.get("registry_id", CHECKOUT_ROW_REGISTRY_ID),
                "source_lane_registry_id": prior.get("source_lane_registry_id", source_registry),
                "palimpsest_id": prior.get("palimpsest_id", father_id),
                "repo_id": child_repo_id,
                "requested_by_mention_id": UUID(str(mention_id_value)),
                "relative_path": relative,
                "requested_ref": prior.get("requested_ref", "HEAD"),
                "expected_commit_sha": prior.get("expected_commit_sha"),
                "observed_remote_url": observed_remote_url,
                "commit_sha": commit,
                "tree_hash": tree,
                "size_bytes": max(0, int(size_bytes)),
                "file_count": max(0, int(file_count)),
                "status": "verified",
                "attempt_count": int(prior.get("attempt_count", 0)),
                "max_attempts": int(prior.get("max_attempts", 3)),
                "last_error": "",
                "scan_json": _metadata(scan),
                "privacy_level": str(repo["privacy_level"]),
                "queued_at": prior.get("queued_at", now),
                "scanned_at": now,
                "verified_at": now,
            }
            values["content_hash"] = sha256_payload(_checkout_payload(values))
            _write_checkout_father(cursor, values)
            cursor.execute(
                """
                INSERT INTO repo_checkouts(
                    checkout_id, registry_id, source_lane_registry_id, palimpsest_id,
                    repo_id, requested_by_mention_id, relative_path, requested_ref,
                    expected_commit_sha, observed_remote_url, commit_sha, tree_hash,
                    size_bytes, file_count, status, attempt_count, max_attempts,
                    last_error, scan_json, privacy_level, content_hash,
                    queued_at, scanned_at, verified_at
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, 'verified', %s, %s,
                    '', %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (checkout_id) DO UPDATE SET
                    requested_by_mention_id = EXCLUDED.requested_by_mention_id,
                    observed_remote_url = EXCLUDED.observed_remote_url,
                    commit_sha = EXCLUDED.commit_sha,
                    tree_hash = EXCLUDED.tree_hash,
                    size_bytes = EXCLUDED.size_bytes,
                    file_count = EXCLUDED.file_count,
                    status = 'verified',
                    last_error = '',
                    scan_json = EXCLUDED.scan_json,
                    scanned_at = EXCLUDED.scanned_at,
                    verified_at = EXCLUDED.verified_at,
                    content_hash = EXCLUDED.content_hash
                RETURNING *
                """,
                (
                    values["checkout_id"],
                    values["registry_id"],
                    values["source_lane_registry_id"],
                    values["palimpsest_id"],
                    child_repo_id,
                    values["requested_by_mention_id"],
                    relative,
                    values["requested_ref"],
                    values["expected_commit_sha"],
                    observed_remote_url,
                    commit,
                    tree,
                    values["size_bytes"],
                    values["file_count"],
                    values["attempt_count"],
                    values["max_attempts"],
                    Json(values["scan_json"]),
                    values["privacy_level"],
                    values["content_hash"],
                    values["queued_at"],
                    now,
                    now,
                ),
            )
            checkout = _row(cursor, cursor.fetchone())
        connection.commit()
        return checkout, created
    except (RepositoryValidationError, RepositoryConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise RepositoryDatabaseError(f"recording inventory checkout failed: {exc}") from exc


def record_pattern(
    connection: Any,
    *,
    repo_id_value: UUID | str,
    pattern_key: str,
    title: str,
    idea_markdown: str,
    source_commit_sha: str,
    license_spdx: str,
    license_status: str,
    evidence: Sequence[Mapping[str, Any]],
    task_mapping: Sequence[Mapping[str, Any]],
    status: str = "reviewed",
    reviewed_by: str = "",
    metadata: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], bool]:
    """Store one reviewed idea; never copy code without license/task evidence."""

    if status not in {"draft", "reviewed", "adopted", "rejected"}:
        raise RepositoryValidationError(f"unsupported pattern status: {status!r}")
    if license_status not in {"unknown", "review", "compatible", "incompatible"}:
        raise RepositoryValidationError(f"unsupported license status: {license_status!r}")
    if status != "draft" and (not reviewed_by.strip() or not evidence or not task_mapping):
        raise RepositoryValidationError("reviewed patterns require reviewer, evidence, and task mapping")
    if status == "adopted" and license_status != "compatible":
        raise RepositoryValidationError("adopted patterns require a compatible license")
    for index, item in enumerate(evidence):
        if not isinstance(item, Mapping) or not str(item.get("path") or "").strip():
            raise RepositoryValidationError(f"evidence[{index}] requires a repository-relative path")
    for index, item in enumerate(task_mapping):
        if not isinstance(item, Mapping) or not str(item.get("task_id") or "").strip():
            raise RepositoryValidationError(f"task_mapping[{index}] requires task_id")
    child_repo_id = UUID(str(repo_id_value))
    commit = validate_git_hash(source_commit_sha, "source_commit_sha")
    child_id = pattern_id(child_repo_id, pattern_key, commit)
    pattern_metadata = _metadata(metadata)
    reviewed_at = _now() if status != "draft" else None
    payload = {
        "pattern_id": str(child_id),
        "repo_id": str(child_repo_id),
        "pattern_key": pattern_key,
        "title": title,
        "idea_markdown": idea_markdown,
        "source_commit_sha": commit,
        "license_spdx": license_spdx,
        "license_status": license_status,
        "evidence": list(evidence),
        "task_mapping": list(task_mapping),
        "status": status,
        "reviewed_by": reviewed_by,
        "metadata": pattern_metadata,
    }
    content_hash = sha256_payload(payload)
    father_id = palimpsest_id(PATTERN_ROW_REGISTRY_ID, PATTERN_SOURCE_REGISTRY_ID, str(child_id))
    _ensure_idle(connection)
    try:
        from psycopg2.extras import Json, RealDictCursor

        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("BEGIN")
            cursor.execute("SELECT canonical_url, privacy_level FROM repos WHERE repo_id = %s", (child_repo_id,))
            repo_raw = cursor.fetchone()
            if repo_raw is None:
                raise RepositoryConflictError(f"unknown canonical repository: {child_repo_id}")
            repo = _row(cursor, repo_raw)
            cursor.execute("SELECT * FROM repo_patterns WHERE pattern_id = %s", (child_id,))
            prior_raw = cursor.fetchone()
            if prior_raw is not None:
                prior = _row(cursor, prior_raw)
                if prior["content_hash"] != content_hash:
                    raise RepositoryConflictError("pattern identity already exists with different content")
                connection.commit()
                return prior, False
            _father_write(
                cursor,
                father_id=father_id,
                row_registry_id=PATTERN_ROW_REGISTRY_ID,
                source_registry_id=PATTERN_SOURCE_REGISTRY_ID,
                stable_id=str(child_id),
                kind="repos.repo_pattern",
                title=title,
                summary=idea_markdown[:1000],
                body_text=idea_markdown,
                event_at=reviewed_at or _now(),
                privacy_level=str(repo["privacy_level"]),
                content_hash=content_hash,
                tags=("repository", "reviewed-pattern", status),
                links=({"kind": "repository", "url": repo["canonical_url"]},),
                metadata=payload,
            )
            cursor.execute(
                """
                INSERT INTO repo_patterns(
                    pattern_id, registry_id, source_lane_registry_id, palimpsest_id,
                    repo_id, pattern_key, title, idea_markdown, source_commit_sha,
                    license_spdx, license_status, evidence_json, task_mapping_json,
                    status, reviewed_by, reviewed_at, metadata_json, privacy_level, content_hash
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                RETURNING *
                """,
                (
                    child_id,
                    PATTERN_ROW_REGISTRY_ID,
                    PATTERN_SOURCE_REGISTRY_ID,
                    father_id,
                    child_repo_id,
                    pattern_key,
                    title,
                    idea_markdown,
                    commit,
                    license_spdx,
                    license_status,
                    Json(list(evidence)),
                    Json(list(task_mapping)),
                    status,
                    reviewed_by,
                    reviewed_at,
                    Json(pattern_metadata),
                    str(repo["privacy_level"]),
                    content_hash,
                ),
            )
            created = _row(cursor, cursor.fetchone())
        connection.commit()
        return created, True
    except (RepositoryValidationError, RepositoryConflictError):
        connection.rollback()
        raise
    except Exception as exc:
        connection.rollback()
        raise RepositoryDatabaseError(f"recording repository pattern failed: {exc}") from exc
