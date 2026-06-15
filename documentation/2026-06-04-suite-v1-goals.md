# Suite v1 — master goals (end-to-end "across the line")

Generated: 2026-06-04 IST. Owner tags: [UI]=Claude/UI · [BE]=Codex/backend.
Rule: nothing loose, no debris, all UIs work every button, all data, no gaps,
old ledger pulled in. Move-don't-delete. `.47`/GitHub-push stay gated.

## A. Structure & stack — DONE
- [x] Clean root: only `start.sh runtime/services/suite_read_api.py suite-data-gate.json` plus docs under `documentation/` + folders
      `switchboard/ palimpsest/ sysdocs/ runtime/ logs/ archive/`.
- [x] Debris archived (old `dashboard`, `suite-v1-build`, loose venv, `agent-ops`) under `archive/`.
- [x] One venv at `runtime/venv`; sqlite at `runtime/suite-v1.5.sqlite3`; pids in `runtime/pids`.
- [x] Single read API on **8790** serving the **Suite Status** page with per-service uptime
      (the old "JSON at 8790" + extra suite-ui port are gone).
- [x] `start.sh start|stop|reload|status` runs 3 services: read-api(8790), switchboard-ui(8787),
      palimpsest-ui(8788).
- [x] Switchboard icons 🔀 / 🧱; reads `project-tree-projection.json` + `brick-registry.json` only.

## B. Make every UI fully end-to-end (no gaps) — TODO
- [ ] [UI] Both UIs read from the **read API (8790)**, not files directly — one data contract.
- [ ] [UI] Switchboard: every button proven — Add company/project persists, Open/Back nav,
      Bric Board filter, Sync/Pull (stay dummy until BE runner exists).
- [ ] [UI] Palimpsest: finish the **Sources view** (non-dated streams visible, not buried);
      every tool button; calendar/on-this-day stop being meeting-only once spine is dated.
- [ ] [UI] No empty lanes: where data is count-only, show the count + state, never blank.

## C. Data materialization (the real blocker) — TODO [BE]
- [ ] Materialize the 17 missing projections (see `2026-06-03-suite-v1-backend-gap-audit.md` §B)
      so every lane has UI-readable JSON, not just contracts.
- [ ] **Date the Palimpsest spine**: emit `{date, stream, short_title}` rows for X posts (7,574),
      AI chats, timeline rows (5), reservoir (1,239) → calendar/timeline fill in.
- [ ] **Pull in the OLD task ledger + old data**: import old Switchboard task ledger (115
      timestamps / 1,416 md rows) and Agent-Ops ledger into `runtime/suite-v1.5.sqlite3`,
      expose via read API, show in Switchboard "task ledger" + Palimpsest timeline.
- [ ] Old completed tasks (96 SB / 250 AO) + old brics: apply approval-backfill policy (§E) first.

## D. Backend serving & wiring — TODO [BE]
- [ ] Read API endpoints per UI need (companies, bric-board, palimpsest streams/activities/
      calendar/tool) — shapes specced in gap-audit §I.
- [ ] Map the 93 old API routes → new walls (kept/merged/dropped) so parity is provable.
- [ ] Sync/Pull: real local runner (gated); GitHub push stays gated; `.47` untouched.

## E. Definitions & close-out
- [ ] Define each sub-suite's items (per-app feature registry) cleanly in one place.
- [ ] Freshness on every API response (data-gate already provides it).
- [ ] Commit the reorg once verified (not yet committed — uncommitted on disk).
- [ ] Final sweep: confirm `archive/` holds only relics; no second ports; no stray venvs.
