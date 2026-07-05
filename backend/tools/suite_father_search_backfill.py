#!/usr/bin/env python3
"""Backfill palimpsest.search_text from real child-row content, per table.

Root cause this fixes: father rows have correct ids and correct row counts
(child_mother_father_identity gate passes), but for 7 of 13 child tables the
actual substantive text content of the children never made it into the
father's search_text column -- so search/fetch/cache off the father alone
missed real content even though the identity chain was perfectly intact.
Row-count tie-out was never proof of content compression; this is the fix
for that gap, table by table, idempotent and safe to re-run.

Each table gets a SQL aggregation (STRING_AGG grouped by palimpsest_id, most
recent/relevant rows first, length-capped) written into palimpsest.search_text
via UPDATE ... FROM. Nothing is deleted; existing title/summary are untouched.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api import db as suite_db  # noqa: E402

CAP = 12000  # chars kept per father search_text; generous for LIKE search, bounded for storage


def _run(conn: Any, sql: str, params: dict[str, Any] | None = None) -> int:
    result = conn.execute(sql, params or {})
    try:
        return result.rowcount if hasattr(result, "rowcount") else 0
    except Exception:
        return 0


def backfill_x(conn: Any) -> dict[str, Any]:
    # x already stores full comments_text on the 'post' row -- just copy it up.
    sql = f"""
        UPDATE palimpsest p
        SET search_text = LEFT(
            TRIM(BOTH FROM COALESCE(c.post_text, '') || E'\\n\\n' || COALESCE(c.comments_text, '')),
            {CAP}
        )
        FROM x c
        WHERE c.row_type = 'post'
          AND c.palimpsest_id = p.palimpsest_id
          AND p.kind = 'tweet'
          AND (COALESCE(length(p.search_text), 0) < length(COALESCE(c.post_text,'') || COALESCE(c.comments_text,'')))
    """
    return {"table": "x", "rows_updated": _run(conn, sql)}


def backfill_aichats(conn: Any) -> dict[str, Any]:
    # Aggregate real message content per conversation. Ordered by source_row_number
    # so the transcript reads in order, not randomly.
    sql = f"""
        UPDATE palimpsest p
        SET search_text = LEFT(agg.txt, {CAP})
        FROM (
            SELECT palimpsest_id,
                   STRING_AGG(role || ': ' || content_text, E'\\n' ORDER BY source_row_number, created_at) AS txt
            FROM aichats
            WHERE row_type = 'message' AND COALESCE(content_text, '') <> ''
            GROUP BY palimpsest_id
        ) agg
        WHERE agg.palimpsest_id = p.palimpsest_id
          AND p.kind = 'agent_session'
          AND COALESCE(length(p.search_text), 0) < LEAST(length(agg.txt), {CAP})
    """
    return {"table": "aichats", "rows_updated": _run(conn, sql)}


def backfill_finances(conn: Any) -> dict[str, Any]:
    sql = f"""
        UPDATE palimpsest p
        SET search_text = LEFT(agg.txt, {CAP})
        FROM (
            SELECT palimpsest_id,
                   STRING_AGG(DISTINCT COALESCE(summary, '') || ' | ' || COALESCE(description_text, ''), E'\\n') AS txt
            FROM finances
            WHERE row_type = 'transaction'
            GROUP BY palimpsest_id
        ) agg
        WHERE agg.palimpsest_id = p.palimpsest_id
          AND p.kind = 'finance'
          AND COALESCE(length(p.search_text), 0) = 0
    """
    return {"table": "finances", "rows_updated": _run(conn, sql)}


def backfill_media(conn: Any) -> dict[str, Any]:
    sql = f"""
        UPDATE palimpsest p
        SET search_text = LEFT(agg.txt, {CAP})
        FROM (
            SELECT palimpsest_id,
                   STRING_AGG(DISTINCT COALESCE(title, '') || ' | ' || COALESCE(summary, ''), E'\\n') AS txt
            FROM media
            GROUP BY palimpsest_id
        ) agg
        WHERE agg.palimpsest_id = p.palimpsest_id
          AND p.kind = 'media'
          AND COALESCE(length(p.search_text), 0) < length(agg.txt)
    """
    return {"table": "media", "rows_updated": _run(conn, sql)}


def backfill_communications(conn: Any) -> dict[str, Any]:
    sql = f"""
        UPDATE palimpsest p
        SET search_text = LEFT(agg.txt, {CAP})
        FROM (
            SELECT palimpsest_id,
                   STRING_AGG(COALESCE(summary, ''), E'\\n' ORDER BY happened_at) AS txt
            FROM communications
            WHERE row_type = 'message' AND COALESCE(summary, '') <> ''
            GROUP BY palimpsest_id
        ) agg
        WHERE agg.palimpsest_id = p.palimpsest_id
          AND p.kind = 'communication'
          AND COALESCE(length(p.search_text), 0) < length(agg.txt)
    """
    return {"table": "communications", "rows_updated": _run(conn, sql)}


def backfill_agentops(conn: Any) -> dict[str, Any]:
    sql = f"""
        UPDATE palimpsest p
        SET search_text = LEFT(agg.txt, {CAP})
        FROM (
            SELECT palimpsest_id,
                   STRING_AGG(COALESCE(title, '') || ' | ' || COALESCE(summary, ''), E'\\n' ORDER BY happened_at) AS txt
            FROM agentops
            GROUP BY palimpsest_id
        ) agg
        WHERE agg.palimpsest_id = p.palimpsest_id
          AND p.kind = 'agentops_note'
          AND COALESCE(length(p.search_text), 0) < length(agg.txt)
    """
    return {"table": "agentops", "rows_updated": _run(conn, sql)}


def backfill_switchboard(conn: Any) -> dict[str, Any]:
    sql = f"""
        UPDATE palimpsest p
        SET search_text = LEFT(agg.txt, {CAP})
        FROM (
            SELECT palimpsest_id,
                   STRING_AGG(COALESCE(title, '') || ' | ' || COALESCE(summary, ''), E'\\n' ORDER BY happened_at) AS txt
            FROM switchboard
            GROUP BY palimpsest_id
        ) agg
        WHERE agg.palimpsest_id = p.palimpsest_id
          AND p.kind = 'task'
          AND COALESCE(length(p.search_text), 0) < length(agg.txt)
    """
    return {"table": "switchboard", "rows_updated": _run(conn, sql)}


def backfill_gmail(conn: Any) -> dict[str, Any]:
    sql = f"""
        UPDATE palimpsest p
        SET search_text = LEFT(agg.txt, {CAP})
        FROM (
            SELECT palimpsest_id,
                   STRING_AGG(DISTINCT COALESCE(subject, '') || ' | ' || COALESCE(from_email, '') || E'\\n' || COALESCE(summary, ''), E'\\n')
                   AS txt
            FROM gmail
            GROUP BY palimpsest_id
        ) agg
        WHERE agg.palimpsest_id = p.palimpsest_id
          AND p.kind = 'gmail'
          AND COALESCE(length(p.search_text), 0) < length(agg.txt)
    """
    return {"table": "gmail", "rows_updated": _run(conn, sql)}


def backfill_google(conn: Any) -> dict[str, Any]:
    sql = f"""
        UPDATE palimpsest p
        SET search_text = LEFT(agg.txt, {CAP})
        FROM (
            SELECT palimpsest_id,
                   STRING_AGG(DISTINCT COALESCE(title, '') || ' | ' || COALESCE(service_name, '') || ' ' || COALESCE(google_object_type, '') || ' | ' || COALESCE(summary, ''), E'\\n')
                   AS txt
            FROM google
            GROUP BY palimpsest_id
        ) agg
        WHERE agg.palimpsest_id = p.palimpsest_id
          AND p.kind = 'google'
          AND COALESCE(length(p.search_text), 0) < length(agg.txt)
    """
    return {"table": "google", "rows_updated": _run(conn, sql)}


TABLE_BACKFILLS = {
    "finances": backfill_finances,
    "aichats": backfill_aichats,
    "media": backfill_media,
    "communications": backfill_communications,
    "agentops": backfill_agentops,
    "switchboard": backfill_switchboard,
    "x": backfill_x,
    "gmail": backfill_gmail,
    "google": backfill_google,
}


def run_one(table: str) -> dict[str, Any]:
    fn = TABLE_BACKFILLS[table]
    conn = suite_db.connect_postgres()
    result = fn(conn)
    conn.commit()
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table", choices=sorted(TABLE_BACKFILLS), help="Run one table only")
    parser.add_argument("--all", action="store_true", help="Run every configured table")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not args.table and not args.all:
        parser.error("pass --table <name> or --all")

    tables = [args.table] if args.table else list(TABLE_BACKFILLS)
    results = [run_one(t) for t in tables]
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for r in results:
            print(f"{r['table']}: {r['rows_updated']} rows updated")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
