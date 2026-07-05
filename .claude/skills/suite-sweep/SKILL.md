---
name: suite-sweep
description: Full daily health sweep of the Suite personal-data OS — run the live confidence gates, verify lane/tie-out contracts, smoke the phone UI, run E2E tests, regenerate the live data diagrams, and write one dated agent-ops closeout with what passed, what broke, and why. Run when the operator says "sweep", "daily check", "start of day", "end of day", or "is everything still working".
---

# Suite daily sweep

You are auditing a **deep personal-data operating system**: source lanes
(pull boundaries, each a registered id fixed to ONE child table) → child
tables (full source detail) → ONE father table (`palimpsest`, one row per
logical item) → consumption lanes (registered ids fixed to the father: UI,
Signals, RAG, Whis, planned Obsidian). Product reads come from the father;
child reads must be labeled exceptions.

Work directly — no subagents. Never mark anything done without live proof.
The venv python is `runtime/venv/bin/python3`. Services are managed by
`./start.sh status|reload`.

## Sweep steps, in order

1. **Services up** — `./start.sh status`. Anything down → `./start.sh reload`,
   re-check, and record which service was down in the closeout.

2. **Confidence gates (the core truth)** —
   `runtime/venv/bin/python3 -c "import sys; sys.path.insert(0,'.'); import backend.tools.suite_confidence_gate as g; import json; r=g.build_report(); print(r['completion_permission']); print(r['denied_gates'])"`
   For every denied gate, read that gate's detail dict. Known-open items live
   in the previous closeout — anything NEWLY denied is a regression: find the
   commit or data change that caused it (git log since last sweep + the gate's
   own evidence fields) and fix it in this sweep if under ~1h of work,
   otherwise file it top of the closeout as REGRESSION with the cause named.

3. **Lane/ID/tie-out contracts** (all inside the gate report, verify explicitly):
   - `palimpsest_children_tie_out`: exact row tie-out, zero unknown kinds —
     a new child table showing up in `unknown_kinds` means someone added a
     data type without registering it (this happened with gmail/google on
     2026-07-04; the fix pattern is in `suite_confidence_gate.py` history).
   - `source_and_consumption_lane_registry`: every source lane fixed to a
     child table, every consumption lane fixed to the father, zero missing ids.
   - `father_search_compression`: father rows actually carry compressed child
     content. If a lane fails, run
     `runtime/venv/bin/python3 backend/tools/suite_father_search_backfill.py --table <t> --json`
     and note WHY it went stale (usually: a write path bypassing
     `manager.sync_table`'s auto-refresh).

4. **Phone UI smoke** (375x812) — serve `frontend/` (launch config
   `suite-html`, port 8791) and verify at minimum: page renders (NOT blank),
   `document.body.scrollWidth == 375` on On This Day / Tools / Suite /
   Signals / Enrichment, sidebar expands as an overlay drawer, an AI-chat
   thread opens with a Back button. Also
   `node --check` the extracted inline `<script>` from `frontend/suite.html`.

5. **E2E human flows** —
   `runtime/venv/bin/python3 -m pytest backend/tests/test_e2e_human_flows.py -q`
   plus the rest of `backend/tests/`. Compare failures against the previous
   closeout's known-failing list (use `git stash` to prove pre-existing if
   unsure). New failures = regression, same rule as step 2.

6. **Regenerate diagrams** —
   `runtime/venv/bin/python3 backend/tools/suite_diagram_export.py`
   (writes `documentation/diagrams/{mermaid,graphviz,html}` + JSON snapshot
   from LIVE data). Diff `documentation/diagrams/live-data-snapshot.json`
   against the committed version: row-count deltas per table are the day's
   ingestion story; a table whose completion score DROPPED is a regression.

7. **Closeout** — write ONE dated report
   `agent-ops/reports/YYYY-MM-DD-sweep.md` with exactly these sections:
   `## Verified working` (with the live evidence), `## Regressions found`
   (what broke, WHICH change broke it, fixed-or-filed), `## Known-open`
   (carried items, e.g. full Kafka executor beyond annotation.run),
   `## Row-count deltas` (from the snapshot diff), `## Decisions finalized
   today`. Append a matching one-line entry to `CHANGELOG.md` under today's
   date, attributed to your agent name. If anything was fixed, commit with a
   clear message; never commit `vendor/` or another agent's in-flight files
   (check `git status` for files you did not touch and leave them).

## Hard rules

- A gate/test is only "passing" if you ran it in THIS sweep and saw it pass.
- Reachability is not completion (see MISTAKES.md) — never upgrade a partial
  (e.g. "Kafka executor covers annotation.run only") to "done" in the closeout.
- If the same thing has broken in 2+ sweeps, escalate it in the closeout as a
  structural defect with the repeating cause, not just another line item.
