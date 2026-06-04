# Suite — content & button checklist (single control file)

One place to track every UI surface, every button, and the shared content. Use the
checkboxes while testing. Legend: **✅ works** · **🟡 stub** (UI works, backend action not
wired) · **🔒 gated** (held until lane is live / `.47` human-gated) · **❌ disabled/not built**.

Ports: Switchboard UI **8787** · Palimpsest UI **8788** · Read API + Status **8790**.

---

## Common across all UIs (control from here)
- Palette: black bg · **green** = live/primary · **yellow** = partial/held.
- State pills: `Live` (green) · `Partial`/`Hold`/`dummy` (yellow).
- Nav = `st.segmented_control` (persists across reruns — never `st.tabs`).
- Each tool/section opens with a plain **"What this is:"** sentence + real counts.
- Data source of truth = read API on 8790 (`/api/...`); fall back to local evidence JSON.
- Actions that mutate/pull are gated by the data-gate lane until the backend lane is live.

---

## Switchboard UI (8787) — 4 views
Data: `switchboard/switchboard/evidence/project-tree-projection.json` + `brick-registry.json`.

**Home**
- [ ] 🧱 Bric Board (top-right) → Bric Board view ✅
- [ ] Open → (per company card) → Company view ✅
- [ ] ＋ Add company → popover → Add ✅ (UI-only, not persisted to backend)

**Company**
- [ ] ← Home ✅
- [ ] Open → (per project card) → Project view ✅
- [ ] ＋ Add project → popover → Add ✅ (UI-only)

**Project**
- [ ] ← Back ✅
- [ ] ⟳ Sync project 🟡🔒 (held until Git backbone lane live)
- [ ] ⤓ Pull 🟡🔒 (local pull held; GitHub push gated; `.47` untouched)
- [ ] 📝 note popovers (Sync/Pull) ✅

**Bric Board**
- [ ] ← Home ✅
- [ ] Family filter (selectbox) ✅
- [ ] Bricks table (live, 32 rows) ✅

---

## Palimpsest UI (8788) — 4 views
Data: read API `/api/palimpsest/*` + `sysdocs/documentation` evidence (meetings dated; other streams count-only).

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
      `/api/switchboard/{companies,bric-board}`,
      `/api/palimpsest/{streams,activities,calendar,source-refs,tool/<id>}` ✅

---

## Open items (see goals + gap-audit docs)
- 🟡/🔒 actions need backend lanes live (Sync/Pull/Scrape/AI-chat pulls).
- Palimpsest calendar/timeline are meeting-only until the backend dates X/AI/timeline rows.
- Old task ledger + old data not yet imported into the sqlite.
