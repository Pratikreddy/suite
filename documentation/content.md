# Suite — content & button checklist (single control file)

One place to track every UI surface, every button, and the shared content. Use the
checkboxes while testing. Legend: **✅ works** · **🟡 stub** (UI works, backend action not
wired) · **🔒 gated** (held until lane is live / `.47` human-gated) · **❌ disabled/not built**.

Ports: Switchboard **8790/switchboard** · Palimpsest UI **8788** · Read API + Status **8790**.

---

## Common across all UIs (control from here)
- Palette: black bg · **green** = live/primary · **yellow** = partial/held.
- State pills: `Live` (green) · `Partial`/`Hold`/`dummy` (yellow).
- Nav = `st.segmented_control` (persists across reruns — never `st.tabs`).
- Each tool/section opens with a plain **"What this is:"** sentence + real counts.
- Data source of truth = read API on 8790 (`/api/...`); fall back to local evidence JSON.
- Actions that mutate/pull are gated by the data-gate lane until the backend lane is live.
- Switchboard Add company/project writes only
  `switchboard/switchboard/evidence/project-tree-projection.json`; it does not
  write Postgres product tables.

---

## Switchboard (8790/switchboard) — read API page
Data: `/api/switchboard/companies` + `/api/switchboard/task-ledger` from live Postgres.

**Home**
- [ ] Open → (per company card) → Company view ✅
- [ ] ＋ Add company → popover → Add ✅ (writes project-tree projection JSON only)

**Company**
- [ ] ← Home ✅
- [ ] Open → (per project card) → Project view ✅
- [ ] ＋ Add project → popover → Add ✅ (writes project-tree projection JSON only)

**Project**
- [ ] ← Back ✅
- [ ] ⟳ Sync project 🟡🔒 (held until Git backbone lane live)
- [ ] ⤓ Pull 🟡🔒 (local pull held; GitHub push gated; `.47` untouched)
- [ ] 📝 note popovers (Sync/Pull) ✅

**Task Ledger**
- [ ] Task ledger cards from `/api/switchboard/task-ledger` ✅
- [ ] Detail page `/switchboard/ledger` ✅

---

## Palimpsest UI (8788) — 4 views
Data: read API `/api/palimpsest/*` + `documentation` evidence (meetings dated; other streams count-only).

**Nav (segmented):** Sources · On This Day · Calendar · Tools ✅

**Sources** — source inventory table (streams + counts + transfer status) ✅ (read-only)

**On This Day**
- [ ] Grain segmented: Day / Month / Year / Custom ✅
- [ ] Date picker / month / year / range selectors ✅
- [ ] Featured card + event list ✅ (meetings only until spine is dated)

**Calendar**
- [ ] ◀ / ▶ month nav ✅
- [ ] Day cells (click → day detail) ✅
- [ ] Per-day count (green ≥2 / yellow 1) ✅ (meetings only)

**Tools** — icon strip (hover = name): 🎬 𝕏 🔀 🛠️ 💬 ✅
- Meeting Extractor
  - [ ] 🔍 Scan Desktop for recordings ✅ **now real — lists ~/Desktop .mov/.mp4/.mkv/.m4v**
  - [ ] ➕ Add path 🟡 (queues; backend not wired)
  - [ ] ~~🎥 Record~~ **REMOVED** (no record capability)
  - [ ] Library (extracted, 8) ✅
- X Scraper
  - [ ] ⤓ Scrape / sync X 🟡🔒 · shows real counts (7,574 posts / 1,239 reservoir) ✅
- Switchboard Sync
  - [ ] 🔀 Sync Switchboard 🟡🔒 · counts (4 ws / 14 proj / 18 svc / 96 done) ✅
- Agent Ops Sync
  - [ ] 🛠️ Sync Agent Ops ❌ disabled (system not built)
- AI Chat Sync
  - [ ] 1 · Local pull 🟡
  - [ ] 2 · .47 pull 🔒 (human-gated)
  - [ ] ➕ Add export root 🟡

---

## Read API / Status (8790) — read-only
- [ ] `/` Suite Status page: service rows + uptime + per-app lane counts ✅
- [ ] Endpoints: `/api/health /status /lanes /node /suite-data-gate`,
      `/api/data/{tables,table}`,
      `/api/switchboard/{companies,task-ledger}`,
      `/api/search/newspaper`,
      `/api/palimpsest/{streams,activities,calendar,source-refs,tool/<id>,observability}` ✅

---

## Open items (see goals + gap-audit docs)
- 🟡/🔒 actions need backend lanes live (Sync/Pull/Scrape/AI-chat pulls).
- Palimpsest calendar/timeline are meeting-only until the backend dates X/AI/timeline rows.
- Non-AI child tables are typed-ready but not detailed-synced.
