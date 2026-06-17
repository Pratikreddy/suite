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

## Switchboard UI — `switchboard/ui/app.py` (port 8787)
- Title "Switchboard Task Ledger". **Companies** grid (excelcare, P, PESU, ZAPP) →
  click a company → projects → click a project → its task rows.
- Read-only task-clicker only. No git Sync/Pull actions, no System Projects panel.
- Backed by `GET /api/switchboard/companies` (200, 4 companies) with on-disk projection
  fallback. Task ledger cards are collapsed by default (no force-open).

## Read API status — `GET /` (port 8790)
- Data-first "Suite Data" page: hero metrics, a clean "Your data" table (spine + satellites
  with row-share bars), compact Services, with code-line/tool-control detail collapsed.
- No hardcoded/inverted dependency column.

## Data model lock (DBeaver-visible)
- 1 spine `palimpsest` + 13 satellites: x, meetings, switchboard, agentops, maps, charts,
  aichats, articles, youtube, notes, media, timeline, readiness.
- 3 readable views: v_palimpsest_join_map, v_notes_readable, v_media_readable.
- Spine is materialization-only (gate in suite-data-gate.json); append/upsert, structural
  reset only on genuine schema drift; all temporal fields strict UTC ISO-8601.
