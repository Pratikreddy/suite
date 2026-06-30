"""Unit tests for the Palimpsest compressed projection contract.

Run:  python3 backend/tests/test_palimpsest_projection.py
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.sync.palimpsest_projection import (  # noqa: E402
    PROJECTION_SCHEMA,
    build_aichat_compressed_projection,
    build_x_compressed_projection,
    json_text,
    verify_connection,
)

PASS, FAIL = 0, 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {label}")
    else:
        FAIL += 1
        print(f"FAIL  {label}  {detail}")


def mother_metadata(table: str, row_type: str, parent_id: str, source_fact_id: str) -> str:
    return json_text(
        {
            "row_type_registry_id": f"registry:{table}:{row_type}",
            "mother_row_type_registry_id": f"registry:{table}:{row_type}",
            "parent_palimpsest_id": parent_id,
            "source_fact_id": source_fact_id,
            "mother_registry": {
                "registry_id": f"registry:{table}:{row_type}",
                "registry_level": "row_type",
                "child_table": table,
                "row_type": row_type,
            },
        }
    )


def memory_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE palimpsest(
            palimpsest_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            summary TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}'
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE x(
            x_id TEXT PRIMARY KEY,
            palimpsest_id TEXT NOT NULL,
            row_type TEXT NOT NULL DEFAULT '',
            source_lane_id TEXT NOT NULL DEFAULT '',
            source_record_id TEXT NOT NULL DEFAULT '',
            metadata_json TEXT NOT NULL DEFAULT '{}'
        )
        """
    )
    return conn


def test_x_projection_shape() -> None:
    projection = build_x_compressed_projection(
        status_id="tweet-1",
        post_text="launch notes with a link",
        author_handle="@pratik",
        posted_at="2026-06-30T01:00:00Z",
        comments=[{"author_handle": "@a", "text": "first reply"}],
        media_refs=[{"kind": "image", "path": "x.png", "exists": True}],
        urls=["https://github.com/example/repo"],
        github_repos=[{"owner": "example", "repo": "repo"}],
        metrics={"comment_count": 1, "link_count": 1},
        content_types=["github_repo", "image"],
    )
    metadata = projection["metadata"]
    check("x projection marks compressed contract", metadata["projection_contract"] == "compressed_many_child_to_one_father")
    check("x projection keeps readable post text", metadata["human_readable_fields"]["Post text"] == "launch notes with a link")
    check("x projection includes media refs", metadata["x"]["media_refs"][0]["path"] == "x.png")
    check("x projection includes external refs", metadata["x"]["external_refs"][0]["content_type"] == "github_repo")


def test_aichat_projection_redacts_raw_text() -> None:
    projection = build_aichat_compressed_projection(
        "thread-abc",
        [
            {
                "record_kind": "message",
                "role": "user",
                "model": "gpt-test",
                "event_at_utc": "2026-06-30T01:00:00Z",
                "source": "Codex local",
                "content_text": "private raw message must not leak",
                "provider_total_tokens": 10,
                "estimated_cost_usd": "0.001",
            },
            {
                "record_kind": "token_receipt",
                "model": "gpt-test",
                "event_at_utc": "2026-06-30T01:01:00Z",
                "provider_total_tokens": 10,
            },
        ],
    )
    payload = json.dumps(projection, sort_keys=True)
    check("aichat projection is metadata-only", "private raw message must not leak" not in payload)
    check("aichat projection records no raw text policy", projection["metadata"]["raw_private_text_in_projection"] is False)
    check("aichat projection totals provider tokens", projection["metadata"]["ai_chat"]["token_totals"]["provider_total_tokens"] == 20)


def test_verifier_allows_compressed_many_to_one() -> None:
    conn = memory_conn()
    projection = {"schema": PROJECTION_SCHEMA, "product_projection_exists": True}
    conn.execute(
        "INSERT INTO palimpsest(palimpsest_id,title,summary,metadata_json) VALUES(?,?,?,?)",
        ("p1", "Readable X post", "post summary", json_text(projection)),
    )
    conn.execute(
        "INSERT INTO x(x_id,palimpsest_id,row_type,source_lane_id,source_record_id,metadata_json) VALUES(?,?,?,?,?,?)",
        ("x1", "p1", "post", "x_scraper", "tweet-1", mother_metadata("x", "post", "p1", "tweet-1")),
    )
    conn.execute(
        "INSERT INTO x(x_id,palimpsest_id,row_type,source_lane_id,source_record_id,metadata_json) VALUES(?,?,?,?,?,?)",
        ("x2", "p1", "comment", "x_scraper", "tweet-1:comment:1", mother_metadata("x", "comment", "p1", "tweet-1:comment:1")),
    )
    result = verify_connection(conn, table="x")
    item = result["tables"]["x"]
    check("verifier status ok for compressed lane", result["status"] == "ok", json.dumps(result, sort_keys=True))
    check("verifier reports child rows", item["child_rows"] == 2)
    check("verifier reports one father", item["distinct_palimpsest_fathers"] == 1)
    check("verifier labels compressed many-to-one", item["lane_shape"] == "compressed_many_to_one")
    check("verifier does not treat compression as orphan", item["orphan_rows"] == 0)


if __name__ == "__main__":
    test_x_projection_shape()
    test_aichat_projection_redacts_raw_text()
    test_verifier_allows_compressed_many_to_one()
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
