from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.children.repos import git_safe
from backend.children.repos.git_safe import (
    GIT_COMMAND_ALLOWLIST,
    GitSafetyError,
    inventory_repository_root,
    run_checkout_worker,
)
from backend.children.repos.models import (
    RepositoryReviewRequired,
    UnsafeCheckoutPath,
    confined_checkout_path,
    parse_repository_url,
)
from backend.children.repos.repository import (
    correct_mention,
    queue_checkout,
    record_mention,
    record_pattern,
)
from backend.db.connection import connect
from backend.db.ids import palimpsest_id, registry_id, stable_uuid
from backend.db.migrate import MIGRATIONS_DIR, apply_migrations, verify_database
from backend.db.scratch import temporary_scratch_database


ADMIN_DSN = os.environ.get("SUITE_TEST_ADMIN_DSN", "")


def _git(cwd: Path | None, *arguments: str) -> str:
    result = subprocess.run(
        ["git", *arguments],
        cwd=str(cwd) if cwd else None,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=False,
        env={
            **os.environ,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
        },
    )
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(arguments)} failed: {result.stderr}")
    return result.stdout.strip()


def _git_fixture(root: Path) -> dict[str, Path | str]:
    work = root / "work"
    work.mkdir(parents=True)
    _git(work, "init")
    _git(work, "config", "user.name", "Suite Test")
    _git(work, "config", "user.email", "suite-test@example.invalid")
    (work / "README.md").write_text("# Safe fixture\n", encoding="utf-8")
    (work / "package.json").write_text(
        '{"scripts":{"postinstall":"touch SHOULD_NOT_EXIST"}}\n', encoding="utf-8"
    )
    _git(work, "add", "README.md", "package.json")
    _git(work, "commit", "-m", "fixture")
    commit = _git(work, "rev-parse", "HEAD")
    tree = _git(work, "rev-parse", "HEAD^{tree}")
    origin = root / "origin.git"
    _git(None, "clone", "--bare", str(work), str(origin))

    inventory = root / "inventory"
    checkout = inventory / "example" / "repo"
    checkout.parent.mkdir(parents=True)
    _git(None, "clone", str(origin), str(checkout))
    _git(checkout, "remote", "set-url", "origin", "https://github.com/example/repo.git")
    return {
        "work": work,
        "origin": origin,
        "inventory": inventory,
        "inventory_checkout": checkout,
        "commit": commit,
        "tree": tree,
    }


def _source_father(connection, *, row_type: str, source_record_id: str):
    row_registry_id = registry_id("row_type", "source_fixture", row_type)
    source_registry_id = registry_id("source_lane", "source_fixture", "fixture")
    father_id = palimpsest_id(row_registry_id, source_registry_id, source_record_id)
    digest = hashlib.sha256(f"{row_type}:{source_record_id}".encode()).hexdigest()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO suite_data_registry(
                registry_id, registry_level, child_table, row_type, data_id_column,
                identity_namespace, privacy_default, description
            ) VALUES (%s, 'row_type', 'source_fixture', %s, 'source_id', %s, 'internal', 'test source')
            ON CONFLICT (registry_id) DO NOTHING
            """,
            (
                row_registry_id,
                row_type,
                stable_uuid("namespace", "source_fixture", "row_type", row_type),
            ),
        )
        cursor.execute(
            """
            INSERT INTO suite_data_registry(
                registry_id, registry_level, child_table, source_lane_id, data_id_column,
                identity_namespace, privacy_default, description
            ) VALUES (%s, 'source_lane', 'source_fixture', 'fixture', 'source_id', %s, 'internal', 'test lane')
            ON CONFLICT (registry_id) DO NOTHING
            """,
            (
                source_registry_id,
                stable_uuid("namespace", "source_fixture", "source_lane", "fixture"),
            ),
        )
        cursor.execute(
            """
            INSERT INTO palimpsest(
                palimpsest_id, row_type_registry_id, source_lane_registry_id,
                type_stable_id, kind, title, source_system, source_record_id,
                event_at, captured_at, privacy_level, content_hash
            ) VALUES (
                %s, %s, %s, %s, %s, %s, 'fixture', %s,
                '2026-07-10T00:00:00Z', '2026-07-10T00:00:01Z', 'internal', %s
            )
            """,
            (
                father_id,
                row_registry_id,
                source_registry_id,
                source_record_id,
                f"fixture.{row_type}",
                f"Fixture {row_type}",
                source_record_id,
                digest,
            ),
        )
    connection.commit()
    return father_id


def test_repository_url_review_and_path_confinement(tmp_path: Path) -> None:
    repository = parse_repository_url("git@github.com:Example/Useful-Repo.git")
    assert repository.canonical_url == "https://github.com/example/useful-repo"
    assert repository.relative_checkout_path == "github.com/example/useful-repo"
    root, target = confined_checkout_path(tmp_path / "cache", repository.relative_checkout_path)
    assert target == root / "github.com" / "example" / "useful-repo"

    reasons = {}
    for candidate in (
        "https://github.com/deusdata/codeb\nase-memory-mcp",
        "https://github.com/deusdata/codeb…",
        "https://github.com/deusdata/codebase-memory-mcp/tree/main",
    ):
        with pytest.raises(RepositoryReviewRequired) as raised:
            parse_repository_url(candidate)
        reasons[candidate] = raised.value.reason
    assert reasons[next(iter(reasons))] == "line_wrapped_or_spaced_url"
    with pytest.raises(UnsafeCheckoutPath):
        confined_checkout_path(tmp_path / "cache", "github.com/example/../escape")
    with pytest.raises(GitSafetyError, match="disabled"):
        run_checkout_worker(
            object(),
            checkout_id_value=stable_uuid("test.checkout", "disabled"),
            cache_root=tmp_path / "cache",
        )


@pytest.mark.skipif(not ADMIN_DSN, reason="SUITE_TEST_ADMIN_DSN is required")
def test_repository_pipeline_scratch_postgres_and_local_git_e2e(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _git_fixture(tmp_path / "git-fixture")
    task_migrations = tmp_path / "task-8-migrations"
    task_migrations.mkdir()
    for filename in (
        "0001_core.sql",
        "0002_agentops.sql",
        "0003_projection_relationships.sql",
        "0004_repositories.sql",
    ):
        shutil.copy2(MIGRATIONS_DIR / filename, task_migrations / filename)
    with temporary_scratch_database(ADMIN_DSN) as (_database_name, dsn):
        applied = apply_migrations(dsn, task_migrations)
        assert applied["applied_now"] == [
            "0001_core.sql",
            "0002_agentops.sql",
            "0003_projection_relationships.sql",
            "0004_repositories.sql",
        ]
        assert all(verify_database(dsn, task_migrations)["checks"].values())
        connection = connect(dsn)
        try:
            tweet_father = _source_father(
                connection, row_type="tweet", source_record_id="tweet-100"
            )
            comment_father = _source_father(
                connection, row_type="comment", source_record_id="comment-200"
            )
            malformed_father = _source_father(
                connection, row_type="tweet", source_record_id="tweet-malformed"
            )
            manual_father = _source_father(
                connection, row_type="manual", source_record_id="manual-worker"
            )
            star_father = _source_father(
                connection, row_type="github_star", source_record_id="star-300"
            )
            follow_father = _source_father(
                connection, row_type="github_follow", source_record_id="follow-400"
            )

            first, first_created = record_mention(
                connection,
                source_kind="tweet",
                source_record_id="tweet-100",
                source_palimpsest_id=tweet_father,
                raw_url="https://github.com/Example/Repo.git",
                source_author="operator",
                mentioned_at="2026-07-10T00:00:00Z",
                captured_at="2026-07-10T00:00:01Z",
            )
            duplicate, duplicate_created = record_mention(
                connection,
                source_kind="tweet",
                source_record_id="tweet-100",
                source_palimpsest_id=tweet_father,
                raw_url="https://github.com/Example/Repo.git",
                source_author="operator",
                mentioned_at="2026-07-10T00:00:00Z",
                captured_at="2026-07-10T00:00:01Z",
            )
            assert first_created is True
            assert duplicate_created is False
            assert duplicate["mention_id"] == first["mention_id"]

            comment, comment_created = record_mention(
                connection,
                source_kind="comment",
                source_record_id="comment-200",
                source_palimpsest_id=comment_father,
                raw_url="https://github.com/example/repo",
                source_parent_type="tweet",
                source_parent_id="tweet-100",
            )
            assert comment_created is True
            assert comment["repo_id"] == first["repo_id"]
            star, _ = record_mention(
                connection,
                source_kind="github_star",
                source_record_id="star-300",
                source_palimpsest_id=star_father,
                raw_url="https://github.com/example/repo",
            )
            follow, _ = record_mention(
                connection,
                source_kind="github_follow",
                source_record_id="follow-400",
                source_palimpsest_id=follow_father,
                raw_url="https://github.com/example/repo",
            )
            assert star["repo_id"] == first["repo_id"]
            assert follow["repo_id"] == first["repo_id"]
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM repos")
                assert cursor.fetchone()[0] == 1
                cursor.execute("SELECT count(*) FROM repo_mentions")
                assert cursor.fetchone()[0] == 4
                cursor.execute("SELECT count(*) FROM palimpsest WHERE kind = 'repos.repo'")
                repository_fathers_before_review = cursor.fetchone()[0]
            connection.rollback()

            raw_truncated = "https://github.com/deusdata/codeb\nase-memory-mcp"
            malformed, malformed_created = record_mention(
                connection,
                source_kind="tweet",
                source_record_id="tweet-malformed",
                source_palimpsest_id=malformed_father,
                raw_url=raw_truncated,
            )
            assert malformed_created is True
            assert malformed["resolution"] == "review"
            assert malformed["repo_id"] is None
            assert malformed["source_palimpsest_id"] == malformed_father
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM palimpsest WHERE kind = 'repos.repo'")
                assert cursor.fetchone()[0] == repository_fathers_before_review
            connection.rollback()

            corrected, corrected_repo = correct_mention(
                connection,
                mention_id_value=malformed["mention_id"],
                corrected_url="https://github.com/deusdata/codebase-memory-mcp",
                corrected_by="operator",
                reason="restored the line-wrapped repository name from its source tweet",
            )
            assert corrected["resolution"] == "linked"
            assert corrected["raw_url"] == raw_truncated
            assert corrected["source_palimpsest_id"] == malformed_father
            assert corrected["resolved_repo_palimpsest_id"] == corrected_repo["palimpsest_id"]
            assert corrected["resolved_repo_palimpsest_id"] != corrected["source_palimpsest_id"]

            inventory_first = inventory_repository_root(connection, fixture["inventory"])
            inventory_second = inventory_repository_root(connection, fixture["inventory"])
            assert inventory_first["verified"] == 1
            assert inventory_first["checkout_created"] == 1
            assert inventory_second["verified"] == 1
            assert inventory_second["checkout_reconciled"] == 1
            assert inventory_first["executed_repository_code"] is False
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    SELECT r.url_status::text, c.status::text, c.commit_sha, c.tree_hash,
                           c.relative_path, c.scan_json ->> 'executed_repository_code'
                    FROM repos r JOIN repo_checkouts c USING (repo_id)
                    WHERE r.full_name = 'example/repo'
                    """
                )
                assert cursor.fetchone() == (
                    "verified",
                    "verified",
                    fixture["commit"],
                    fixture["tree"],
                    "github.com/example/repo",
                    "false",
                )
            connection.rollback()

            pattern, pattern_created = record_pattern(
                connection,
                repo_id_value=first["repo_id"],
                pattern_key="safe-inventory-shape",
                title="Read Git metadata without executing the repository",
                idea_markdown="Reuse the metadata-only inventory shape, not third-party product code.",
                source_commit_sha=str(fixture["commit"]),
                license_spdx="MIT",
                license_status="compatible",
                evidence=[{"path": "README.md", "commit": fixture["commit"]}],
                task_mapping=[{"task_id": "task-8", "decision": "adapt"}],
                status="adopted",
                reviewed_by="suite-manager",
            )
            assert pattern_created is True
            assert pattern["status"] == "adopted"

            worker_mention, _ = record_mention(
                connection,
                source_kind="manual",
                source_record_id="manual-worker",
                source_palimpsest_id=manual_father,
                raw_url="https://github.com/example/worker",
            )
            queued, queued_created = queue_checkout(
                connection,
                repo_id_value=worker_mention["repo_id"],
                requested_by_mention_id=worker_mention["mention_id"],
                max_attempts=3,
            )
            assert queued_created is True
            assert queued["status"] == "queued"
            assert queued["relative_path"] == "github.com/example/worker"
            with pytest.raises(GitSafetyError, match="disabled"):
                run_checkout_worker(
                    connection,
                    checkout_id_value=queued["checkout_id"],
                    cache_root=tmp_path / "cache",
                )

            outside = tmp_path / "outside-origin.git"
            _git(None, "clone", "--bare", str(fixture["work"]), str(outside))
            failed = run_checkout_worker(
                connection,
                checkout_id_value=queued["checkout_id"],
                cache_root=tmp_path / "cache",
                enable_checkout=True,
                source_url_override=outside.as_uri(),
                allowed_local_source_root=Path(fixture["origin"]).parent,
            )
            assert failed["status"] == "failed"
            assert failed["checkout"]["attempt_count"] == 1

            wrong_father = _source_father(
                connection, row_type="manual", source_record_id="manual-wrong-commit"
            )
            wrong_mention, _ = record_mention(
                connection,
                source_kind="manual",
                source_record_id="manual-wrong-commit",
                source_palimpsest_id=wrong_father,
                raw_url="https://github.com/example/wrong-commit",
            )
            wrong_checkout, _ = queue_checkout(
                connection,
                repo_id_value=wrong_mention["repo_id"],
                requested_by_mention_id=wrong_mention["mention_id"],
                expected_commit_sha="0" * 40,
                max_attempts=1,
            )
            wrong_result = run_checkout_worker(
                connection,
                checkout_id_value=wrong_checkout["checkout_id"],
                cache_root=tmp_path / "cache",
                enable_checkout=True,
                source_url_override=Path(fixture["origin"]).as_uri(),
                allowed_local_source_root=Path(fixture["origin"]).parent,
            )
            assert wrong_result["status"] == "failed"
            assert "does not match expected" in wrong_result["error"]
            assert not (
                tmp_path / "cache" / "github.com" / "example" / "wrong-commit"
            ).exists()

            hook_marker = tmp_path / "HOOK_EXECUTED"
            template = tmp_path / "malicious-template" / "hooks"
            template.mkdir(parents=True)
            hook = template / "post-checkout"
            hook.write_text(f"#!/bin/sh\ntouch '{hook_marker}'\n", encoding="utf-8")
            hook.chmod(0o755)
            monkeypatch.setenv("GIT_TEMPLATE_DIR", str(template.parent))
            commands: list[str] = []
            original_run_git = git_safe._run_git

            def observed_run_git(command: str, arguments: list[str], **kwargs):
                commands.append(command)
                return original_run_git(command, arguments, **kwargs)

            monkeypatch.setattr(git_safe, "_run_git", observed_run_git)
            verified = run_checkout_worker(
                connection,
                checkout_id_value=queued["checkout_id"],
                cache_root=tmp_path / "cache",
                enable_checkout=True,
                source_url_override=Path(fixture["origin"]).as_uri(),
                allowed_local_source_root=Path(fixture["origin"]).parent,
            )
            assert verified["status"] == "verified"
            assert verified["checkout"]["attempt_count"] == 2
            assert verified["checkout"]["commit_sha"] == fixture["commit"]
            assert verified["checkout"]["tree_hash"] == fixture["tree"]
            assert set(commands) <= GIT_COMMAND_ALLOWLIST
            assert {"clone", "checkout", "config", "rev-parse"} <= set(commands)
            assert not hook_marker.exists()
            assert not (tmp_path / "cache" / "github.com" / "example" / "worker" / "SHOULD_NOT_EXIST").exists()

            idempotent = run_checkout_worker(
                connection,
                checkout_id_value=queued["checkout_id"],
                cache_root=tmp_path / "cache",
                enable_checkout=True,
                source_url_override=Path(fixture["origin"]).as_uri(),
                allowed_local_source_root=Path(fixture["origin"]).parent,
            )
            assert idempotent["idempotent"] is True
            assert idempotent["checkout"]["attempt_count"] == 2
        finally:
            connection.close()
