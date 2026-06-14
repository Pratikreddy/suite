# Palimpsest UI — backend notes / gaps (TASK FOR CODEX)

Generated: 2026-06-03 IST · Author: UI agent (Claude).
UI: `palimpsest/html/palimpsest_fast.html` (single-file HTML fast UI, black/green/yellow). Served by `runtime/services/suite_palimpsest_fast_server.py`.

## #1 — THE BIG ONE: the spine only has meetings dated

Pratik's complaint: "palimpsest UI is literally only showing meeting recordings."

**Why this happens (verified):** of everything Palimpsest tracks, the only stream with
**per-item dates materialized** is meetings (8 records in
`2026-06-01-suite-v1-meeting-library-full-sweep.json`). Every other stream is present
in `2026-06-01-suite-v1-local-source-ref-index.json` only as a **count** — the raw rows
are HELD ("row-level raw payload not committed"), so there are **no dates** to place on a
calendar/timeline. The UI cannot invent dates.

Real counts the UI now surfaces (plain language):

| Stream | Plain name | Count | Dated? |
| --- | --- | --- | --- |
| `x-archive` | Posts (X / Twitter) | **7,574** | no — rows held |
| `personal-reservoir` | Reservoir notes | 1,239 | no |
| `timeline-records` | Timeline rows | 5 | no |
| `rag-source-manifest` | RAG sources | 12 | n/a |
| meeting library | Meetings | 8 | **yes** |
| (ai-conversation) | AI chats | not in this index | n/a |

**What Codex must do to fill the spine:** materialize a dated, redacted row per item for
each stream into the timeline spine — minimally `{date, stream, short_title}` (no raw
text needed; keep bodies private). Priority: X posts (7,574) and AI chats, then
timeline-records (5) and reservoir (1,239). The UI already models multi-stream activity
and will place them on the calendar + "on this day" automatically once dated
rows exist. AI-chat counts aren't even in the local source-ref index yet — add an
ai-conversation ref with counts.

## #2 — Tool data must read as plain English
Done in UI: each tool now says "What this is:" in plain words + real counts (e.g. X
Scraper shows 7,574 posts / 1,239 reservoir notes, not "reservoir jsonl rows"). If you
expose real endpoints, keep these plain labels.

## #3 — Dummy actions (backend not callable from UI)
Scan Desktop, Record, add-path, X scrape, Switchboard sync, AI-chat local/.47/web pulls
are placeholders. You said the backends exist — expose a callable interface. AI-chat flow
order is local → `.47` (gated) → web export folder root. `.47` is never touched by the UI.

## #4 — Agent Ops Sync: not built (placeholder, disabled).

## #5 — Evidence location
Dated data lives under `documentation/`. Move to a stable palimpsest evidence path
(like `switchboard/switchboard/evidence/`) so the UI doesn't depend on dated filenames.

## Switchboard contract (acknowledged, already compliant)
Per Codex's message: Switchboard UI (`switchboard/ui/app.py`) reads
`switchboard/switchboard/evidence/project-tree-projection.json` for companies/projects/
task history and `brick-registry.json` for Bric Board only. It does **not** read
`dashboard/src/data` anymore. Sync/Pull stay dummy; local pull/import allowed as review
metadata; GitHub push gated; `.47` / old pull-bundle untouched. UI agent only changed the
icons this round (Switchboard 🔀, Bric Board 🧱).
