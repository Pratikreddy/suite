# Suite v1 Backend Review — WORKBENCH NOTES (Claude)

> **This is the reviewer's scratch/evidence file. NOT product code. NOT the deliverable.**
> Deliverable = `suite-v1-build/documentation/2026-06-01-0906-suite-v1-backend-review-claude.md`
> Reviewer: Claude (Opus 4.8) · Role: backend reviewer/planner, **not builder** · First pass · 2026-06-01 0906 IST

---

## 0. BOUNDARY BLOCKS (read before anything — same-named folders WILL confuse an agent)

### OLD VS NEW CODE BOUNDARY (local filesystem)
```
NEW CODE TO REVIEW (the release candidate, current commit):
  Repo/branch : Pratikreddy/suite @ suite-v1
  Local path  : /Users/p/Desktop/suite-v1-build
    /agent-ops   = Agent Ops v1   (NEW)
    /palimpsest  = Palimpsest v1   (NEW)
    /switchboard = Switchboard v2  (NEW)

OLD CODE / EVIDENCE (comparison only, NOT in the commit):
  /Users/p/Desktop/agent-ops              = old Agent Ops
  /Users/p/Desktop/palimpsest             = old Palimpsest
  /Users/p/Desktop/dashboard/switchboard  = old Switchboard
  /Users/p/Desktop/suite-legacy-archive-2026-06-01 = archived old worktrees
Old roots are comparison sources only. The suite-v1 commit must NOT contain old repo dumps.
```

### BRANCH BOUNDARY (same private repo, different branches)
```
OLD / BASELINE   : Pratikreddy/suite @ main        SHA be28c4c4f818830a3bec54e8f243cd0ef0af0e0f
                   top-level: .gitignore README.md agent-ops archives docs palimpsest switchboard
NEW / RELEASE    : Pratikreddy/suite @ suite-v1    SHA cc6e2b4ebd528d1f8d1f569200c66acdf27dcf25
                   top-level: .gitignore agent-ops documentation palimpsest switchboard
TRANSITIONAL     : Pratikreddy/suite @ phase-1-build SHA bd19fea5eed2a7d4c6a5b16be9e438732f21d4a2 (provenance only)
main/agent-ops = OLD.  suite-v1/agent-ops = NEW.  Same for Palimpsest + Switchboard.
```
**All three SHAs verified locally** (`git rev-parse origin/main|origin/suite-v1`, `git rev-parse HEAD`). HEAD == suite-v1 == cc6e2b4 ✓.

---

## 1. VERIFICATION LOG (commands run + raw results — "snippet truth is never truth", so everything re-derived)

### 1a. Workspace + git state
- `/Users/p/Desktop/suite-v1-build` exists, working tree **clean**, branch `suite-v1`, HEAD `cc6e2b4` ✓ matches expected.
- Remote `origin = https://github.com/Pratikreddy/suite.git`.
- git ls-files top dirs = `.gitignore agent-ops documentation palimpsest switchboard` → **no old dumps tracked** ✓ (clean-layout rule held).

### 1b. Tests (canonical command) — VERIFIED
```
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=agent-ops:switchboard:palimpsest pytest -q -p no:cacheprovider
=> 148 passed in 0.77s
per-root: agent-ops 11 | palimpsest 46 | switchboard 91   (matches packet exactly)
```
Caveat: `pytest` binary is Python 3.11 framework; default `python3` is 3.14 with no pytest. Per-root runs still require the FULL PYTHONPATH (see §1f).

### 1c. Bric registry — 23 entries, but NOT 23 code brics
- `switchboard/switchboard/evidence/brick-registry.json`: `bricks` list len **23**; summary `done_count 23, stale_count 0, candidate_count 0`.
- **All 22 code evidence_paths resolve on disk** ✓.
- **The 23rd entry is bookkeeping, not a bric:**
  `switchboard-task-202605312046-suite-v1-clean-backend-branch` → `entry_type=task_derived`, `evidence_path=null`, `closeout_state=null`, `wall_membership=null`, **but `source_kind="product-code"`** ← metadata mismatch (no code, yet labelled product-code).
- **Phase 1 is collapsed:** plan + `phase-1-build-notes.md` list P1-B01..B05 (5 sub-brics: work ledger, approval ledger, canonical editor, projection, source-registry stub) but the registry has ONE entry `suite-v1-phase1-governance-foundation` pointing only at `work_ledger/ledger.py`. The other 4 Phase-1 walls exist in code but have **no individual registry row**.
- So: 21 explicit P2/P3/P4 brics + 1 collapsed Phase-1 brick = **22 code-backed**; +1 task row = 23 claimed.
- **Registry summary undercounts its own graph:** `dependency_count:0`, `data_flow_count:0`, `used_by_count:0`, top-level `dependencies:[]`, `data_flow:[]` — yet **20 bricks carry `depends_on`** and `tasks-completed.md` has 20 `depends_on=` edges, and top-level `used_by` list has 23 rows (all with empty `used_by_brick_ids`). The relational projection is NOT computed.

### 1d. Reuse vs duplication — REUSE (good), via PEP 420 namespace merge
- No `__init__.py` at any `suite/` root (agent-ops, palimpsest, switchboard) → **implicit namespace packages**; the three roots MERGE into one logical `suite.*` when `PYTHONPATH=agent-ops:switchboard:palimpsest`.
- `uniq -d` over all non-test module relative-paths across the 3 roots → **0 duplicates**. No copy-paste.
- Physical homes of shared modules:
  ```
  suite/walls/work_ledger/ledger.py        -> agent-ops   (base WorkItem/CompletionEvent)
  suite/walls/approval_ledger/ledger.py    -> agent-ops   (ApprovalEvent, same_actor)
  suite/walls/canonical_editor/adapter.py  -> agent-ops   (validate_edit)
  suite/walls/source_registry/registry.py  -> agent-ops   (SourceRecord base)
  suite/walls/source_registry/policy.py    -> palimpsest
  suite/walls/git_gateway/*                -> switchboard
  suite/tests/paths.py                     -> agent-ops   (shared test helper)
  ```
- switchboard reuses agent-ops governance core (action_gates imports work_ledger+approval_ledger; backend_paths imports canonical_editor.adapter + action_gates; switchboard_bridge imports work_ledger).
- palimpsest reuses agent-ops `source_registry.registry` (SourceRecord/validate_source_record).
- **RISK (WARN):** the shared layer is held together only by PYTHONPATH order + globally-unique paths, with **no guard**. A future collision (two roots adding the same `suite/...` path) would silently shadow by path order. One inconsistency already: `switchboard/suite/walls/git_gateway/__init__.py` exists (regular pkg) while every other wall is a namespace pkg.

### 1e. .47 separability — VERIFIED (Agent Ops + Switchboard, Palimpsest separable)
- **switchboard RUNTIME** cross-root imports → **agent-ops only**:
  `pull_bundle_adapter.py` + `git_gateway/sync_lane.py` import `source_registry.registry` (agent-ops); action_gates/backend_paths/switchboard_bridge import work_ledger/approval_ledger/canonical_editor (agent-ops).
- The only **switchboard→palimpsest** edge (`source_registry.policy`) is in a **TEST** (`test_phase4_context_assembler.py`), not runtime.
- ⇒ Ship {agent-ops + switchboard} to .47 without dragging Palimpsest runtime. Matches ".47 = Agent Ops + Switchboard; Palimpsest = source/memory unless promoted." ✓
- Note: switchboard runtime DOES require agent-ops (governance core), so .47 cannot be Switchboard-alone — consistent with the stated pairing.

### 1f. Metadata ownership — software-owned (good)
- `projections/task_files.py`: `_input_hash` = `sha256(canonical-json(work_items+completion+approval))`; counts computed; `check_drift()` rejects hand-edits; files literally say "Generated projection. Do not edit by hand."
- `agent_control_adapter.py`: `execution_enabled=False` hardcoded AND `_validate_state` raises if ever not False; `state_ref` = code sha256 fingerprint; spawn/browser/scheduler/self-promote explicitly blocked.
- `action_gates.py`: gate floors (G4/G5), G5 hard ceiling, reviewer independence via `same_actor`, full action↔work↔completion↔approval cross-match.
- `git_gateway/gates.py`: pure validation ("no git/gh/subprocess/network/scheduler/file IO"); `HUMAN_GATED_TRANSITIONS={("sync","commit"),("commit","sync")}`; `_has_write_shaped_metadata` blocks a sync lane smuggling commit/push.
- **Timestamps are caller-supplied strings** (validated, then frozen into the hashed projection) — NOT generated by the walls. State precisely: hashes/counts/fingerprints/projections/gate decisions = code-owned; timestamps = injected-then-immutably-hashed.
- **Nit:** `build_projection_files` builds `task-list.json` with an EMPTY events list (`render_json_companion(items, [])`), so its `input_hash`/counts diverge from `task-list.md`. Cosmetic, but paired md/json disagree on metadata header.

### 1g. Both closeout blocker fixes — REAL + code-backed
- Projection approval gate: `task_files.py:140-142` — completion projects to `tasks-completed.md` only if `approval_event_id` ∈ approvals index AND `validate_work_item(...approval_index)` passes (full chain in `work_ledger/ledger.py:152-182`). Regression test present.
- Canonical edit allowlist + generated rejection mapping: `canonical_editor/backend_paths.py:71-72,80-83` — generated projections must be in `GENERATED_PROJECTION_PATHS` + carry `generated_by`; approved ActionGateDecision with matching `approval_ref` required.

### 1h. Old vs New — LINE-ACCURATE via git (origin/main vs origin/suite-v1, offline)
```
git diff --shortstat main..suite-v1 => 1227 files changed, 12350 insertions(+), 1139186 deletions(-)
                 OLD main                 NEW suite-v1            reduction
agent-ops    358 f /   130,891 L      11 f /   1,578 L          98.8%
palimpsest   260 f /   602,997 L      21 f /   2,576 L          99.6%
switchboard  504 f /   387,525 L      45 f /   6,950 L          98.2%
documentation  —                       8 f /   2,047 L          new
docs           6 f /       418 L       —                        removed
archives      16 f /    18,100 L       —                        removed
TOTAL       1146 f / 1,139,982 L      86 f /  13,173 L          98.84% fewer lines
bytes:        57.4 MB                  589 KB                   98.97% smaller
```
- New per-root LOC (1,578 / 2,576 / 6,950) **match the packet's claimed numbers to the exact line** → builder stats are verifiable/computable, not fabricated.
- Largest new runtime file = `git_gateway/accounts.py` 255 L. **No god files.** Largest tracked file = generated `brick-registry.json` 1,868 L, clearly marked evidence (not product logic).

### 1i. Security / privacy on NEW branch — CLEAN
- `git ls-files` grep for `.env/.pem/.key/.p12/media/.jsonl/.sqlite/.log/secret/token/credential/cookie/.DS_Store` → **none tracked**.

### 1j. GitHub check (read-only) — ROUTING RISK
- `gh auth status`: two accounts logged in; **active = `pratikreddy9`** (the one the packet says NOT to use), `Pratikreddy` present but inactive.
- `git fetch origin` → **"Repository not found"** (active account can't reach private `Pratikreddy/suite`). Both branches already cached locally as tracking refs, so review done offline.
- `git config --local user.email/name` → **UNSET** (commit identity would fall back to global = ambiguous).
- ⇒ **Do NOT push from reviewer context.** Deliverable doc to be committed by the builder/Codex or after `gh auth switch` to `Pratikreddy` + `git config --local user.email`.

---

## 2. SCOPE / EXTRA-CODE CHECK (SNIPPET 2 source)
- 31 runtime .py (+2 `__init__` = 33, matches packet). 21 named as evidence; **10 not individually named**:
  - 4 = Phase-1 governance walls (approval_ledger/ledger, canonical_editor/adapter, projections/task_files, source_registry/registry) → requested work, collapsed under one registry brick.
  - 5 = tiny thin adapters in `switchboard/switchboard/` (canonical_edit 14L, task_ledger 17L, approval 28L, context 30L, pull_bundle 89L) → thin glue, justified, but undocumented in registry.
  - 1 = `switchboard/switchboard/brics/registry_v2.py` 169L (registry v2 core; its thin adapter `bric_registry_adapter.py` IS named as P4-B03).
- Verdict: **no surprise features / no agent-autonomy modules / no UI.** Only "extra" is undocumented thin glue + registry granularity. Low drift.

---

## 3. CHECKLIST — 10 review questions
1. Code consistency across the 3 roots — PASS (one style nit: action_gates.py compressed `if x: return y`).
2. Common tools/contracts reused not duplicated — PASS (namespace merge; 0 dup modules; domain-partitioned schemas).
3. Sub-suite items clean & bounded — PASS (walls cohesive; largest 255L; pure-validation git gates).
4. Only requested brics built — PASS/WARN (22 built; 10 unnamed modules = glue+Phase1 collapse, not features).
5. Extra behavior justified/clean/small/documented — WARN (thin adapters justified+small but NOT in registry).
6. All brics registered/committed/test-covered — WARN (Phase 1 collapsed 5→1; 23rd row mislabeled; dep graph empty).
7. Metadata software-owned — PASS (hashes/counts/fingerprints/gates code-owned; timestamps injected-then-hashed).
8. Generated evidence is evidence not product — PASS (registry JSON marked generated; projections marked do-not-edit).
9. Old-vs-new proves cleaner/less bloat — PASS, strongly (98.84% fewer lines; runtime palimpsest-free for .47).
10. Backend ready for UI planning — YES after a short WARN-fix list (no correctness BLOCK found).

---

## 4. OPEN QUESTIONS FOR BUILDER (Codex) — put in deliverable too
- Q1 Registry: reclassify `...clean-backend-branch` row — either `source_kind=branch_event` (not product-code) or move to a `timeline/events` section so "23 brics" reads as 22 brics + 1 event.
- Q2 Registry: either register Phase-1 P1-B01..B05 individually, or add a `member_paths[]` field so one brick lists its 5 module evidence paths.
- Q3 Registry: compute `dependencies`/`used_by`/`data_flow` (20 `depends_on` edges already exist in source) so summary counts stop reading 0; otherwise mark them "not computed", not "0".
- Q4 Projection: confirm `task-list.json` empty-events is intentional; if not, pass real events so md/json `input_hash` agree.
- Q5 Namespace: add a test asserting no duplicate `suite/**` module path across roots (protect the implicit-namespace contract); decide if `git_gateway/__init__.py` should be removed for consistency.
- Q6 Migration: 72/181 old switchboard rows bridged, 109 rejected (missing completion/approval) — confirm approval-backfill policy is the intended next bric, not a defect.
- Q7 Palimpsest meeting metadata adapter — still a future bric; confirm it's out of scope for this pass.

## 5. RUBRIC (my scoring)
- Drift% ≈ 4 · Bloat% ≈ 4 · Test confidence ≈ 82% · Backend readiness ≈ 86% · UI planning = YES (after WARN fixes)
- Verdict: **PASS (conditional)** — first-pass review complete, backend NOT held; clear the listed registry-hygiene/doc WARNs before UI BUILD; UI PLANNING may begin now.
