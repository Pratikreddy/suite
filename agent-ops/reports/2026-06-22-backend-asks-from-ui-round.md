# Backend asks surfaced during the UI round (2026-06-22)

UI agent is UI-only. These are the backend items the work depends on. Each has the data
already present — they're mostly "expose it" + "organize the code", not new collection.

## 1. Chat-thread reader endpoints (for the AI chats tool viewer)
User wants: in Tools → AI chats, list the recent-pull thread ids; click one → a scrolling
chat reader (user message / assistant response), like the meeting extractor's right pane.
- **Data is ready:** `aichats` has 163,080 `row_type='message'` rows; **94,314 have real
  `content_text`** with `role`, `model`, and ordering via `source_row_number`.
- **Blocker:** `/api/data/table` only paginates (limit/offset) — no filter — so the UI can't
  fetch one thread's turns. Need:
  - `GET /api/palimpsest/aichat/recent-threads?limit=N` → recent chat rows (source_chat_id, title, date, source_lane_id, turn_count).
  - `GET /api/palimpsest/thread/{source_chat_id}` → ordered turns `[{role, content_text, model, ts}]`.
- The moment these exist, the UI builds the reader exactly like `selectMeeting`/meeting detail.

## 2. Per-table registry endpoint (Suite "Lanes" section)
Suite per-table now shows Common vs Table-specific columns live. The **Lanes · ingestion →
consumption** section is stubbed because the data isn't exposed. Need:
- `GET /api/registry?table={name}` → from `suite_data_registry`, per child table:
  - each **ingestion lane** (aichats has 4: codex_local / claude_local / chatgpt_web / claude_web),
    its **storage structure**, and **whether it's a simple adapter or a full tool** (see #4),
  - **consumption lanes**, and the **mother-table relations** for that table.
- Then the Suite lanes section fills in automatically.

## 3. All-ports uptime in /api/status
Suite uptime strip renders whatever `services` `/api/status` returns (currently 3). Add the
remaining real ports so all 5 show: **Postgres 5433, Matrix (port TBD), Metabase 3030** —
plus the singular UI 8788 + API 8790 already there. UI shows them with zero change.

## 4. Backend code organization — singular files, same-type together (user's core complaint)
"X pull hits a specific X-extractor tool/file; aichats is NOT under one tool/file like X is."
The user wants the **adapter-vs-tool distinction recorded** and the code organized so each
tool/adapter sits with its sibling code:
- **Full tool** lanes (e.g. X extractor for the `x` table) → one cohesive module/folder.
- **Adapter** lanes (e.g. the 4 aichats sources behind `assistant_usage_index`) → grouped as adapters.
- Record `mechanism: tool|adapter` per lane in `suite_data_registry` so #2 can surface it.
- The backend is currently NOT singular-file/neat — this is the cleanup the user is calling out.

## 5. Archive/remove old UI bloat
Now that the UI is a **single HTML file** (`palimpsest/html/palimpsest_fast.html`), the old UI
stack is dead weight:
- Remove **Streamlit** (and any Streamlit-only deps) from `runtime/venv`.
- Archive/remove old UI files + the `.streamlit/` config under `palimpsest/ui/`.
- Audit for any other "old UI" bloat and archive it.
- Goal: nothing but the one HTML UI + the read API serving it.

## Done this round (UI, for context)
Suite → tool-menu (left rail + per-table detail), Common/Table-specific column split, removed the
Suite row-viewer (viewing data is the Tools page's job), Suite moved above Sources/Newspaper,
collapsed brand no longer pokes the emoji out, switchboard embedded as-is.
