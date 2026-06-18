# Handoff note for Claude (resume this thread)

I need a one-click culprit map + blame trail for the suite v1.5 data rewrite behavior.

## What actually happened (verified)

1) Culprit commit in local suite repo
- Commit: `61d9d67` on `suite`
- Commit author/email in local repo metadata: `Pratikreddy <pratik@example.com>`
- Commit message: `suite 1.5`
- Commit time: `2026-06-15 10:02:29 +0530`

2) Claudecode log session that did the rebuild work
- Session file: `/Users/p/.claude/projects/-Users-p-Users-p/05482967-a12b-463b-9f8c-c9ac0815aa33.jsonl`
- Assistant model in that session: `claude-opus-4-8`
- Logged end-of-run line includes: `Implemented and amended into 61d9d67 suite 1.5` and `runtime/suite-v1.5.sqlite3 is rebuilt`

3) What code path does the DB reset
- `start.sh` itself does **not** delete/drop DB files.
- DB reset behavior is in `runtime/services/suite_read_api.py`:
  - `ensure_database()` calls `_create_schema(conn, reset_palimpsest=...)`
  - `_create_schema(...)` calls `create_palimpsest_schema(...)`
  - `_clear_rows(conn, clear_product=True)` clears rows
  - `_sync_child_tables_from_palimpsest(...)` syncs children
  - `_drop_legacy_projection_tables(conn)` drops old projection tables

4) Why this matters for the “data deleted/disappeared” feeling
- App restart/start scripts restart services, but rebuild is triggered from read-API code when schema/source state is considered stale (or forced by the rebuild flow).
- The user-visible rebuild line in the logged session is not an explicit start.sh delete command.

## Exact source pointers
- `runtime/services/suite_read_api.py` lines around 202, 226-240, 398-403, 661, 680, 1887-188? (rebuild and sync/drop calls)
- `start.sh` path check: it only runs background services via `nohup` on 8790/8787/8788.
- Chat evidence is in `/Users/p/.claude/projects/-Users-p-Users-p/05482967-a12b-463b-9f8c-c9ac0815aa33.jsonl`.

## One-button automation (already added)
- Script: `/Users/p/Desktop/suite/agent-ops/proof/culprit-map.command`
- Run with: `bash /Users/p/Desktop/suite/agent-ops/proof/culprit-map.command`
- Optional: `bash /Users/p/Desktop/suite/agent-ops/proof/culprit-map.command /Users/p/Desktop/suite /Users/p/.claude/projects/-Users-p-Users-p`
- Output includes: latest commit trail + code hot lines + matched Claude sessions + start.sh checks.

Paste this as-is.
