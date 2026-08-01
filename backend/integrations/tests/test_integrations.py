from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import uvicorn

from backend.api_v2 import ApiConfig, create_app
from backend.api_v2.security import ALLOWED_SCOPES, create_api_token
from backend.collectors.providers import FixtureProvider
from backend.collectors.service import run_collector
from backend.db.connection import connect
from backend.db.migrate import apply_migrations
from backend.db.scratch import temporary_scratch_database
from backend.integrations import IntegrationConflict, ObsidianVaultConfig, PratikrBundleConfig
from backend.integrations.obsidian import _render, create_export
from backend.integrations.pratikr import create_bundle
from backend.integrations.repository import get_receipt_by_idempotency


ADMIN_DSN = os.environ.get("SUITE_TEST_ADMIN_DSN", "")


def test_obsidian_render_has_native_base_and_bidirectional_note_links(tmp_path: Path) -> None:
    first_id = "11111111-1111-5111-8111-111111111111"
    second_id = "22222222-2222-5222-8222-222222222222"
    fathers = (
        {
            "palimpsest_id": first_id, "kind": "collector.articles",
            "source_system": "article_intake", "privacy_level": "internal",
            "event_at": datetime(2026, 7, 10, tzinfo=UTC), "tags": ["proof"],
            "content_hash": "1" * 64, "title": "First note", "body_text": "First body",
        },
        {
            "palimpsest_id": second_id, "kind": "collector.articles",
            "source_system": "article_intake", "privacy_level": "internal",
            "event_at": datetime(2026, 7, 10, 1, tzinfo=UTC), "tags": ["proof"],
            "content_hash": "2" * 64, "title": "Second note", "body_text": "Second body",
        },
    )
    relationships = ({
        "from_palimpsest_id": first_id,
        "to_palimpsest_id": second_id,
        "relationship_type": "supports",
    },)
    files, manifest, _ = _render(
        fathers,
        relationships,
        ObsidianVaultConfig(tmp_path / "generated" / "obsidian"),
        include_media=False,
        source_state={"source_father_generation": 2},
    )
    rendered = {item.relative_path: item.content.decode() for item in files}

    assert manifest["record_count"] == 2 and manifest["relationship_count"] == 1
    assert "![[Suite Records.base]]" in rendered["index.md"]
    assert "file.inFolder(\"notes\")" in rendered["Suite Records.base"]
    assert "- suite_kind" in rendered["Suite Records.base"]
    assert 'suite_kind: "collector.articles"' in rendered[f"notes/{first_id}.md"]
    assert f"[[notes/{second_id}|Second note]]" in rendered[f"notes/{first_id}.md"]
    assert f"[[notes/{first_id}|First note]]" in rendered[f"notes/{second_id}.md"]


@contextmanager
def _server(dsn: str, extensions: dict[str, object]):
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    app = create_app(ApiConfig(
        connection_factory=lambda: connect(dsn),
        allowed_origins=(f"http://127.0.0.1:{port}",),
        extensions=extensions,
    ))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    deadline = time.time() + 5
    while not server.started and time.time() < deadline:
        time.sleep(0.01)
    if not server.started:
        raise RuntimeError("integration test API did not start")
    try:
        yield port
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        if thread.is_alive():
            raise RuntimeError("integration test API did not stop")


def _request(port: int, token: str, method: str, path: str, *, body=None, headers=None):
    encoded = json.dumps(body, separators=(",", ":")).encode() if body is not None else None
    values = {"Accept": "application/json", "Authorization": f"Bearer {token}", **(headers or {})}
    if body is not None:
        values["Content-Type"] = "application/json"
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.request(method, path, body=encoded, headers=values)
    response = connection.getresponse()
    payload = json.loads(response.read())
    connection.close()
    return response.status, payload


def _owner_token(dsn: str) -> str:
    conn = connect(dsn)
    try:
        return create_api_token(
            conn, principal_name="integration-owner", role="owner", scopes=sorted(ALLOWED_SCOPES),
            label="integration-test", expires_at=datetime.now(UTC) + timedelta(hours=1),
        )["token"]
    finally:
        conn.close()


def _seed(conn, media_path: Path) -> str:
    records = [
        {
            "source_record_id": "public-approved", "canonical_url": "https://example.test/approved",
            "author": "Pratik", "article_text": "Public body", "published_at": "2026-07-10T00:00:00Z",
            "event_at": "2026-07-10T00:00:00Z", "privacy_level": "public_safe",
            "title": "Approved", "summary": "Safe before public review",
            "private_source_detail": "never-export-this-child-field",
        },
        {
            "source_record_id": "public-unapproved", "canonical_url": "https://example.test/waiting",
            "author": "Pratik", "article_text": "Waiting", "published_at": "2026-07-10T00:00:00Z",
            "event_at": "2026-07-10T00:00:00Z", "privacy_level": "public_safe",
            "title": "Not approved", "summary": "Must stay private",
        },
        {
            "source_record_id": "internal-approved", "canonical_url": "https://example.test/internal",
            "author": "Pratik", "article_text": "Internal", "published_at": "2026-07-10T00:00:00Z",
            "event_at": "2026-07-10T00:00:00Z", "privacy_level": "internal",
            "title": "Internal", "summary": "Never public",
        },
    ]
    result = run_collector(
        conn, "articles",
        FixtureProvider(records, provider_name="article_intake", configuration_key="article:integration"),
        idempotency_key="article-integration-0001", limit=10,
    )
    approved_id = result.father_ids[0]
    with conn.cursor() as cursor:
        cursor.execute(
            """
            UPDATE palimpsest
            SET annotation = '{"public_approved":true,"trust_state":"accepted"}'::jsonb,
                summary = '/Users/example/private-proof.txt',
                links = %s
            WHERE palimpsest_id = %s
            """,
            (json.dumps([{"kind": "media", "path": str(media_path), "public_approved": True}]), approved_id),
        )
        cursor.execute(
            """
            UPDATE palimpsest
            SET annotation = '{"public_approved":true,"trust_state":"accepted"}'::jsonb
            WHERE source_record_id = 'internal-approved'
            """
        )
    conn.commit()
    return approved_id


@pytest.mark.skipif(not ADMIN_DSN, reason="SUITE_TEST_ADMIN_DSN is required")
def test_integrations_http_and_scratch_contract(tmp_path: Path) -> None:
    with temporary_scratch_database(ADMIN_DSN) as (_, dsn):
        apply_migrations(dsn)
        media_root = tmp_path / "approved" / "media"
        media_root.mkdir(parents=True)
        media = media_root / "proof.png"
        media.write_bytes(b"safe-public-proof")
        conn = connect(dsn)
        approved_id = _seed(conn, media)
        obsidian_root = tmp_path / "generated" / "obsidian"
        pratikr_root = tmp_path / "generated" / "pratikr"
        obsidian = ObsidianVaultConfig(obsidian_root, (media_root,))
        pratikr = PratikrBundleConfig(pratikr_root, (media_root,))
        events = FixtureProvider(
            [{
                "source_record_id": "event-1", "event_at": "2026-07-10T00:00:00Z",
                "event_name": "pratikr.page_viewed", "page_url": "https://www.pratikr.com/data?private=no",
                "referrer": "https://example.test/start", "visitor_id": "private-visitor",
                "properties": {"path": "/data", "query": "must redact"},
            }],
            provider_name="pratikr_events_api", configuration_key="pratikr:monitoring_export",
        )
        token = _owner_token(dsn)
        with _server(dsn, {
            "obsidian_config": obsidian,
            "pratikr_bundle_config": pratikr,
            "collector_providers": {"website_events": events},
        }) as port:
            assert _request(port, token, "GET", "/v2/integrations/obsidian/status")[0] == 200
            status, denied = _request(
                port, token, "POST", "/v2/integrations/obsidian/exports",
                body={"include_media": True}, headers={"Idempotency-Key": "obsidian-http-0001"},
            )
            assert status == 409 and denied["error"]["code"] == "confirmation_required"
            status, created = _request(
                port, token, "POST", "/v2/integrations/obsidian/exports",
                body={"include_media": True},
                headers={"Idempotency-Key": "obsidian-http-0001", "X-Suite-Confirm": "obsidian.export.create"},
            )
            assert status == 201 and created["data"]["record_count"] == 3
            assert created["data"]["attachment_count"] == 1
            export_id = created["data"]["export_id"]
            assert _request(port, token, "GET", f"/v2/integrations/obsidian/exports/{export_id}")[0] == 200

            status, public_status = _request(port, token, "GET", "/v2/integrations/pratikr/status")
            assert status == 200 and public_status["data"]["approved_father_rows"] == 1
            status, bundle = _request(
                port, token, "POST", "/v2/integrations/pratikr/bundles",
                body={"kinds": ["articles"], "include_media": True},
                headers={"Idempotency-Key": "pratikr-http-0001", "X-Suite-Confirm": "pratikr.bundle.create"},
            )
            assert status == 201 and bundle["data"]["record_count"] == 1
            public = json.loads((pratikr_root / "bundle.json").read_text())
            encoded = json.dumps(public)
            assert [row["palimpsest_id"] for row in public["records"]] == [approved_id]
            assert "Not approved" not in encoded and "Internal" not in encoded
            assert "never-export-this-child-field" not in encoded and "/Users/" not in encoded
            assert public["records"][0]["summary"] == "[REDACTED_LOCAL_PATH]"
            assert public["records"][0]["attachments"][0].startswith("media/")

            assert _request(port, token, "GET", "/v2/integrations/pratikr/events/status")[1]["data"]["configured"] is True
            status, pulled = _request(
                port, token, "POST", "/v2/integrations/pratikr/events/pull", body={"limit": 100},
                headers={"Idempotency-Key": "pratikr-events-0001", "X-Suite-Confirm": "pratikr.events.pull"},
            )
            assert status == 201 and pulled["data"]["records_inserted"] == 1
            status, event_state = _request(port, token, "GET", "/v2/integrations/pratikr/events/status")
            assert status == 200 and event_state["data"]["checkpoint_generation"] == 1

        replay = create_export(
            conn, obsidian, include_media=True, idempotency_key="obsidian-http-0001"
        )
        assert replay["replayed"] is True
        old_generation = replay["source_father_generation"]
        with conn.cursor() as cursor:
            cursor.execute("UPDATE palimpsest SET title = title || ' refreshed' WHERE palimpsest_id = %s", (approved_id,))
        conn.commit()
        refreshed = create_export(
            conn, obsidian, include_media=True, idempotency_key="obsidian-http-0002"
        )
        assert refreshed["source_father_generation"] > old_generation

        unmanaged = tmp_path / "unmanaged" / "pratikr"
        unmanaged.mkdir(parents=True)
        (unmanaged / "user-file.txt").write_text("preserve me")
        with pytest.raises(IntegrationConflict, match="refusing to overwrite"):
            create_bundle(
                conn, PratikrBundleConfig(unmanaged, (media_root,)), kinds=["articles"],
                include_media=False, idempotency_key="pratikr-unmanaged-0001",
            )
        failed = get_receipt_by_idempotency(conn, "pratikr_public_export", "pratikr-unmanaged-0001")
        conn.rollback()
        assert failed and str(failed["status"]) == "failed"
        assert (unmanaged / "user-file.txt").read_text() == "preserve me"

        with conn.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM website_events")
            assert cursor.fetchone()[0] == 1
            cursor.execute("SELECT count(*) FROM palimpsest WHERE source_system = 'pratikr_web'")
            assert cursor.fetchone()[0] == 1
        conn.rollback()
        conn.close()
