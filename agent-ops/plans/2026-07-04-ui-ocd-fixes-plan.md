# UI OCD fixes — current state + fix plan (2026-07-04)

Owner: Claude (this session). Written BEFORE implementation so any agent can
carry on at full fidelity. CEO has OCD; visual inconsistency and wasted space
are P0 here. Proof loop: headless screenshots via
`agent-ops/onetime/ui_shot.py` (transient chromium, one PNG per run) into
`agent-ops/proof/2026-07-04-ui-ocd-fixes/` — `before-*.png` already captured.

## Scope guardrails

- UI file: `frontend/suite.html` (single-file app, served at
  `http://localhost:8790/palimpsest-fast` by `backend/api/read_api.py`).
- Backend: ONLY the gmail body-pull endpoint addition in `read_api.py` (item F).
- DO NOT touch anything in the X lane (`backend/children/x/**`) — CEO hard
  line, standalone rebuild lives in `agent-ops/onetime/`.
- `backend/` already has uncommitted changes from other sessions (annotation.py,
  registry.py, sync manager, tests…). Do not revert or "clean up" those.

## A. Tools submenu buttons don't match main sidebar badges

State: main sidebar nav buttons (`.nav button`, line ~34) are 36px tall,
compact. The Tools page left rail (`.split [data-tool]`, line ~149) is
`min-height:48px`, icon column 32px, icon font 20px, label 15px — visibly a
different control language on screen (see `before-tools-aichat.png`).
Line ~61 has a second variant with `min-height:38px`.

Fix: unify to the sidebar's language: min-height 36px, grid icon col 24px,
icon font 16px, label 13.5px, padding 0 10px, gap 8px. Keep the collapsed
(`tools-collapsed`) 30px variant as is. Both CSS blocks (lines ~61 and ~149)
must agree.

## B. AI chats: thread list vs reader height mismatch (dead space)

State: `.layout.ai-chat-layout .ai-thread-list{max-height:68vh}` (line ~157).
When the reader (right, `#aiThreadReader`) is taller than 68vh, the list box
ends early → dead space under it. Reverse when no thread selected.

Fix: give the two columns one shared working height:
`.layout.ai-chat-layout{height:calc(100vh - 215px)}` (topbar+title+ticker
offset), both children `height:100%; overflow:auto; min-height:0`. List
scrolls internally; reader scrolls internally. Verify with a thread selected
AND with none selected. Mobile (`max-width:900px`) keeps stacked layout —
scope the height rule to >900px.

## C. Media table: vertical meta sprawl + pull all screenshots at once

State: `mediaCard()` (line ~2394) renders title / summary / `.row-meta` with
3 spans (type, lane, bytes) that wrap to their own lines / tags line.
Cards show 4-6 vertical text rows each (see `before-tools-media.png`).
Fetch is `limit=120` of 282 rows; no lane filter. Stats strip hardcodes
"media_library / source lane". Lane values confirmed in data:
`screenshots` and `media_library` (CEO asked: yes, screenshots lane id is
`screenshots`).

Fix:
1. One compact meta line per card: `type · WxH (if known) · KB · lane`,
   single `.row-meta` span row, nowrap + ellipsis.
2. `title="…"` attr on card title (native hover tooltip for full name).
3. Lane filter chips above grid: All · screenshots · media_library — client
   side filter, fetch `limit=500` (covers all 282), chip counts shown.
4. Stats strip shows real per-lane counts instead of hardcoded lane name.

## D. "palimpsest father" wording → "father"

State: badges/srctags across every tool say `source: … → palimpsest father`
(≥8 template strings) and `source: palimpsest father`.
Fix: single normalizer applied at render (`fatherize(label)` replacing
`palimpsest father` → `father`), plus update the literal template strings in
suite.html. KV labels already say "Father" — leave those.

## E. AI thread cards: stacked facts + truncated titles with no recourse

State: `.ai-thread-fact` chips can wrap; titles clamp at 2 lines with no way
to read the full title (CEO example: "The screenshots are alwa…").
Fix: `title` attr on `.ai-thread-title` (hover shows full), keep chips on one
nowrap row with ellipsis, model chip sits inline next to source chip.

## F. Gmail viewer: no body, attachments buried, no fresh pull

State (see `before-tools-gmail.png`): 6,469 rows, 0 body samples, 52 with
attachments. `gmailTabBody()` line ~984 shows "Body text was not pulled…".
Why: gmail child sync stored metadata/snippet only. BUT
`backend/children/google/gmail_pull.py` already implements
`fetch_compact_message(token, msg_id, include_body_text=True)` with
`format=full` + `body_text_from_part()` + attachments list. There is no HTTP
endpoint exposing it; read_api has only `/api/gmail/tags` (line ~8971).

Fix:
1. read_api: add `POST /api/gmail/pull-body` {gmail_message_id} → loads token
   the same way gmail_pull does, calls fetch_compact_message, persists
   body_text_sample + attachments into the gmail child row metadata_json,
   returns the row payload.
2. UI: "Pull body" button on the Body tab when empty; on success re-render.
   Attachment count chip moves into the list row meta (already there) and
   detail hero (already in kv grid) — verify attachments tab renders the
   pulled list.
3. "Fresh pull" button in Gmail header = re-run list+message pull for the
   newest N (calls existing pull path; if no endpoint, wire to gmail_pull via
   a small POST /api/gmail/refresh with limit param).

## Verification loop (repeat per item)

1. Edit suite.html (or read_api.py for F).
2. `agent-ops/onetime/ui_shot.py "http://localhost:8790/palimpsest-fast?page=tools&tool=<tool>" after-<item>.png --wait 3`
3. Compare against before-*.png; check no other panel regressed (spot-check
   today page + one other tool).
4. read_api.py changes need a server restart — check how it's run
   (`lsof` shows PID; `Suite Control.command` / start.sh manage services).
   Coordinate: restart only 8790, verify /palimpsest-fast + /api/data/table
   respond after.

## Status ledger (update as you go)

- [x] before-* screenshots captured (sidebar-today, tools-aichat, tools-media, tools-gmail)
- [x] A tools submenu sizing — DONE, proof after-tools-aichat.png (36px, matches sidebar)
- [x] B aichat dead space — DONE, proof after-aichat-selected.png (shared 100vh-215px working height, both columns scroll internally)
- [x] C media compact meta + lane chips — DONE, proof after-tools-media.png (All 282 · media_library 24 · pratikr_proof 8 · screenshots 250; one-line meta; align-content:start kills card-internal dead space)
- [x] D father wording — DONE. Gotcha for future agents: a blanket perl replace also rewrote the regex inside fatherize() making it a no-op; fixed with split-string RegExp. Backend PRODUCT_SOURCE_LABEL also changed to "source: father" in read_api.py. DOM-verified: all badges now "source: father".
- [x] E thread card title hover + model-name chip (shows e.g. gpt-5.5 when single model) — DONE
- [x] F1 POST /api/gmail/pull-body — DONE, e2e tested: real message pulled, body_chars=13373, persisted to metadata_json.gmail (shape matches gmailPacket())
- [x] F2 Pull-body button in Body tab — DONE, proof after-tools-gmail.png ("1 Body samples" is the e2e test row)
- [x] F3 POST /api/gmail/refresh (newest-50) + "⇣ Fresh pull" header button — DONE (route verified; full pull exercised via pull-body path)

read-api restarted via `./start.sh restart read-api` (new PID 92399), health + palimpsest-fast verified 200.

## Parallel background context (do not disturb)

- X media download running: `agent-ops/onetime/x_media_download.py` (bg task)
- RAG ingest running: `agent-ops/rag/ingest_text.py` (bg task)
- X recapture COMPLETE: 1537/1540, campaign 2026-07-04-lite
