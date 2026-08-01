"""Canonical command line for the PostgreSQL repository pipeline."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from backend.db.connection import connect

from .git_safe import GitSafetyError, inventory_repository_root, run_checkout_worker
from .models import RepositoryValidationError
from .repository import (
    RepositoryDatabaseError,
    correct_mention,
    queue_checkout,
    record_mention,
    record_pattern,
)


def _dsn(explicit: str | None) -> str:
    value = explicit or os.environ.get("SUITE_DATABASE_URL")
    if not value:
        raise RepositoryValidationError("database DSN is required via --dsn or SUITE_DATABASE_URL")
    return value


def _json_object(value: str, field_name: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise RepositoryValidationError(f"{field_name} must be valid JSON") from exc
    if not isinstance(parsed, dict):
        raise RepositoryValidationError(f"{field_name} must be a JSON object")
    return parsed


def _json_array(value: str, field_name: str) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError as exc:
        raise RepositoryValidationError(f"{field_name} must be valid JSON") from exc
    if not isinstance(parsed, list) or not all(isinstance(item, dict) for item in parsed):
        raise RepositoryValidationError(f"{field_name} must be an array of objects")
    return parsed


def _render(value: Any) -> None:
    print(json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, default=str))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", help="PostgreSQL DSN; never printed")
    subparsers = parser.add_subparsers(dest="command", required=True)

    inventory = subparsers.add_parser("inventory", help="read-only reconcile an owner/repo tree")
    inventory.add_argument("--root", type=Path, required=True)
    inventory.add_argument("--limit", type=int, default=0)
    inventory.add_argument("--timeout-seconds", type=int, default=30)

    mention = subparsers.add_parser("mention", help="record one source occurrence")
    mention.add_argument(
        "--source-kind",
        required=True,
        choices=("tweet", "comment", "manual", "github_star", "github_follow"),
    )
    mention.add_argument("--source-record-id", required=True)
    mention.add_argument("--source-palimpsest-id", required=True)
    mention.add_argument("--url", required=True)
    mention.add_argument("--source-parent-type", default="")
    mention.add_argument("--source-parent-id", default="")
    mention.add_argument("--source-author", default="")
    mention.add_argument("--candidate-text", default="")
    mention.add_argument("--mentioned-at")
    mention.add_argument("--captured-at")
    mention.add_argument("--privacy-level", default="internal")
    mention.add_argument("--metadata-json", default="{}")

    correction = subparsers.add_parser("correct", help="resolve a review mention explicitly")
    correction.add_argument("--mention-id", required=True)
    correction.add_argument("--corrected-url", required=True)
    correction.add_argument("--corrected-by", required=True)
    correction.add_argument("--reason", required=True)
    correction.add_argument("--metadata-json", default="{}")

    queue = subparsers.add_parser("queue-checkout", help="queue derived checkout state only")
    queue.add_argument("--repo-id", required=True)
    queue.add_argument("--mention-id")
    queue.add_argument("--requested-ref", default="HEAD")
    queue.add_argument("--expected-commit-sha")
    queue.add_argument("--max-attempts", type=int, default=3)

    checkout = subparsers.add_parser("checkout", help="run one explicitly enabled safe checkout")
    checkout.add_argument("--checkout-id", required=True)
    checkout.add_argument("--cache-root", type=Path, required=True)
    checkout.add_argument("--enable-checkout", action="store_true")
    checkout.add_argument("--timeout-seconds", type=int, default=120)
    checkout.add_argument("--source-url-override")
    checkout.add_argument("--allowed-local-source-root", type=Path)

    pattern = subparsers.add_parser("pattern", help="record one reviewed reusable idea")
    pattern.add_argument("--repo-id", required=True)
    pattern.add_argument("--pattern-key", required=True)
    pattern.add_argument("--title", required=True)
    pattern.add_argument("--idea-markdown", required=True)
    pattern.add_argument("--source-commit-sha", required=True)
    pattern.add_argument("--license-spdx", default="NOASSERTION")
    pattern.add_argument(
        "--license-status",
        choices=("unknown", "review", "compatible", "incompatible"),
        default="review",
    )
    pattern.add_argument(
        "--status", choices=("draft", "reviewed", "adopted", "rejected"), default="reviewed"
    )
    pattern.add_argument("--reviewed-by", default="")
    pattern.add_argument("--evidence-json", default="[]")
    pattern.add_argument("--task-mapping-json", default="[]")
    pattern.add_argument("--metadata-json", default="{}")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    connection = None
    try:
        connection = connect(_dsn(args.dsn))
        if args.command == "inventory":
            result = inventory_repository_root(
                connection,
                args.root,
                limit=args.limit,
                timeout_seconds=args.timeout_seconds,
            )
        elif args.command == "mention":
            row, created = record_mention(
                connection,
                source_kind=args.source_kind,
                source_record_id=args.source_record_id,
                source_palimpsest_id=args.source_palimpsest_id,
                raw_url=args.url,
                source_parent_type=args.source_parent_type,
                source_parent_id=args.source_parent_id,
                source_author=args.source_author,
                candidate_text=args.candidate_text,
                mentioned_at=args.mentioned_at,
                captured_at=args.captured_at,
                privacy_level=args.privacy_level,
                metadata=_json_object(args.metadata_json, "metadata-json"),
            )
            result = {"status": "ok", "created": created, "mention": row}
        elif args.command == "correct":
            mention, repo = correct_mention(
                connection,
                mention_id_value=args.mention_id,
                corrected_url=args.corrected_url,
                corrected_by=args.corrected_by,
                reason=args.reason,
                metadata=_json_object(args.metadata_json, "metadata-json"),
            )
            result = {"status": "ok", "mention": mention, "repo": repo}
        elif args.command == "queue-checkout":
            checkout, created = queue_checkout(
                connection,
                repo_id_value=args.repo_id,
                requested_by_mention_id=args.mention_id,
                requested_ref=args.requested_ref,
                expected_commit_sha=args.expected_commit_sha,
                max_attempts=args.max_attempts,
            )
            result = {"status": "ok", "created": created, "checkout": checkout}
        elif args.command == "checkout":
            result = run_checkout_worker(
                connection,
                checkout_id_value=args.checkout_id,
                cache_root=args.cache_root,
                enable_checkout=args.enable_checkout,
                timeout_seconds=args.timeout_seconds,
                source_url_override=args.source_url_override,
                allowed_local_source_root=args.allowed_local_source_root,
            )
        else:
            pattern, created = record_pattern(
                connection,
                repo_id_value=args.repo_id,
                pattern_key=args.pattern_key,
                title=args.title,
                idea_markdown=args.idea_markdown,
                source_commit_sha=args.source_commit_sha,
                license_spdx=args.license_spdx,
                license_status=args.license_status,
                evidence=_json_array(args.evidence_json, "evidence-json"),
                task_mapping=_json_array(args.task_mapping_json, "task-mapping-json"),
                status=args.status,
                reviewed_by=args.reviewed_by,
                metadata=_json_object(args.metadata_json, "metadata-json"),
            )
            result = {"status": "ok", "created": created, "pattern": pattern}
        _render(result)
        return 0
    except (RepositoryValidationError, RepositoryDatabaseError, GitSafetyError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}), file=sys.stderr)
        return 2
    finally:
        if connection is not None:
            try:
                connection.rollback()
            except Exception:
                pass
            connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
