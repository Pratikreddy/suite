# HANDOFF — Switchboard HTML rewrite (2026-06-19)

Dense status note for the next agent (GPT). Read top to bottom. Everything below
reflects the actual repo state at handoff, not intentions.

---

## 1. What the user asked for (this session)

1. Start a new branch in `suite`. ✅
2. Redo the Switchboard UI — "it sucks", wants very simple changes. ✅
3. Make it **plain HTML** because it's "just a viewer" — kill Streamlit. ✅
4. Restore the **ability to add companies and projects** (was fully gone). ✅ (now persisted)
5. **Commit to the main branch.** ⚠️ BLOCKED — see §5.
6. Make it **live**. ❌ NOT DONE — see §4 / §6.
7. "Remove the streamlit bullshit … nothing uses streamlit now?" — code paths removed;
   stray bits remain, see §6.4.

---

## 2. What is DONE and COMMITTED

- **Commit `c5427ab` on branch `suite`** (local only — NOT pushed):
  "Switchboard: replace Streamlit viewer with HTML, restore add company/project".
- New Switchboard UI is a **self-contained HTML page served by the read-api**:
  - URL: **`http://127.0.0.1:8790/switchboard`** (port = `suite-data-gate.json` → `ports.read_api`).
  - Old task-ledger detail page moved to **`/switchboard/ledger`**.
  - Fully client-rendered: fetches `/api/switchboard/companies` and
    `/api/switchboard/task-ledger` same-origin (no CORS, no extra process).
  - Hash routing: `#/` home grid, `#/c/<companyId>` company, `#/c/<companyId>/p/<projectId>` project.
  - Per-scope task ledger filtering ported 1:1 from the old Streamlit `_ledger_rows_for`.
- **Add company / add project — now PERSISTED** (old Streamlit version was session-only):
  - `POST /api/switchboard/company/add`  body `{name, tier?}`  (tier ∈ none|primary|secondary)
  - `POST /api/switchboard/project/add`  body `{company_id, name}`
  - Both append to **`switchboard/switchboard/evidence/project-tree-projection.json`**
    (`PROJECT_TREE_PATH`). Validate name, slugify ids (`company:<slug>`,
    `project:<co>:<proj>`), reject dupes (409) and empty names (400).

### Files changed in `c5427ab`
- `runtime/services/suite_read_api.py`
  - Added const `SWITCHBOARD_VIEWER_HTML` + `switchboard_page_html()`.
  - Added helpers `_switchboard_slug`, `_load_project_tree`, `_save_project_tree`,
    `switchboard_add_company`, `switchboard_add_project`.
  - Dispatched the two POST paths at the top of `action_post_payload(...)`.
  - `_route_get`: `/switchboard` → new viewer; `/switchboard/ledger` → old explain page.
  - Removed dead `_switchboard_file_purpose` branches for `app.py` / `config.toml`.
- `start.sh` — removed the `streamlit switchboard-ui` service **everywhere**
  (`SERVICES`, `service_port`, `service_url`, `pid_matches_service`, `preflight_start`,
  `start_service`, `wait_for_all`, `start_tailscale_serve`, `cmd_start/stop/status/tail`,
  `foreground`, dropped `SWITCHBOARD_PY`/`SWITCHBOARD_PORT`). `SERVICES` is now
  `(read-api palimpsest-ui portchecker)`. Prints the `/switchboard` URL under read-api.
- Deleted `switchboard/ui/app.py` and `switchboard/ui/.streamlit/config.toml`
  (and removed the now-empty `switchboard/ui/` dir).

### Verified (before commit)
- `python -m py_compile suite_read_api.py` OK; `bash -n start.sh` OK.
- Booted a throwaway read-api (ports 8799 then 8796): `/switchboard` serves HTML;
  companies load (excelcare, P, PESU, ZAPP); `company/add` → 200, dup → 409,
  `project/add` → 200 (nested + `project_count` bumped), empty name → 400; new rows
  persisted to the projection. **Test data was restored/removed** — projection is back
  to the original 4 companies. Screenshots confirmed home grid, PESU drilldown,
  Add-company modal.

---

## 3. NOT in the commit (deliberately)

- **`runtime/services/suite_db.py`** has an uncommitted change: adds a
  `char(N)` → `chr(N)` SQLite→Postgres dialect translation (`_CHAR_FN_RE`).
  **This was NOT authored in this session** — it appeared in the working tree.
  Left **unstaged** on `suite`. Decide whether it's wanted before committing.

---

## 4. Is it LIVE? — NO

- The read-api process serving port **8790** is still running the **OLD** code
  (it was up before this work; PID observed = 228). The new `/switchboard` will not
  appear until that service is restarted.
- **To make it live:** `cd /Users/p/Desktop/suite && ./start.sh reload`
  (or stop/start the read-api). Then open `http://127.0.0.1:8790/switchboard`.

---

## 5. The `main` branch problem (BLOCKER for "commit/merge to main")

- `main` and `suite` have **UNRELATED git histories** — no common ancestor.
  `git merge` refuses ("refusing to merge unrelated histories").
- `suite` = the real project (69 commits incl. this switchboard work).
- `origin/main` = 5 stale commits, all 2026-05-31 ("GPT Pro complaint context",
  "suite approval handoffs", "Private suite package for GPT Pro", etc.).
- The user wants main to be the live/good state. Realistic options:
  1. **Force `main` = `suite`** then **force-push** (recommended). Clean result:
     `git branch -f main suite && git push -f origin main`. **Discards** the 5 old
     main commits — destructive + public, so it needs explicit user OK (was asked,
     the confirmation question was interrupted/rejected — STILL OPEN).
  2. `git merge --allow-unrelated-histories` — combines two separate trees →
     widespread conflicts across nearly every file. Messy; not recommended.
- A local `main` branch was created (tracking `origin/main`) during investigation;
  current checked-out branch is back to **`suite`**, working tree intact.

---

## 6. LEFT TO DO (action list)

1. **Decide & update `main`** per §5 (needs user OK for the force-push).
2. **Make it live:** `./start.sh reload` so port 8790 serves the new `/switchboard`.
3. **Push:** `c5427ab` is local only. Push `suite` (and/or `main`) to `origin`.
4. **`suite_db.py`:** decide whether to commit the `char()`→`chr()` change (§3).
5. **Streamlit leftovers (the "bullshit"):**
   - No code path uses Streamlit anymore (app + service deleted).
   - The venv still has it installed: `runtime/venv/.../site-packages/streamlit` (1.58.0).
     Nothing imports it; uninstall is optional/cosmetic.
   - Remaining "streamlit" string hits are only historical docs/logs
     (`agent-ops/*`, `documentation/*`, `.jsonl` ledgers) — harmless, not code.
6. **launch.json (preview tool config) — NOTE: this file is OUTSIDE the suite repo**,
   at `/Users/p/Users/p/.claude/launch.json`. Its stale `switchboard-ui` entry
   (pointed at the deleted Streamlit app) was repointed to the read-api on port
   **8796** with `path:/switchboard` for local preview testing. Real usage is the
   read-api on 8790. Not part of any suite commit.

---

## 7. Key facts / reference

- Suite root: `/Users/p/Desktop/suite`  · venv python: `runtime/venv/bin/python`
- Ports (`suite-data-gate.json` → `ports`): read_api **8790**, palimpsest_ui 8788,
  switchboard_ui 8787 (now UNUSED — kept in gate, harmless).
- Data gate rule `rules.ui_mutations_allowed = false`. The new add endpoints
  **intentionally bypass this gate** (write to disk) per the user's explicit decision
  to persist adds. If the gate must be honored, add a check or flip the flag.
- Read endpoints already existed: `/api/switchboard/companies` (serves
  `PROJECT_TREE_PATH` JSON), `/api/switchboard/task-ledger`.
- Projection company schema (what the viewer expects per company): `company_id`,
  `name`, `favorite_tier`, `status`, `server_refs[]{server_id,display_label,vpn_required}`,
  `projects[]{project_id,name,source_kind,service_ids}`,
  `service_only_refs[]{project_id,name,source_kind,service_id}`.
- CORS headers + `do_OPTIONS` already present on the read-api handler.
