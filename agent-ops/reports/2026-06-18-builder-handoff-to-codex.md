# Builder → Codex handoff (2026-06-18)

Dense, point-by-point. Source of truth = **live Postgres** (127.0.0.1:**5433**, db `suite`, user `p`, no password) + the **`suite` git branch** in `/Users/p/Desktop/suite`. Verify in live DB / exact files before claiming anything is done.

---

## 0. Operating facts (read first)
- **Engine = Postgres**, live. Single switch: [`runtime/suite-db.json`](../../runtime/suite-db.json) `"engine": "postgres"|"sqlite"`. Flip to `sqlite` = instant rollback (SQLite file `runtime/suite-v1.5.sqlite3` kept as backup, never deleted).
- **Dialect adapter**: [`runtime/services/suite_db.py`](../../runtime/services/suite_db.py) — wraps psycopg2 to mimic the sqlite3 API the app uses, and regex-translates SQLite→PG (`?`/`:named` params, PRAGMA→information_schema/no-op, `json_extract`→`->>`, `json_each`→`jsonb_array_elements`, `json_valid` CHECK stripped, `CURRENT_TIMESTAMP`→`to_char`, `INTEGER PK`→`BIGSERIAL`, `rowid`→`ctid`, `LIKE`→`ILIKE`, `main.`/`temp.` stripped, `CREATE VIEW IF NOT EXISTS`→`CREATE OR REPLACE`, **`char(N)`→`chr(N)`**). This regex layer is the riskiest code — see tests below.
- **Tests**: [`runtime/services/test_engine_parity.py`](../../runtime/services/test_engine_parity.py) — translator unit tests + SQLite↔PG row-count parity (15 tables incl. `communications`) + endpoint sanity. Run: `runtime/venv/bin/python runtime/services/test_engine_parity.py`.
- **Ports**: read-API 8790, palimpsest UI 8788, switchboard 8787, Metabase 3030. Managed read-API must **not** run with `--reload` (caused PG rebuild/deadlock loops).
- **Materialization is rebuild-from-source**: `ensure_database()` / `_ensure_database_postgres()` rebuild product tables from source files; freshness marker = `runtime/.pg-built-at`. First rebuild after a source change ≈ 3–4 min on PG, then cached. Product upserts are append/upsert-only (no wipe).
- **Collision warning**: builder (Claude) and Codex have both edited `runtime/services/suite_read_api.py` in the live tree. Use the worktrees (`suite-claude-continue` = `builder/continue-main-plan`, `suite-codex-aichat-audit`) to avoid clobbering. Live = `/Users/p/Desktop/suite`.

---

## 1. DONE & verified
- **Postgres full cutover** — live; `postgresql@16` brew service on **5433** (separate from a pre-existing PG on 5432 that belongs to ANOTHER project — do not touch 5432). 34/34 parity tests.
- **Cutover review fixes** — tracked config (`.gitignore` exceptions + `suite-db.example.json` + `config()` auto-seed), honest API labels (`Suite DB (Postgres)` / `postgres://suite`), uptime routed off direct-SQLite, one JSON model (`_json` cols are **text**; deleted the old jsonb migrate script), DBeaver flattened views skipped on PG (a failed best-effort `CREATE VIEW` aborts the PG txn).
- **#1** clickable table → `/data` row-card viewer. **#2** meetings panel (13 cards + raw-status badges, not 26 buttons). **#3** table star-ratings. **#5** size column (`pg_total_relation_size`). **#9** `annotation_json` + `label` columns on all 15 tables (additive, never overwritten by rebuild). **#17 (part)** per-request compute-time log → `runtime/logs/read-api.log` (`start.sh` hardening NOT done).
- **AI-chat conversation_text cleaned (ChatGPT + Claude-web)** — verified live:
  - Root cause: `_message_content_text` ([suite_read_api.py:~2460](../../runtime/services/suite_read_api.py)) never read ChatGPT's `content.parts[]` → empty turns → raw-JSON fallback.
  - Also fixed: `_assistant_full_text` ([~2378](../../runtime/services/suite_read_api.py)) now returns **clean turns only**; raw JSON stays as file provenance (`source_path`), never the user-facing text (was being appended via `thread_text`).
  - Result (live): `chatgpt_web_export` raw-JSON dumps **1,573 → 0**, all **2,779** rows now ordered `user:/assistant:` turns. Offline proof on real exports: 35% → 100%.
  - Backfill path: `_fill_palimpsest_full_text(conn)` + `_promote_child_typed_columns(conn)` (the latter needs the `char(N)→chr(N)` adapter fix).

---

## 2. NOT DONE — priority order

### A. AI-chat COVERAGE gap (biggest #4 piece, "everything has to be pulled")
Per-family **index vs DB** (index = `palimpsest/private/palimpsest-rag/timeline/assistant_ingestion_records.jsonl`, 31,806 records):
| family | raw source | on disk | DB `aichats` | state |
|---|---|--:|--:|---|
| chatgpt_web_export | `/Users/p/Downloads/<hash>-<date>/conversations-NNN.json` (mapping graph) | zips | 2,779 | ✅ clean turns |
| claude_web_export | `/Users/p/Downloads/drive-download-*/conversations.json` (`chat_messages[]`) | 1 file | 257 (204 turns, **53 empty convos**) | ⚠ 53 genuinely-empty |
| claude_code_jsonl | `/Users/p/.claude/projects/<proj>/<uuid>.jsonl` (per-line events) | 63 files | **47** | ❌ most not pulled |
| codex_session_jsonl | `/Users/p/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl` (per-line `{timestamp,type,payload}`, ~470 lines/file) | 157 files | **34** | ❌ ~123 sessions missing |
| codex_usage_event | accounting/token events | — | 104 | ✅ correctly empty (not chat) |
| claude_desktop_app_support | `/Users/p/Library/Application Support/Claude/claude-code-sessions/…` | 21 | **0** | ❌ not materialized |
- Goal: **one `aichats` row per session, full ordered text**. Pull ALL codex/claude-code/claude-desktop sessions. This edits the ingestion/materialization (`assistant_usage` walls + `_assistant_raw_cache`/`_assistant_jsonl_payloads` in suite_read_api.py).
- Note: ChatGPT parser sorts mapping nodes by `create_time`; reference prior art `pionxzh/chatgpt-exporter`. Codex/claude-code also store other user data (tool calls, file ops) — decide what becomes `conversation_text` vs provenance.
- **Gotcha**: the rebuild path does NOT regenerate `palimpsest.full_text` — it's filled only by `_fill_palimpsest_full_text`. New chat rows need that step re-run, or wire it into the rebuild.

### B. Remaining jobs (mostly blocked on user input or are UI/new-table — ASK first)
- **#4 rest** = coverage gap above.
- **#6 finance** child table + 1-button sync — NEW TABLE (ask) + finance-dashboard data location.
- **#7 tweet screenshots** — Codex added capture + 1 proof shot; historical backfill NOT run; replies/comments need source audit (twit.db has `comments`=6,559 / `comment_versions.text`).
- **#8 local media/URL system** (no bloat) — backend, design needed.
- **#10 handwritten notes + OCR** — needs note-image folder (user's "saffron notes") + OCR tool; `notes` table already has OCR columns, 0 rows.
- **#11 annotator** — OpenRouter/DeepSeek; needs the **user's API key** (entered in-app, not by agent); `token_bank` table proposed only (schema in chat) — ASK before adding.
- **#12 rename "sources" kanban tab** — UI, ask.
- **#13 Milvus RAG** / **#14 Ollama embeddings (snowflake-arctic-embed, AFTER annotation)** — installs, ask.
- **#15 speaker diarization** — Codex made whisper sidecars for 13 meetings + minimal UI (Speaker 1/2); do NOT add speaker/person tables.
- **#16 On-This-Day extra cards** (only 3 card types now; user wants finance + more) — UI, ask; needs #6 first for finance card.
- **#17 rest** — harden `start.sh` (managed start, log files); Codex owns start.sh/Tailscale/Metabase.

---

## 3. Hard rules (user, repeated)
- No UI changes without approval. No new tables/columns without approval. No sub-operation tables, no speaker tables, no "views everywhere" clutter.
- Three lanes: **metadata / annotation / label** (annotation supports system + human; title cleanup writes `proposed_title/label/summary/confidence/reason` into `annotation_json` first — never overwrite `title`/`label` blindly).
- Everything snaps onto the palimpsest spine at **timestamp level**. AI is only for annotation/extraction/transformation — **no math, no model replacing a function; pure Python logic**.
- Big text OK if it's the actual user data and clearly named. Raw JSON stays as provenance, never the main user-facing text.
- **Do not say "done" unless verified in live DB or exact source files. Report exact row counts + sample IDs.**

---

## 4. Untracked artifacts NOT committed (large; gitignore or archive)
`.restore-run-2026*/` (~329 MB sqlite backups), `palimpsest/meeting-extractor/models/ggml-small.en-tdrz.bin` (465 MB diarization model), `palimpsest/meeting-extractor/urgent_transcripts/` (19 MB), `agent-ops/plugins/` (4.7 MB).
