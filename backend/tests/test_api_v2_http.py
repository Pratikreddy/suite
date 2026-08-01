from __future__ import annotations

import http.client
import json
import os
import socket
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, Iterator

import pytest
import uvicorn

from backend.api_v2 import ApiConfig, create_app
from backend.api_v2.app import build_canonical_route_registry
from backend.api_v2.context import RequestContext
from backend.api_v2.manifest import RouteSpec
from backend.api_v2.security import ALLOWED_SCOPES, create_api_token
from backend.children.repos.repository import record_mention
from backend.db.connection import connect
from backend.db.migrate import apply_migrations, load_migrations
from backend.db.scratch import temporary_scratch_database


ADMIN_DSN = os.environ.get("SUITE_TEST_ADMIN_DSN", "")


class HttpServer:
    def __init__(self, dsn: str, **overrides: Any) -> None:
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        self.origin = f"http://127.0.0.1:{self.port}"
        config = ApiConfig(
            connection_factory=lambda: connect(dsn),
            allowed_origins=(self.origin,),
            **overrides,
        )

        async def redaction_probe(_context: RequestContext) -> dict[str, str]:
            return {
                "api_key": "test-secret-value-that-must-never-leak",
                "local_path": "/Users/example/private.txt",
                "safe": "visible",
            }

        async def slow_probe(_context: RequestContext) -> dict[str, bool]:
            await __import__("asyncio").sleep(0.3)
            return {"finished": True}

        extra = (
            RouteSpec(
                route_id="test.redaction",
                method="GET",
                path="/v2/test/redaction",
                module="test_security",
                handler=redaction_probe,
                mutation=False,
                scopes=("read",),
            ),
            RouteSpec(
                route_id="test.timeout",
                method="GET",
                path="/v2/test/timeout",
                module="test_security",
                handler=slow_probe,
                mutation=False,
                scopes=("read",),
            ),
        )
        app = create_app(config, extra_routes=extra)
        self.server = uvicorn.Server(
            uvicorn.Config(app, log_level="error", lifespan="off", access_log=False)
        )
        self.thread = threading.Thread(
            target=self.server.run,
            kwargs={"sockets": [self.socket]},
            daemon=True,
        )

    def __enter__(self) -> "HttpServer":
        self.thread.start()
        deadline = time.time() + 5
        while not self.server.started and time.time() < deadline:
            time.sleep(0.01)
        if not self.server.started:
            raise RuntimeError("Uvicorn did not bind the test socket")
        return self

    def __exit__(self, *_args: Any) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            raise RuntimeError("Uvicorn test server did not stop")

    def request(
        self,
        method: str,
        path: str,
        *,
        token: str = "",
        body: Any = None,
        headers: dict[str, str] | None = None,
        raw_body: bytes | None = None,
    ) -> tuple[int, dict[str, Any], list[tuple[str, str]]]:
        request_headers = dict(headers or {})
        if token:
            request_headers["Authorization"] = f"Bearer {token}"
        if raw_body is not None:
            encoded = raw_body
        elif body is not None:
            encoded = json.dumps(body, separators=(",", ":")).encode()
            request_headers.setdefault("Content-Type", "application/json")
        else:
            encoded = None
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request(method, path, body=encoded, headers=request_headers)
        response = connection.getresponse()
        raw = response.read()
        response_headers = response.getheaders()
        connection.close()
        return response.status, (json.loads(raw) if raw else {}), response_headers


def _counts(dsn: str) -> tuple[int, ...]:
    connection = connect(dsn)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT
                  (SELECT count(*) FROM api_principals),
                  (SELECT count(*) FROM api_credentials),
                  (SELECT count(*) FROM api_sessions),
                  (SELECT count(*) FROM api_session_revocations),
                  (SELECT count(*) FROM api_credential_revocations),
                  (SELECT count(*) FROM api_idempotency_records),
                  (SELECT count(*) FROM api_security_audit)
                """
            )
            return tuple(cursor.fetchone())
    finally:
        connection.close()


def _token(dsn: str, *, name: str, role: str, scopes: list[str]) -> str:
    connection = connect(dsn)
    try:
        return create_api_token(
            connection,
            principal_name=name,
            role=role,
            scopes=scopes,
            label=f"{name}-http-test",
            expires_at=datetime.now(UTC) + timedelta(minutes=30),
        )["token"]
    finally:
        connection.close()


@pytest.mark.skipif(not ADMIN_DSN, reason="SUITE_TEST_ADMIN_DSN is required for bound API v2 tests")
def test_bound_uvicorn_security_and_representative_routes() -> None:
    with temporary_scratch_database(ADMIN_DSN) as (_name, dsn):
        applied = apply_migrations(dsn)["applied_now"]
        assert applied == [migration.filename for migration in load_migrations()]
        reader = _token(dsn, name="http-reader", role="reader", scopes=["read"])
        owner = _token(dsn, name="http-owner", role="owner", scopes=sorted(ALLOWED_SCOPES))

        # Keep the timeout short enough to prove the 300 ms timeout probe, but
        # leave deterministic headroom for the first PostgreSQL write on a cold
        # scratch database.
        with HttpServer(dsn, request_timeout_seconds=0.2, request_body_limit=1024) as server:
            status, payload, _ = server.request("GET", "/v2/health/live")
            assert status == 200 and payload["ok"] is True

            status, payload, _ = server.request("GET", "/v2/manifest")
            assert status == 401 and payload["error"]["code"] == "authentication_required"
            assert payload["error"]["request_id"]

            status, payload, _ = server.request("GET", "/v2/manifest", token=reader)
            assert status == 200
            manifest_routes = payload["data"]["routes"]
            assert len(manifest_routes) == len(build_canonical_route_registry().routes) + 2
            required_fields = {
                "route_id", "method", "path", "module", "mutation", "auth_required",
                "scopes", "csrf_for_session", "idempotency_required",
                "confirmation_required", "request_schema", "response_schema",
            }
            assert required_fields <= set(manifest_routes[0])

            before = _counts(dsn)
            status, payload, _ = server.request("GET", "/v2/health/status", token=reader)
            assert status == 200 and payload["data"]["source"] == "postgresql.palimpsest"
            assert _counts(dsn) == before, "successful GET must perform zero SQL writes"

            status, payload, _ = server.request("GET", "/v2/agentops/entries", token=reader)
            assert status == 403 and payload["error"]["code"] == "insufficient_scope"

            status, payload, headers = server.request(
                "GET", "/v2/health/live", headers={"Origin": "https://evil.invalid"}
            )
            assert status == 403 and payload["error"]["code"] == "origin_denied"
            assert not any(key.lower() == "access-control-allow-origin" for key, _ in headers)
            status, _payload, headers = server.request(
                "OPTIONS",
                "/v2/auth/session",
                headers={
                    "Origin": server.origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "authorization, content-type",
                },
            )
            assert status == 204
            assert dict((key.lower(), value) for key, value in headers)[
                "access-control-allow-origin"
            ] == server.origin
            status, payload, _ = server.request(
                "OPTIONS",
                "/v2/auth/session",
                headers={
                    "Origin": "https://evil.invalid",
                    "Access-Control-Request-Method": "POST",
                },
            )
            assert status == 403 and payload["error"]["code"] == "cors_preflight_denied"

            stale_cookie = "suite_session_v2=sas_" + ("x" * 48)
            status, payload, headers = server.request(
                "POST",
                "/v2/auth/session",
                token=owner,
                headers={"Origin": server.origin, "Cookie": stale_cookie},
            )
            assert status == 201
            csrf = payload["data"]["csrf_token"]
            set_cookies = [value for key, value in headers if key.lower() == "set-cookie"]
            assert len(set_cookies) == 2
            auth_cookie = next(value for value in set_cookies if value.startswith("suite_session_v2="))
            csrf_cookie = next(value for value in set_cookies if value.startswith("suite_csrf="))
            assert "Secure" in auth_cookie and "HttpOnly" in auth_cookie and "SameSite=Strict" in auth_cookie
            assert "Path=/v2" in auth_cookie
            assert "HttpOnly" not in csrf_cookie and "Path=/;" in csrf_cookie
            session_pair = auth_cookie.split(";", 1)[0]

            status, payload, _ = server.request(
                "POST",
                "/v2/auth/session",
                token="sat_" + ("invalid" * 8),
                headers={"Origin": server.origin, "Cookie": stale_cookie},
            )
            assert status == 401 and payload["error"]["code"] == "invalid_credentials"

            status, payload, _ = server.request(
                "POST",
                "/v2/auth/session",
                token=owner,
                headers={"Origin": server.origin, "Cookie": session_pair},
            )
            assert status == 400 and payload["error"]["code"] == "ambiguous_auth"

            status, payload, _ = server.request(
                "GET",
                "/v2/auth/session",
                token=owner,
                headers={"Cookie": session_pair},
            )
            assert status == 400 and payload["error"]["code"] == "ambiguous_auth"

            status, payload, _ = server.request(
                "GET", "/v2/auth/session", headers={"Cookie": session_pair}
            )
            assert status == 200 and payload["data"]["auth_kind"] == "session"

            status, payload, _ = server.request(
                "POST",
                "/v2/auth/logout",
                body={"reason": "security test"},
                headers={"Cookie": session_pair, "Origin": server.origin},
            )
            assert status == 403 and payload["error"]["code"] == "csrf_failed"
            status, payload, headers = server.request(
                "POST",
                "/v2/auth/logout",
                body={"reason": "security test"},
                headers={
                    "Cookie": session_pair,
                    "Origin": server.origin,
                    "X-CSRF-Token": csrf,
                },
            )
            assert status == 200 and payload["data"]["status"] == "revoked"
            assert sum(1 for key, _ in headers if key.lower() == "set-cookie") == 2

            status, payload, _ = server.request(
                "POST",
                "/v2/rag/retrieve",
                token=reader,
                body={"query": "safe", "extra": True},
            )
            assert status == 422 and payload["error"]["code"] == "invalid_request"
            status, payload, _ = server.request(
                "POST", "/v2/rag/retrieve", token=reader, body={"query": "/Users/p/secret"}
            )
            assert status == 400 and payload["error"]["code"] == "unsafe_path"
            assert "/Users/p/secret" not in json.dumps(payload)
            status, payload, _ = server.request(
                "POST",
                "/v2/rag/retrieve",
                token=reader,
                raw_body=b'{"query":"x"}' + (b" " * 2000),
                headers={"Content-Type": "application/json"},
            )
            assert status == 413 and payload["error"]["code"] == "body_too_large"

            status, payload, _ = server.request("GET", "/v2/test/redaction", token=reader)
            assert status == 200
            assert payload["data"]["api_key"] == "[REDACTED]"
            assert payload["data"]["local_path"] == "[REDACTED_LOCAL_PATH]"
            status, payload, _ = server.request("GET", "/v2/test/timeout", token=reader)
            assert status == 504 and payload["error"]["code"] == "request_timeout"
            status, payload, _ = server.request("GET", "/v2/not-registered")
            assert status == 404 and payload["error"]["code"] == "route_not_found"

            # `x` is a canonical one-character collector lane. Its request must
            # reach provider availability instead of failing schema validation.
            status, payload, _ = server.request(
                "POST",
                "/v2/collectors/execute",
                token=owner,
                body={"source_lane_id": "x", "mode": "preflight", "limit": 1},
                headers={
                    "Idempotency-Key": "task11-collector-x-unconfigured-0001",
                    "X-Suite-Confirm": "collectors.execute",
                },
            )
            assert status == 503
            assert payload["error"]["code"] == "collector_provider_unavailable"

            idem = "task11-agentops-http-0001"
            agentops_body = {
                "logical_key": "task11/http-proof",
                "idempotency_key": idem,
                "entry_type": "task",
                "title": "Task 11 HTTP proof",
                "content_markdown": "Bound API Task 11 proof and searchable Father content.",
                "status": "active",
                "owner_id": "task11-test",
                "privacy_level": "internal",
                "effective_at": "2026-07-10T00:00:00Z",
                "proofs": [], "relationships": [], "tags": ["task11", "signals"], "metadata": {},
            }
            mutation_headers = {
                "Idempotency-Key": idem,
                "X-Suite-Confirm": "agentops.entries.create",
            }
            first_status, first, _ = server.request(
                "POST", "/v2/agentops/entries", token=owner,
                body=agentops_body, headers=mutation_headers,
            )
            second_status, second, _ = server.request(
                "POST", "/v2/agentops/entries", token=owner,
                body=agentops_body, headers=mutation_headers,
            )
            assert first_status == second_status == 201 and first["data"] == second["data"]
            father_id = first["data"]["entry"]["palimpsest_id"]

            status, payload, _ = server.request("GET", f"/v2/father/{father_id}", token=reader)
            assert status == 200 and payload["data"]["source_label"] == "source: palimpsest father"
            status, payload, _ = server.request(
                "GET", "/v2/father/calendar-day?date=2026-07-10&timezone=Asia%2FKolkata"
            )
            assert status == 200
            assert payload["data"]["source_label"] == "source: palimpsest father"
            assert payload["data"]["total"] == 2
            calendar_rows = payload["data"]["rows"]
            assert father_id in {row["palimpsest_id"] for row in calendar_rows}
            assert {row["stream"] for row in calendar_rows} == {"agentops", "switchboard"}
            assert all(row["time_label"] == "Time unknown" for row in calendar_rows)
            browse_purity_before = _counts(dsn)
            status, payload, _ = server.request(
                "GET", "/v2/father/browse?limit=10&source=agentops&tag=signals", token=reader
            )
            assert status == 200 and payload["data"]["total"] == 1
            assert payload["data"]["rows"][0]["palimpsest_id"] == father_id
            assert payload["data"]["facets"]["sources"] == [{"value": "agentops", "count": 1}]
            status, payload, _ = server.request("GET", "/v2/signals?limit=10", token=reader)
            assert status == 200 and payload["data"]["signal_only"] is True
            assert payload["data"]["rows"][0]["palimpsest_id"] == father_id
            status, payload, _ = server.request("GET", "/v2/tools", token=reader)
            assert status == 200 and payload["data"]["generated_from"] == "suite-api-route-manifest-v1"
            tool_ids = {row["tool_id"] for row in payload["data"]["tools"]}
            assert tool_ids == {
                "agentops.entries.create", "collectors.execute", "repos.mentions.create",
                "jobs.submit", "jobs.cancel", "jobs.dead_letter.replay",
                "obsidian.export.create", "pratikr.bundle.create", "pratikr.events.pull",
            }
            assert _counts(dsn) == browse_purity_before, "new successful GETs must perform zero SQL writes"
            status, payload, _ = server.request("GET", "/v2/search?q=Task%2011", token=reader)
            assert status == 200 and payload["data"]["results"]
            status, payload, _ = server.request(
                "POST", "/v2/rag/retrieve", token=reader,
                body={"query": "Task 11 proof", "limit": 5},
            )
            assert status == 200 and payload["data"]["results"]

            repo_idem = "task11-repo-http-0001"
            status, payload, _ = server.request(
                "POST", "/v2/repos/mentions", token=owner,
                body={
                    "raw_url": "https://github.com/encode/starlette",
                    "source_kind": "manual",
                    "source_record_id": "task11/http-proof:v1",
                    "source_palimpsest_id": father_id,
                    "candidate_text": "Starlette ASGI pattern",
                    "privacy_level": "internal",
                },
                headers={
                    "Idempotency-Key": repo_idem,
                    "X-Suite-Confirm": "repos.mentions.create",
                },
            )
            assert status == 201 and payload["data"]["created"] is True

            connection = connect(dsn)
            try:
                for index in range(104):
                    _mention, created = record_mention(
                        connection,
                        raw_url=f"https://github.com/task11-owner/repository-{index:03d}",
                        source_kind="manual",
                        source_record_id="task11/http-proof:v1",
                        source_palimpsest_id=father_id,
                        candidate_text=f"Pagination proof repository {index:03d}",
                        privacy_level="internal",
                    )
                    assert created is True
            finally:
                connection.close()

            repository_purity_before = _counts(dsn)
            status, first_repositories, _ = server.request(
                "GET", "/v2/repos?limit=100", token=reader
            )
            assert status == 200
            repository_data = first_repositories["data"]
            assert repository_data["source_label"] == "source: palimpsest father"
            assert repository_data["summary_source_label"] == "source: child table/internal evidence counts"
            assert repository_data["total"] == 105
            assert repository_data["summary"] == {
                "repositories": 105,
                "mentions": 105,
                "verified_checkouts": 0,
                "review_unresolved": 0,
            }
            assert repository_data["page"]["returned"] == 100
            assert repository_data["has_more"] is True
            assert repository_data["next_cursor"]
            first_repository_ids = {
                row["palimpsest_id"] for row in repository_data["rows"]
            }
            status, second_repositories, _ = server.request(
                "GET",
                f"/v2/repos?limit=100&cursor={repository_data['next_cursor']}",
                token=reader,
            )
            assert status == 200
            second_data = second_repositories["data"]
            assert second_data["summary"] == repository_data["summary"]
            assert second_data["page"]["returned"] == 5
            assert second_data["has_more"] is False
            second_repository_ids = {
                row["palimpsest_id"] for row in second_data["rows"]
            }
            assert first_repository_ids.isdisjoint(second_repository_ids)
            assert len(first_repository_ids | second_repository_ids) == 105
            assert _counts(dsn) == repository_purity_before, (
                "repository list pagination must perform zero SQL writes"
            )
            status, first_browse, _ = server.request(
                "GET", "/v2/father/browse?limit=1", token=reader
            )
            assert status == 200 and first_browse["data"]["has_more"] is True
            father_cursor = first_browse["data"]["next_cursor"]
            status, second_browse, _ = server.request(
                "GET", f"/v2/father/browse?limit=1&cursor={father_cursor}", token=reader
            )
            assert status == 200
            assert (
                second_browse["data"]["rows"][0]["palimpsest_id"]
                != first_browse["data"]["rows"][0]["palimpsest_id"]
            )

            job_idem = "task11-job-http-0001"
            status, payload, _ = server.request(
                "POST", "/v2/jobs", token=owner,
                body={"payload": {
                    "idempotency_key": job_idem,
                    "job_type": "collector.run",
                    "lane": "x_ingest",
                    "payload": {"limit": 1},
                }},
                headers={
                    "Idempotency-Key": job_idem,
                    "X-Suite-Confirm": "jobs.submit",
                },
            )
            assert status == 201
            job_id = payload["data"]["job"]["job_id"]
            second_job_idem = "task11-job-http-0002"
            status, second_job, _ = server.request(
                "POST", "/v2/jobs", token=owner,
                body={"payload": {
                    "idempotency_key": second_job_idem,
                    "job_type": "collector.preflight",
                    "lane": "gmail_ingest",
                    "payload": {"limit": 1},
                }},
                headers={
                    "Idempotency-Key": second_job_idem,
                    "X-Suite-Confirm": "jobs.submit",
                },
            )
            assert status == 201 and second_job["data"]["job"]["job_id"] != job_id
            status, payload, _ = server.request("GET", f"/v2/jobs/{job_id}", token=reader)
            assert status == 200 and payload["data"]["job"]["status"] == "queued"
            jobs_purity_before = _counts(dsn)
            status, first_jobs, _ = server.request("GET", "/v2/jobs?limit=1", token=reader)
            assert status == 200 and first_jobs["data"]["total"] == 2
            assert first_jobs["data"]["has_more"] is True
            assert first_jobs["data"]["facets"]["statuses"] == [{"value": "queued", "count": 2}]
            jobs_cursor = first_jobs["data"]["next_cursor"]
            status, second_jobs, _ = server.request(
                "GET", f"/v2/jobs?limit=1&cursor={jobs_cursor}", token=reader
            )
            assert status == 200 and len(second_jobs["data"]["rows"]) == 1
            assert second_jobs["data"]["rows"][0]["job_id"] != first_jobs["data"]["rows"][0]["job_id"]
            assert "payload" not in first_jobs["data"]["rows"][0]
            assert _counts(dsn) == jobs_purity_before, "jobs list GET must perform zero SQL writes"

            for path in (
                "/v2/collectors/status",
                "/v2/models",
                "/v2/models/assignments",
                "/v2/models/receipts",
                "/v2/integrations/obsidian/status",
                "/v2/integrations/pratikr/status",
                "/v2/integrations/pratikr/events/status",
                "/v2/agentops/entries",
            ):
                status, payload, _ = server.request("GET", path, token=owner)
                assert status == 200, (path, payload)

            connection = connect(dsn)
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT count(*) FROM agentops")
                    assert cursor.fetchone()[0] == 1
                    cursor.execute("SELECT count(*) FROM api_idempotency_records")
                    assert cursor.fetchone()[0] >= 3
                    cursor.execute("SELECT count(*) FROM api_security_audit")
                    assert cursor.fetchone()[0] >= 12
            finally:
                connection.close()

        with HttpServer(dsn, read_rate_limit=2, rate_window_seconds=60) as limited:
            assert limited.request("GET", "/v2/health/live")[0] == 200
            assert limited.request("GET", "/v2/health/live")[0] == 200
            status, payload, _ = limited.request("GET", "/v2/health/live")
            assert status == 429 and payload["error"]["code"] == "rate_limited"
