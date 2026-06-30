#!/usr/bin/env python3
"""Palimpsest compressed projection helpers and verifier.

Child tables may hold source/evidence rows. Palimpsest exposes one readable
product row per logical item, with the evidence compressed into metadata.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from statistics import mean
from typing import Any, Iterable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api import db as suite_db
from backend.mother.schema import CHILD_TABLE_ID_COLUMNS, CHILD_TABLE_NAMES

PROJECTION_SCHEMA = "suite_palimpsest_compressed_projection_v1"
PRIVATE_CHAT_TEXT_POLICY = "metadata_only_no_raw_private_text"


def utc_now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def json_text(value: Any) -> str:
    return json.dumps(value if value is not None else {}, sort_keys=True, ensure_ascii=False, default=str)


def short_text(value: Any, limit: int = 500) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "..."


def as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def as_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def compact_x_comment(comment: Mapping[str, Any], *, limit: int = 360) -> dict[str, Any]:
    return {
        "author_handle": str(comment.get("author_handle") or ""),
        "author_name": str(comment.get("author_name") or ""),
        "comment_url": str(comment.get("comment_url") or ""),
        "posted_at": str(comment.get("latest_timestamp") or comment.get("first_seen_at") or ""),
        "text": short_text(comment.get("text"), limit),
        "is_self_reply": bool(comment.get("is_self_reply")),
    }


def compact_external_ref(url: str, *, content_type: str = "link", enrichment: Mapping[str, Any] | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {
        "url": str(url or ""),
        "content_type": content_type,
    }
    if enrichment:
        for key in ("domain", "title", "description", "fetch_status", "repo_key", "owner", "repo"):
            if enrichment.get(key) not in (None, ""):
                item[key] = short_text(enrichment.get(key), 500)
    return item


def build_x_compressed_projection(
    *,
    status_id: str,
    post_text: str,
    author_handle: str = "",
    author_name: str = "",
    post_url: str = "",
    posted_at: str = "",
    captured_at: str = "",
    comments: Sequence[Mapping[str, Any]] = (),
    media_refs: Sequence[Mapping[str, Any]] = (),
    urls: Sequence[str] = (),
    github_repos: Sequence[Mapping[str, Any]] = (),
    domains: Sequence[str] = (),
    metrics: Mapping[str, Any] | None = None,
    content_types: Sequence[str] = (),
) -> dict[str, Any]:
    """Build the one-father-row product projection for an X logical post."""
    metrics = dict(metrics or {})
    comments_compact = [compact_x_comment(comment) for comment in comments[:80]]
    media_compact = [
        {
            key: item.get(key)
            for key in ("kind", "storage", "path", "source_url", "poster_url", "exists", "width", "height", "sha256", "alt")
            if item.get(key) not in (None, "")
        }
        for item in media_refs[:80]
        if isinstance(item, Mapping)
    ]
    external_refs = [compact_external_ref(url, content_type="github_repo" if "github.com/" in str(url).lower() else "link") for url in urls[:80]]
    repo_refs = [
        {
            "owner": str(repo.get("owner") or ""),
            "repo": str(repo.get("repo") or ""),
            "repo_url": str(repo.get("repo_url") or repo.get("url") or ""),
        }
        for repo in github_repos[:40]
        if isinstance(repo, Mapping)
    ]
    comment_text = "\n".join(item["text"] for item in comments_compact if item.get("text"))
    title = f"{author_handle or author_name or 'X'} post"
    summary_parts = [
        short_text(post_text, 220),
        f"{len(comments)} comments" if comments else "",
        f"{len(media_compact)} media refs" if media_compact else "",
        f"{len(external_refs)} external refs" if external_refs else "",
    ]
    summary = " | ".join(part for part in summary_parts if part)[:1000]
    metadata = {
        "schema": PROJECTION_SCHEMA,
        "projection_contract": "compressed_many_child_to_one_father",
        "logical_data_item_type": "x_post",
        "logical_data_item_id": status_id,
        "product_projection_exists": True,
        "human_readable_fields": {
            "Post text": post_text,
            "Author": author_handle or author_name,
            "Posted at": posted_at,
            "Comments": comments_compact,
            "Media refs": media_compact,
            "External refs": external_refs,
            "Metrics": dict(metrics),
        },
        "x": {
            "status_id": status_id,
            "post_url": post_url,
            "post_text": post_text,
            "author_handle": author_handle,
            "author_name": author_name,
            "posted_at": posted_at,
            "captured_at": captured_at,
            "comments": comments_compact,
            "comments_text": comment_text[:20000],
            "media_refs": media_compact,
            "external_refs": external_refs,
            "github_repos": repo_refs,
            "domains": list(domains[:80]),
            "metrics": dict(metrics),
            "content_types": list(content_types),
        },
        "child_projection": {
            "mode": "compressed_many_to_one",
            "expected_child_row_types": [
                "post",
                "comment",
                "thread_context",
                "image",
                "video",
                "github_repo",
                "repo_snapshot",
                "external_page",
                "page_snapshot",
                "screenshot",
                "media_ref",
                "metric",
            ],
        },
        "post_text": post_text,
        "comments_text": comment_text[:20000],
        "media_refs": media_compact,
        "external_refs": external_refs,
        "metrics": dict(metrics),
    }
    return {"title": title[:240], "summary": summary, "metadata": metadata}


def _thread_key(row: Mapping[str, Any], index: int = 0) -> str:
    return str(row.get("thread_key") or row.get("source_thread_id") or row.get("source_session_id") or row.get("source_record_id") or f"row:{index}")


def build_aichat_compressed_projection(thread_key: str, rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Build metadata-only Palimpsest projection for one AI conversation/session."""
    sources = sorted({str(row.get("source") or "") for row in rows if row.get("source")})
    providers = sorted({str(row.get("internal_source_type") or row.get("source_provider") or "") for row in rows if row.get("internal_source_type") or row.get("source_provider")})
    models = Counter(str(row.get("model") or "") for row in rows if row.get("model"))
    roles = Counter(str(row.get("role") or "") for row in rows if row.get("role"))
    kinds = Counter(str(row.get("record_kind") or row.get("row_type") or "") for row in rows if row.get("record_kind") or row.get("row_type"))
    event_times = sorted(str(row.get("event_at_utc") or row.get("event_at") or "") for row in rows if row.get("event_at_utc") or row.get("event_at"))
    costs = [as_float(row.get("estimated_cost_usd") or row.get("cost_usd")) for row in rows]
    message_count = sum(1 for row in rows if str(row.get("record_kind") or row.get("row_type") or "") == "message")
    input_tokens = sum(as_int(row.get("input_tokens")) for row in rows)
    output_tokens = sum(as_int(row.get("output_tokens")) for row in rows)
    reasoning_tokens = sum(as_int(row.get("reasoning_tokens")) for row in rows)
    cached_input_tokens = sum(as_int(row.get("cached_input_tokens")) for row in rows)
    tool_tokens = sum(as_int(row.get("tool_tokens")) for row in rows)
    provider_total_tokens = sum(as_int(row.get("provider_total_tokens") or row.get("total_tokens")) for row in rows)
    dominant_model = models.most_common(1)[0][0] if models else ""
    latest_at = event_times[-1] if event_times else ""
    source_label = ", ".join(sources or providers or ["ai_chat"])
    title = f"{source_label} thread {thread_key[-8:]}" if thread_key else f"{source_label} thread"
    summary = (
        f"{message_count} messages"
        + (f" | latest {latest_at}" if latest_at else "")
        + (f" | model {dominant_model}" if dominant_model else "")
        + (f" | {provider_total_tokens} tokens" if provider_total_tokens else "")
    )
    metadata = {
        "schema": PROJECTION_SCHEMA,
        "projection_contract": "compressed_many_child_to_one_father",
        "logical_data_item_type": "ai_chat_thread",
        "logical_data_item_id": thread_key,
        "product_projection_exists": True,
        "text_policy": PRIVATE_CHAT_TEXT_POLICY,
        "raw_private_text_in_projection": False,
        "human_readable_fields": {
            "Summary": summary,
            "Latest at": latest_at,
            "Source": source_label,
            "Model": dominant_model,
            "Message count": message_count,
            "Token total": provider_total_tokens,
            "Estimated cost USD": round(sum(costs), 8),
        },
        "ai_chat": {
            "thread_key": thread_key,
            "summary": summary,
            "latest_at": latest_at,
            "first_at": event_times[0] if event_times else "",
            "sources": sources,
            "providers": providers,
            "model": dominant_model,
            "models": dict(models),
            "message_count": message_count,
            "role_counts": dict(roles),
            "row_kind_counts": dict(kinds),
            "token_totals": {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "reasoning_tokens": reasoning_tokens,
                "cached_input_tokens": cached_input_tokens,
                "tool_tokens": tool_tokens,
                "provider_total_tokens": provider_total_tokens,
            },
            "estimated_cost_usd": round(sum(costs), 8),
        },
        "child_projection": {
            "mode": "compressed_many_to_one",
            "expected_child_row_types": ["chat", "message", "token_receipt", "tool_call", "model_usage"],
        },
        "message_count": message_count,
        "latest_at": latest_at,
        "source": source_label,
        "model": dominant_model,
        "provider_total_tokens": provider_total_tokens,
        "estimated_cost_usd": round(sum(costs), 8),
        "conversation_text": "",
    }
    return {"title": title[:240], "summary": summary[:1000], "metadata": metadata}


def build_aichat_projection_map(rows: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for index, row in enumerate(rows):
        grouped[_thread_key(row, index)].append(row)
    return {thread_key: build_aichat_compressed_projection(thread_key, group) for thread_key, group in grouped.items()}


def db_connect():
    if suite_db.is_postgres():
        return suite_db.connect_postgres()
    conn = sqlite3.connect(ROOT / "runtime" / "db" / "suite-v1.5.sqlite3")
    conn.row_factory = sqlite3.Row
    return conn


def quote_ident(name: str) -> str:
    if name not in {"palimpsest", "suite_data_registry", *CHILD_TABLE_NAMES}:
        raise ValueError(f"unknown table: {name}")
    return '"' + name.replace('"', '""') + '"'


def quote_name(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def table_columns(conn: Any, table: str) -> set[str]:
    return {str(row["name"]) for row in conn.execute(f"PRAGMA table_info({quote_ident(table)})")}


def _parse_json(value: Any, default: Any) -> Any:
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value or "")
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _metadata_has_mother(metadata_json: Any) -> bool:
    metadata = _parse_json(metadata_json, {})
    if not isinstance(metadata, Mapping):
        return False
    mother = metadata.get("mother_registry")
    return bool(
        metadata.get("row_type_registry_id")
        and metadata.get("mother_row_type_registry_id")
        and metadata.get("parent_palimpsest_id")
        and metadata.get("source_fact_id")
        and isinstance(mother, Mapping)
        and mother.get("registry_id")
        and mother.get("registry_level") == "row_type"
        and mother.get("child_table")
        and mother.get("row_type")
    )


def _metadata_has_projection(metadata_json: Any) -> bool:
    metadata = _parse_json(metadata_json, {})
    if not isinstance(metadata, Mapping):
        return False
    return bool(
        metadata.get("schema") == PROJECTION_SCHEMA
        or metadata.get("projection_contract")
        or metadata.get("product_projection_exists") is True
    )


def _table_exists(conn: Any, table: str) -> bool:
    try:
        conn.execute(f"SELECT 1 FROM {quote_ident(table)} LIMIT 1").fetchone()
        return True
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        return False


def _count_missing(rows: Sequence[Mapping[str, Any]], column: str) -> int:
    return sum(1 for row in rows if column in row.keys() and not str(row.get(column) or "").strip())


def _rows_as_dicts(rows: Iterable[Any]) -> list[dict[str, Any]]:
    return [dict(row) for row in rows]


def _child_counts(conn: Any, table: str) -> list[dict[str, Any]]:
    return _rows_as_dicts(
        conn.execute(
            f"""
            SELECT palimpsest_id, COUNT(*) AS child_rows
            FROM {quote_ident(table)}
            WHERE COALESCE(palimpsest_id,'') <> ''
            GROUP BY palimpsest_id
            ORDER BY child_rows DESC, palimpsest_id
            """
        ).fetchall()
    )


def verify_table(conn: Any, table: str) -> dict[str, Any]:
    if table not in CHILD_TABLE_NAMES:
        raise ValueError(f"unknown child table: {table}")
    if not _table_exists(conn, table):
        return {"table": table, "status": "not_available", "reason": "child table missing"}
    columns = table_columns(conn, table)
    pk = CHILD_TABLE_ID_COLUMNS[table]
    select_columns = [column for column in (pk, "palimpsest_id", "row_type", "source_lane_id", "source_record_id", "metadata_json") if column in columns]
    rows = _rows_as_dicts(conn.execute(f"SELECT {', '.join(quote_name(c) for c in select_columns)} FROM {quote_ident(table)}").fetchall())
    total = len(rows)
    counts = _child_counts(conn, table)
    father_ids = [str(row["palimpsest_id"] or "") for row in counts if row.get("palimpsest_id")]
    father_rows: list[dict[str, Any]] = []
    if father_ids:
        for father_id in father_ids:
            row = conn.execute(
                """
                SELECT palimpsest_id, title, summary, metadata_json
                FROM palimpsest
                WHERE palimpsest_id = ?
                LIMIT 1
                """,
                (father_id,),
            ).fetchone()
            if row:
                father_rows.append(dict(row))
    father_row_ids = {str(row.get("palimpsest_id") or "") for row in father_rows}
    orphan_rows = sum(1 for row in rows if not str(row.get("palimpsest_id") or "") or str(row.get("palimpsest_id") or "") not in father_row_ids)
    values = [as_int(row.get("child_rows")) for row in counts]
    child_rows_per_father = {
        "min": min(values) if values else 0,
        "max": max(values) if values else 0,
        "avg": round(mean(values), 3) if values else 0,
    }
    exact = bool(total and len(values) == total and child_rows_per_father["max"] == 1 and orphan_rows == 0)
    compressed = bool(child_rows_per_father["max"] > 1)
    product_rows = [
        row for row in father_rows
        if str(row.get("title") or "").strip()
        and (str(row.get("summary") or "").strip() or str(row.get("metadata_json") or "").strip() not in {"", "{}"})
    ]
    projection_marked_rows = [row for row in father_rows if _metadata_has_projection(row.get("metadata_json"))]
    product_projection_exists = bool(total == 0 or (len(product_rows) == len(father_ids) and orphan_rows == 0))
    missing = {
        "missing_palimpsest_id": _count_missing(rows, "palimpsest_id"),
        "missing_child_data_id": _count_missing(rows, pk),
        "missing_row_type": _count_missing(rows, "row_type"),
        "missing_source_lane_id": _count_missing(rows, "source_lane_id"),
        "missing_source_record_id": _count_missing(rows, "source_record_id"),
        "missing_mother_registry_metadata": sum(1 for row in rows if "metadata_json" in row and not _metadata_has_mother(row.get("metadata_json"))),
    }
    status = "ok"
    if orphan_rows or any(missing.values()):
        status = "failed"
    elif not product_projection_exists:
        status = "failed"
    row_type_counts = Counter(str(row.get("row_type") or "") for row in rows if row.get("row_type"))
    return {
        "table": table,
        "status": status,
        "child_rows": total,
        "distinct_palimpsest_fathers": len(father_ids),
        "orphan_rows": orphan_rows,
        "child_rows_per_father": child_rows_per_father,
        "lane_shape": "exact_1_to_1" if exact else ("compressed_many_to_one" if compressed else "empty_or_unclassified"),
        "product_projection_exists": product_projection_exists,
        "projection_marked_father_rows": len(projection_marked_rows),
        "missing_counts": missing,
        "row_type_counts": dict(row_type_counts),
    }


def verify_connection(conn: Any, *, table: str | None = None) -> dict[str, Any]:
    tables = [table] if table else list(CHILD_TABLE_NAMES)
    results = {child_table: verify_table(conn, child_table) for child_table in tables}
    failed = [name for name, item in results.items() if item.get("status") == "failed"]
    return {
        "status": "ok" if not failed else "failed",
        "generated_at": utc_now(),
        "contract": {
            "schema": PROJECTION_SCHEMA,
            "rule": "Child rows may be many-to-one; Palimpsest must expose one product father row per logical data item.",
            "failure_conditions": ["orphan child rows", "missing registry-derived identity", "missing product father projection"],
        },
        "tables": results,
    }


def verify_live(*, table: str | None = None) -> dict[str, Any]:
    with db_connect() as conn:
        return verify_connection(conn, table=table)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Palimpsest compressed projection contract")
    parser.add_argument("--table", choices=CHILD_TABLE_NAMES)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = verify_live(table=args.table)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"status: {result['status']}")
        for table, item in result["tables"].items():
            print(
                f"{table}: {item.get('status')} child_rows={item.get('child_rows')} "
                f"fathers={item.get('distinct_palimpsest_fathers')} orphans={item.get('orphan_rows')} "
                f"shape={item.get('lane_shape')}"
            )
    return 0 if result.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
