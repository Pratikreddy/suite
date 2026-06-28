# Suite UI state lock-in — 2026-06-17

Visual + structural reference for the three UIs at the time of this commit, so an
agent (GPT/Codex/etc.) cannot silently change them without an obvious diff against
this baseline. If a future change does not match this, it was not requested.

## Palimpsest UI — `palimpsest/html/palimpsest_fast.html` (port 8788)
- Left nav: On This Day · Tools · Sources · Newspaper. Streams panel: Meetings, X posts,
  AI chats, Palimpsest LOC (live counts).
- **Tools** page slots: AI Chat Sync · Meeting Extractor · X Scraper · **Notes** · **Media**
  · Switchboard Sync · Agent Ops. Each is a one-button action with a live action-status
  table (auto-polling `setInterval(pollActionsOnce, 3000)`, progress bar + terminal result).
- **Sources** page: a LIVE kanban whose cards are real captured events; lanes =
  `🆕 New · last 7 days` / `✍️ Annotated` / `○ Needs annotation`. Stream metrics show
  `+N new (7d)` (new-appended-vs-total).
- Dates render as `16 Jun 2026, 6:43 am` (clean, unambiguous) everywhere.

## Switchboard — `runtime/services/suite_read_api.py` `/switchboard` (port 8790)
- Title "Switchboard Task Ledger". **Companies** grid (excelcare, P, PESU, ZAPP) →
  click a company → projects → click a project → its task rows.
- Read-only task-clicker only. No git Sync/Pull actions, no System Projects panel.
- Backed by `GET /api/switchboard/companies` and `GET /api/switchboard/task-ledger`
  from live Postgres. Task ledger cards are collapsed by default (no force-open).

## Read API status — `GET /` (port 8790)
- Data-first "Suite Data" page: hero metrics, a clean "Your data" table (spine + satellites
  with row-share bars), compact Services, with code-line/tool-control detail collapsed.
- No hardcoded/inverted dependency column.

## Data model lock (DBeaver-visible)
- 1 mother/control table: `suite_data_registry`.
- 1 father timeline spine: `palimpsest`.
- 12 typed child tables: `aichats`, `x`, `meetings`, `switchboard`, `agentops`,
  `maps`, `charts`, `articles`, `youtube`, `notes`, `media`, `communications`.
- Historical live shape at this lock-in date: 14 product tables, 522 product
  columns, 208 registry rows, 6,271 Palimpsest rows, 269,311 AI Chat typed
  rows. Current 2026-06-28 shape is documented in
  `documentation/2026-06-21-suite-current-data-system.md` and includes 15
  product tables / 13 child tables after `finances` joined the typed child set.
- All child tables are `palimpsest_id` indexed, row-type/source-lane ready, and
  one-to-many capable. `aichats` is the first detailed typed mirror; the other
  11 child tables are typed-ready and await explicit table-scoped syncs.
- Live engine is Postgres via `runtime/suite-db.json`; SQLite is rollback/local
  fallback only.
