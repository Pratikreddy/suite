# Suite v1 Backend Review — Claude, Round 2 (dense)

**VERDICT: PASS (conditional) — backend is READY FOR UI PLANNING. UI BUILD remains HELD (no code blocker; held on process gates below).**

- Reviewer: Claude (Opus 4.8), backend reviewer/planner only — **no product code written** (`git status` clean except this doc).
- Prepared: 2026-06-01 0948 IST · Round: 2 (verifies first-pass Claude `…0906…` + GPT-5 Pro `…0857…` findings).
- Reviewed at HEAD `8512327e09425a50e58049a33a5c452aa1126a34`; branch advanced to `5e99485` mid-review — that delta is **doc-only** (`5e99485` "Make review prompts dense", 1 file, 0 product code), so this review is valid at `5e99485`.
- Command re-run locally: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=archive/2026-06-04-root-cleanup/agent-ops:switchboard:palimpsest pytest -q -p no:cacheprovider archive/2026-06-04-root-cleanup/agent-ops/suite/tests palimpsest/suite/tests switchboard/suite/tests` → **154 passed in 0.25s** (per-root **12 / 47 / 95**, both verified independently).

## Branch boundary (re-confirmed, SHAs verified locally)
- OLD baseline `Pratikreddy/suite@main` = `be28c4c` — top-level `README.md, archives/, docs/, agent-ops, palimpsest, switchboard` (OLD).
- NEW release `Pratikreddy/suite@suite-v1` = `8512327`→`5e99485` — top-level **`.gitignore, agent-ops, documentation, palimpsest, switchboard` only** ✓ (clean-layout rule holds).
- `phase-1-build` = `bd19fea` — provenance only. **`main/agent-ops` ≠ `suite-v1/agent-ops`** (same for palimpsest/switchboard).

---

## Round-1 → Round-2 fix verification (each re-derived from code + commit, not trusted)

**All 7 requested fixes are REAL, correct, and test-covered. PASS on every one.**

1. **Approval validation hardened — PASS (the strongest fix this round).** Commit `85c7e76`.
   - `palimpsest/suite/walls/source_registry/policy.py` `_has_g5_ceo_approval`: **removed the spoofable substring path** (`"g5" in text and "ceo" in text and "approved" in text`) and the loose `ref.get("decision","approved")` default. Now builds a real `ApprovalEvent.from_mapping` + `validate_approval_event`, requiring `decision=="approved" and gate=="G5" and ceo_gate and reviewer_role=="ceo"`. A free-text ref can no longer forge a G5/CEO approval.
   - `switchboard/suite/walls/context_assembler/assembler.py` `_approval_refs`: **removed the `decision = record.get("decision") or "approved"` default-approved footgun**; now validates via `ApprovalEvent` and only emits refs for genuinely `approved` events.
   - Both now reuse the canonical `suite.walls.approval_ledger.ledger` contract → extends the shared-contract principle. Covered by `test_phase3_source_policy.py` (+27, new) and `test_phase4_context_assembler.py` (+31).

2. **Duplicate completion/approval id rejection — PASS.** Commit `0693ff6`. `switchboard/suite/walls/work_ledger/switchboard_bridge.py` `_index_completions`/`_index_approvals` now `raise WorkLedgerError/ApprovalLedgerError` on a repeated id before bridge projection (parity with agent-ops `index_completion_events`). Covered by `test_phase4_task_ledger_bridge.py` (+10).

3. **task-list JSON/MD metadata alignment — PASS.** Commit `c13b9d3`. `archive/2026-06-04-root-cleanup/agent-ops/suite/walls/projections/task_files.py:167` changed `render_json_companion(items, [])` → `render_json_companion(items, events)`; `task-list.json` now shares `input_hash`/counts with `task-list.md`. Covered by `test_phase1_governance.py` (+9).

4. **Registry truth = 22 code-backed + 1 branch event — PASS, and now test-locked.** Commit `a58e1f8`, `switchboard/switchboard/evidence/brick-registry.json`.
   - `summary.code_backed_bric_count=22`, `branch_event_count=1`, `registered_bric_count=22`, `done_count=23`, `stale_count=0`.
   - Branch-event row `switchboard-task-202605312046-suite-v1-clean-backend-branch` reclassified: `source_kind="branch-event"` (was the mislabeled `"product-code"`), `family="branch-event"`, `wall_membership=["release","branch-event"]`, `evidence_path="switchboard/switchboard/local/tasks-completed.md"`.
   - `test_phase4_bric_registry.py` now asserts the 22/1 split AND that **every non-branch-event row has a real `evidence_path`** — my first-pass Q1 is enforced, not just data.

5. **Computed depends_on / used_by / data_flow — PASS, test-locked.** Same commit. `dependency_count=34`, `data_flow_count=34`, `used_by_count=34`, `depends_on_entry_count=20` (20 bricks carry edges). `test_phase4_bric_registry.py` asserts `depends_on_count == dependency_count == len(data_flow) == data_flow_count == Σ used_by edges == used_by_count` — the graph is internally consistent, no longer the empty arrays I flagged (my Q3).

6. **No duplicate `suite/**` module paths — PASS.** Commit `ce7bf47`, `switchboard/suite/tests/test_suite_namespace_integrity.py` (new, 25 L): walks all three roots' `suite/**.py`, maps each to its root-relative module path, asserts no path appears in ≥2 roots. This is exactly the guard I asked for; it protects the PEP-420 namespace-merge invariant the whole reuse model depends on.

7. **Cross-root integration test — PASS.** Same commit, `test_phase4_backend_compatibility.py::test_cross_root_policy_to_context_packet_flow`: agent-ops `SourceRecord` → palimpsest `decide_source_policy` → switchboard `assemble_context_packet`, asserting `source_ref` propagation and `privacy.raw_text_included is False`. A genuine 3-root flow over the merged namespace.

**Bonus requested item — account routing 250 LOC: PASS (with a nit).** Commit `32420c1`, `switchboard/suite/walls/git_gateway/accounts.py` = **exactly 250 lines**. Achieved partly by collapsing the module docstring and `class GitAccountRouteError(ValueError): pass` to one-liners — see WARN-3.

---

## Cross-suite consistency, reuse, metadata determinism
- **Reuse intact and extended.** Single source of truth per primitive (agent-ops owns `work_ledger.ledger`, `approval_ledger.ledger`, `canonical_editor.adapter`, `source_registry.registry`); switchboard + palimpsest import them via the merged `suite.*`. Round 2 routed two more call-sites (`policy.py`, `assembler.py`) through the canonical `ApprovalEvent` — net improvement in consistency. Schemas remain domain-partitioned (no duplicate `*.schema.json`).
- **Metadata is software-owned/deterministic:** sha256 `input_hash` (projections), `_fingerprint` (control state, registry bric `fingerprint`), code-computed counts + the now-computed dependency graph, `check_drift`, `execution_enabled=False` (asserted in `_validate_state`), G5 hard-ceiling, pure-validation git lane gates (`HUMAN_GATED_TRANSITIONS={("sync","commit"),("commit","sync")}`). Timestamps remain caller-supplied-then-hashed (state this explicitly; not a defect).
- **Naming/boundaries consistent**, no god files (largest runtime = `accounts.py` 250 L), no duplicate logic.

## Bloat / old-vs-new LOC (independent git counts)
- `git diff --shortstat main..suite-v1` baseline; new at HEAD: agent-ops **11 f / 1,587 L**, palimpsest **21 f / 2,605 L**, switchboard **46 f / 7,453 L**, documentation **14 f / 3,002 L**, total **93 f / 14,669 L / ~670 KB**. (Builder's evidence doc says 1,587 / 2,605 / 7,458 / total 14,510 — counted at `32420c1`, before 2 docs landed; the small deltas reconcile.)
- OLD `main` ≈ **1,139,982 L across 1,146 files / 57.4 MB** → **~98.7% fewer lines**. No runtime file over cap; largest generated file `brick-registry.json` 2,248 L is clearly marked evidence, not product logic.

## Old-remnant smoke (`…round2-test-evidence.md`)
- Chat export, meeting `.mov`, twit export, code-repo pull, old task-ledger rows all represented as **refs/counts with `media_omitted=true` / `no_downstream_write=true`**; old ledger sample bridged 3 / rejected 3 with reasons. **Security scan on HEAD: CLEAN** — no env/key/pem/SSH/credential/`.47`/media/`.jsonl`/cache/DS_Store tracked. Privacy rule held (I did not open any raw source).

## .47 readiness (Agent Ops + Switchboard only)
- **Code-level separability re-confirmed:** switchboard **runtime** imports **zero** palimpsest modules (only agent-ops governance/source-record); the one switchboard→palimpsest edge is the new **test**. ⇒ {Agent Ops + Switchboard} packages without dragging Palimpsest runtime; Switchboard-alone is not viable (needs agent-ops core). Matches stated scope. `round2-goals.md`: "Do not touch `.47`; only prepare deploy-readiness evidence" — honored; no sysdocs/deploy/SSH/credential work present.

---

## WARNINGS (none block UI planning; clear before UI build)
- **W1 — Phase-1 still collapsed (my Q2, NOT addressed).** Registry represents P1-B01..B05 as ONE brick `suite-v1-phase1-governance-foundation` → single `evidence_path` (`work_ledger/ledger.py`), `member_paths: null`. The 4 sibling Phase-1 walls (`approval_ledger/ledger.py`, `canonical_editor/adapter.py`, `projections/task_files.py`, `source_registry/registry.py`) have no registry row. `registered_bric_count=22` therefore under-represents Phase-1 surface. Fix: add `member_paths[]` to that brick (cheapest), or register the 5 sub-brics.
- **W2 — `switchboard/suite/walls/git_gateway/__init__.py` persists** as the only regular package among otherwise namespace-package walls. Harmless today (no path collision), but it's the one place the namespace model is non-uniform. Fix: remove it, or document why git_gateway is special.
- **W3 — LOC-golf nit on `accounts.py`.** Trimming the module docstring (lost the explicit "never calls git, gh, the network, or the filesystem" wording → "without IO") and dropping the exception docstring purely to hit 250 is mild negative value; LOC targets shouldn't erode safety-relevant docstrings. Cosmetic.
- **W4 — style drift** in `switchboard/suite/walls/approval_ledger/action_gates.py` (compressed `if x: return y`, long lines) vs the agent-ops wall style. Pre-existing, cosmetic.

## Open PROCESS gates that HOLD UI BUILD (not code defects)
1. **GPT-5 Pro round-2 review** (second independent reviewer) — not yet in repo.
2. **Approval-backfill policy** for old Agent Ops/Switchboard "done" rows — migration still bridges-and-rejects (e.g. old sample 3 accepted / 3 rejected); full migration into active truth is undefined. This is the most product-significant gap.
3. **Palimpsest meeting-metadata adapter** — still a future bric; old meeting/video metadata not yet importable.
4. **`.47` deploy proof** — human-gated, intentionally deferred.

---

## Bottom line
- **PASS (conditional).** Round 2 closed every WARN/BLOCK I and Pro raised in round 1 that touched correctness, with real code changes + targeted tests; the approval-validation hardening removed two genuine spoof/footgun paths. Backend evidence is **strong, not weak** — I do **not** block UI **planning**.
- **UI BUILD is HELD** until: W1 (registry Phase-1 representation) is closed, Pro round-2 sign-off lands, and the team decides the approval-backfill migration policy. W2–W4 are optional cleanups.
- **Rubric:** Drift ~3% · Bloat ~3% · Test confidence ~88% (154 incl. invariant/namespace/cross-root; remaining gap = migration negative-path breadth) · Backend readiness ~91% · **UI planning: YES · UI build: NO (process gates)**.

## Next actions (for builder/Codex)
1. Add `member_paths[]` to `suite-v1-phase1-governance-foundation` (or register P1-B01..B05) and assert it in `test_phase4_bric_registry.py` (closes W1).
2. Decide `git_gateway/__init__.py` (remove or document) — W2.
3. Restore the IO-safety sentence in `accounts.py` docstring; don't let 250 LOC drive it — W3.
4. Define the **approval-backfill migration policy** as the next backend bric (the real UI-build gate) and add a migration negative-path test asserting reject reasons/counts.
5. Route the Palimpsest meeting-metadata adapter as a scheduled bric.
6. Obtain GPT-5 Pro round-2 review; then promote to UI **planning**.

> Routing note (unchanged, verify before push): active `gh` account was `pratikreddy9` (cannot reach `Pratikreddy/suite`); `round2-goals.md` states the active account for this lane is now `Pratikreddy`. Confirm `gh auth status` + `git config --local user.email` before any push. I did not push; this doc is the only artifact I add.
