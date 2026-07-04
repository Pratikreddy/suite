"""Engine + live data-contract tests for the Postgres cutover.

Run:  runtime/venv/bin/python backend/tests/test_engine_parity.py

Covers the builder-review gaps:
  1. Live Postgres exposes only approved product tables.
  2. The suite_db SQL translator (the risky regex layer) is unit-tested on every
     transformation it performs.
  3. Live endpoints on the active engine return sane shapes.

Exits non-zero if anything fails.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.api import db as suite_db  # noqa: E402

PASS, FAIL = 0, 0


def check(label: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS  {label}")
    else:
        FAIL += 1
        print(f"FAIL  {label}  {detail}")


# --------------------------------------------------------------------------- #
# 1. Translator unit tests (the regex layer)                                  #
# --------------------------------------------------------------------------- #
def t(sql, params=None):
    return suite_db._translate(sql, params)[0]


def test_translator() -> None:
    check("positional ? -> %s", t("SELECT * FROM x WHERE a=?", ("v",)) == "SELECT * FROM x WHERE a=%s")
    check("named :a -> %(a)s", "%(a)s" in t("INSERT INTO x(a) VALUES(:a)", {"a": 1}))
    check("PRAGMA table_info -> information_schema", "information_schema.columns" in t("PRAGMA table_info(palimpsest)"))
    check("other PRAGMA -> no-op", t("PRAGMA journal_mode=WAL") == "SELECT 1")
    check("LIKE -> ILIKE", "ILIKE" in t("SELECT 1 WHERE a LIKE ?", ("%x%",)) and "LIKE ?" not in t("SELECT 1 WHERE a LIKE ?", ("%x%",)).replace("ILIKE", ""))
    check("INTEGER PRIMARY KEY -> BIGSERIAL", "BIGSERIAL PRIMARY KEY" in t("CREATE TABLE t(id INTEGER PRIMARY KEY AUTOINCREMENT)"))
    check("AUTOINCREMENT removed", "AUTOINCREMENT" not in t("CREATE TABLE t(id INTEGER PRIMARY KEY AUTOINCREMENT)"))
    check("json_extract -> ->>", "->> 'k'" in t("SELECT json_extract(metadata_json,'$.k') FROM x"))
    check("json_array_length -> jsonb_array_length", "jsonb_array_length" in t("SELECT json_array_length(tags_json) FROM x"))
    check("json_each -> jsonb_array_elements", "jsonb_array_elements" in t("SELECT 1 FROM p, json_each(p.tags_json) AS tag"))
    check("CURRENT_TIMESTAMP -> to_char", "to_char" in t("UPDATE x SET updated_at=CURRENT_TIMESTAMP"))
    check("CREATE VIEW IF NOT EXISTS -> OR REPLACE", "CREATE OR REPLACE" in t("CREATE VIEW IF NOT EXISTS v AS SELECT 1"))
    check("main. prefix stripped", "main." not in t("DROP TABLE IF EXISTS main.foo"))
    check("rowid -> ctid", "ctid" in t("SELECT 1 FROM x ORDER BY rowid"))
    # the colon-in-replacement regression: named params must not break to_char(...:MI:SS)
    sql = t("INSERT INTO x(a,updated_at) VALUES(:a, CURRENT_TIMESTAMP)", {"a": 1})
    check("named params + CURRENT_TIMESTAMP coexist", "%(a)s" in sql and "to_char" in sql and "%(MI)s" not in sql)


# --------------------------------------------------------------------------- #
# 2. Live Postgres product contract                                           #
# --------------------------------------------------------------------------- #
PRODUCT_TABLES = ["palimpsest", "aichats", "communications", "x", "maps", "charts",
                  "switchboard", "agentops", "articles", "finances", "meetings",
                  "youtube", "google", "gmail", "media", "notes"]
INTERNAL_CHILD_TABLES = ["timeline", "readiness"]


def test_count_parity() -> None:
    pconn = suite_db.connect_postgres()
    try:
        existing = {
            row["table_name"]
            for row in pconn.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE'"
            )
        }
        for tbl in PRODUCT_TABLES:
            check(f"product table exists {tbl}", tbl in existing)
        for tbl in INTERNAL_CHILD_TABLES:
            check(f"internal child table absent {tbl}", tbl not in existing)
        chat_kinds = {row["kind"] for row in pconn.execute("SELECT DISTINCT kind FROM aichats")}
        media_kinds = {row["kind"] for row in pconn.execute("SELECT DISTINCT kind FROM media")}
        media_types = {row["media_type"] for row in pconn.execute("SELECT DISTINCT media_type FROM media")}
        check("aichats child kinds are source-specific", "agent_session" not in chat_kinds and bool(chat_kinds), str(sorted(chat_kinds))[:240])
        # image/audio moved from kind to media_type; kind now carries the media lane
        check("media child kinds are media-specific", bool(media_kinds) and not media_kinds & {"", None}, str(sorted(k for k in media_kinds if k)))
        check("media types include image/audio", {"image", "audio"}.issubset(media_types), str(sorted(t for t in media_types if t)))
    finally:
        pconn.close()


# --------------------------------------------------------------------------- #
# 3. Live endpoint sanity on the active engine                                #
# --------------------------------------------------------------------------- #
def test_endpoints() -> None:
    from backend.api import read_api as m
    check("status_payload shape", "health" in m.status_payload())
    expected_tables = len(m.CHILD_TABLE_NAMES) + 1  # spine + satellites
    check(f"data_model has {expected_tables} tables", len(m.data_model_payload()["tables"]) == expected_tables)
    st, payload = m.data_table_payload({"db": ["suite"], "table": ["aichats"], "limit": ["1"]})
    check("data_table aichats ok", st == 200 and payload["row_count"] > 0)
    check("data_table label honest", ("Postgres" in payload["db_label"]) == suite_db.is_postgres())
    check("search returns list", isinstance(m.search_payload({"q": ["the"]}).get("results"), list))


if __name__ == "__main__":
    print(f"engine = {suite_db.engine()}\n--- translator ---")
    test_translator()
    print("--- count parity ---")
    test_count_parity()
    print("--- endpoints ---")
    test_endpoints()
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)
