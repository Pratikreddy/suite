# Suite V1 Round 2 Review Prompts

Prepared: 2026-06-01 09:35 IST

## Claude Backend Review Prompt

Use this as a checklist. Do not write product code.

1. Repo/branch boundary:
   - Repo: `Pratikreddy/suite`
   - Old baseline: `main`
   - New release candidate: `suite-v1`
   - Transitional provenance only: `phase-1-build`
   - Do not confuse same-named folders across branches.
2. Pull/inspect both `main` and `suite-v1` through GitHub CLI or local clone.
3. Confirm `suite-v1` top-level entries only: `.gitignore`, `documentation`, `agent-ops`, `palimpsest`, `switchboard`.
4. Verify round-2 fixes:
   - `85c7e76` approval validation.
   - `0693ff6` duplicate bridge event rejection.
   - `c13b9d3` task projection metadata alignment.
   - `a58e1f8` registry invariant refresh.
   - `ce7bf47` namespace and cross-root tests.
   - `32420c1` LOC trim.
5. Run or review evidence for:
   - `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=archive/2026-06-04-root-cleanup/agent-ops:switchboard:palimpsest pytest -q -p no:cacheprovider archive/2026-06-04-root-cleanup/agent-ops/suite/tests palimpsest/suite/tests switchboard/suite/tests`
   - Expected current result: `154 passed`.
6. Review code consistency across Agent Ops v1, Palimpsest v1, and Switchboard v2:
   - shared `suite.*` contracts are reused, not duplicated;
   - no duplicate `suite/**` module paths;
   - metadata is generated/validated by code, not agent memory;
   - all protected actions fail closed.
7. Review bric registry:
   - 22 code-backed brics + 1 branch event;
   - dependency/used_by/data-flow counts are computed;
   - product-code rows have evidence paths;
   - branch event is not labeled product code.
8. Review bloat:
   - no runtime module or test file over 250 LOC;
   - largest generated file is registry evidence, not runtime logic;
   - compare old `main` vs new `suite-v1` line counts.
9. Review old-remnant smoke evidence:
   - chat export metadata;
   - meeting video raw ref;
   - Twit manifest and local repo pull package;
   - old task-ledger migration sample.
10. Return one dense backend review, not a forced snippet format:
   - lead with verdict: PASS / WARN / BLOCK;
   - include blockers, warnings, test gaps, bloat assessment, cross-suite consistency, registry truth, `.47` readiness for Agent Ops + Switchboard only, UI-readiness status, and next actions;
   - cite exact files, commits, branches, and failing/passing commands;
   - be strict enough to block UI/build promotion if any backend truth is weak.

Write one review doc under `sysdocs/documentation/` with timestamp in the filename. Do not touch product code.

## GPT Pro Backend Review Prompt

Use this as a connector-safe checklist. Do not write product code. If you can write, write only one review markdown file under `sysdocs/documentation/`.

1. Inspect both branches explicitly:
   - Old baseline: `Pratikreddy/suite@main`
   - New release candidate: `Pratikreddy/suite@suite-v1`
   - Transitional provenance only: `Pratikreddy/suite@phase-1-build`
2. Important connector warning:
   - If GitHub opens the default branch first, it is old `main`.
   - The release candidate is `suite-v1`, not `main`.
   - Do not review default-branch-only and call it current.
3. Use these docs first:
   - `sysdocs/documentation/2026-05-31-suite-parallel-backend-build-snippet.md`
   - `sysdocs/documentation/2026-06-01-suite-v1-round2-goals.md`
   - `sysdocs/documentation/2026-06-01-suite-v1-round2-test-evidence.md`
   - first-pass review docs in `sysdocs/documentation/`.
4. Verify round-2 fixes:
   - approval validation no longer accepts partial approval-shaped dicts;
   - duplicate completion/approval ids reject before projection;
   - task-list JSON and Markdown metadata align;
   - registry says 22 code-backed brics + 1 branch event;
   - namespace uniqueness and cross-root integration tests exist;
   - account routing runtime file is 250 LOC.
5. Review all sub-suite items:
   - Agent Ops v1: governance, canonical edits, projections, approval/work ledgers.
   - Palimpsest v1: source registry, raw refs, AI ingest, complaint patterns, RAG/reconciliation.
   - Switchboard v2: Git Gateway, pull-bundle sync, account routing, action gates, context assembly, registry, agent-control evidence state.
6. Check whether the backend is ready for UI planning:
   - no UI build yet;
   - no UI should be treated as backend truth;
   - clean API/metadata boundaries must be enough for later Codex/Claude UI work.
7. Check `.47` readiness:
   - only Agent Ops + Switchboard are intended for `.47` now;
   - Palimpsest raw/source layer stays local/source-side unless later promoted;
   - no remote deploy, credential, SSH, or private-network action is approved.
8. Check old vs new:
   - old `main`: about 1,140,009 tracked text lines;
   - new `suite-v1`: about 14,510 tracked text lines;
   - determine whether reduction is valid cleanup or missing critical capability.
9. Check tests:
   - expected current local evidence: `154 passed`;
   - identify any missing tests before UI planning or `.47` package work.
10. Return one dense backend review, not a forced snippet format:
   - lead with verdict: PASS / WARN / BLOCK;
   - cover backend blockers, UI planning gate, contract consistency, code consistency/reuse, bric registry/accounting, test adequacy, bloat/LOC, old-remnant migration confidence, and next build/review actions;
   - cite exact files, commits, branches, and commands;
   - be strict enough to block UI/build promotion if evidence is weak.

If connector writing is flaky, return the review in chat as one markdown document and do not attempt multiple small writes.
