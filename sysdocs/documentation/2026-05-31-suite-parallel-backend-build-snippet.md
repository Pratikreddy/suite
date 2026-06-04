# Suite Parallel Backend Build Snippet

Date: 2026-05-31 IST
Branch baseline: clean `suite-v1` branch at `2c13b9921d7b` before P3-B03
Status: companion build-snippet plan plus builder checkoff
Canonical plan: `sysdocs/documentation/2026-05-31-suite-blank-slate-refactor-plan.md`

This file is a dense backend-only implementation checklist for Codex local after Phase 1. It does not replace the canonical blank-slate refactor plan. It exists so a builder can execute Phase 2 through Phase 4 in a sane order without rediscovering architecture from scattered ledgers.

## 0. suite-v1 branch layout

The clean release branch uses only four top-level roots: `sysdocs/documentation/`, `agent-ops/`, `palimpsest/`, and `switchboard/`. Historical references to `suite/...` in older plan bullets now map to namespace package paths under those roots: common governance lives under `agent-ops/suite`, Git Gateway and Switchboard adapters under `switchboard/suite` plus `switchboard/switchboard`, and Palimpsest source brics under `palimpsest/suite`.

## 0A. Active manager task list and discipline

- **Current old-suite boundary:** edits in this repo are allowed only to finish the Phase 2-4 backend handoff package. Once new Suite v1 / Palimpsest v1 / Switchboard v2 / Agent Ops v1 exists, old-suite file touching stops and work moves to the new bric surfaces only.
- **Task/plan rule:** one bric at a time; register or block each bric; keep builder/reviewer agents separate; close inactive agents; reasoning, task/completed lists, and LOC notes go only here.
- **No-drift/LOC rule:** no UI, broad scraping, generated history rewrites, or GitHub mutation without origin/`gh auth`/email checks; record added/deleted LOC before commit and pause on unexpected growth.

### 2026-06-01 Closeout Reasoning Notes

- Fresh read-only tester agents were launched after backend brics passed because the user asked for independent old-data/import/security/bloat/branch-layout proof. This did not mean prior tests were ignored; it was the required builder/tester separation gate.
- The final tester blocker found in Phase 1 projections was real: a completed projection could trust an approved `CompletionEvent` without requiring a matching independent `ApprovalEvent`. The closeout fix makes approval events part of the projection input, hash, and validation path.
- The top-level `pytest.ini` workaround was removed because the clean branch rule permits only `.git`, `.gitignore`, `documentation`, `agent-ops`, `palimpsest`, and `switchboard`. The canonical test command stays explicit: `PYTHONPATH=archive/2026-06-04-root-cleanup/agent-ops:switchboard:palimpsest pytest -q -p no:cacheprovider`.
- Final reviewer context is now consolidated in `sysdocs/documentation/2026-06-01-suite-v1-final-reviewer-packet.md`. Raw chat/private notes are referenced by local paths only, not copied into the repo.
- Current local verification after the closeout fix: Agent Ops `11 passed`, Palimpsest `46 passed`, Switchboard `91 passed`, root total `148 passed`.
- All future reviewer/agent handoffs from this lane must be checklist style: exact repo/branch/worktree, allowed evidence, do-not-touch rules, tests to run, expected output, and stop conditions.
- Old-vs-new smoke comparison now lives in `sysdocs/documentation/2026-06-01-suite-v1-old-new-smoke-addendum.md`; it covers Palimpsest meeting metadata, Agent Ops canonical edit projection, and Switchboard pull storage.
- `.47` target wording is explicit: Agent Ops plus Switchboard. Palimpsest remains source/memory unless Pratik promotes it.

### Active Task List

- [x] P2-B01 Git Gateway transaction contract — pushed `cbe8629`; registered `suite-phase2-p2-b01-git-transaction-contract`.
- [x] P2-B02 account routing and identity preflight — pushed `7315549`; registered `suite-phase2-p2-b02-git-account-routing`.
- [x] P2-B03 pull bundle sync lane — registered and ready to commit/push on build branch; clean release branch waits until all phases are built.
- [x] P2-B04 GitHub commit/PR lane separation — reviewer approved; registering/committing now.
- [x] P2-B05 no pull+push back-to-back gate — local manager checked; registering/committing now.
- [x] P2-B06 Git Gateway compatibility adapter for Switchboard — reviewer approved; registering/committing now.
- [x] P3-B01 Palimpsest source registry bridge — reviewer approved; registering/committing now.
- [x] P3-B03 source policy enforcement — local tests passed; duplicate-ref reviewer blocker fixed; registering/committing now.
- [x] P3-B04 AI conversation ingestion lanes — Hubble approved after Suite source-id policy fix; registering/committing now.
- [x] P3-B05 complaint and correction pattern ingestion — Archimedes approved after raw-key/raw-language fixes; registering/committing now.
- [x] P3-B06 Palimpsest RAG compatibility adapter — Hubble approved; registering/committing now.
- [x] P3-B07 source reconciliation and migration proof — Chandrasekhar approved; registering/committing now.
- [x] P4-B01 Switchboard backend ownership split — Planck approved; registering/committing now.
- [x] P4-B02 dynamic project injection and context assembler — Anscombe approved after evidence-ref gate fix; registering/committing now.
- [x] P4-B03 Bric registry v2 adapter — Planck approved; registering/committing now.
- [x] P4-B04 Task ledger bridge to Suite work ledger — Curie approved; registering/committing now.
- [x] P4-B05 Approval gate enforcement in Switchboard actions — Lamport approved after gate-downgrade fixes; registering/committing now.
- [x] P4-B06 Canonical edit path for backend mutations — Sartre approved after malformed-decision and projection-allowlist fixes; registering/committing now.
- [x] P4-B07 Switchboard agent-control state, not hidden autonomy — Aristotle approved after schema/state explicitness fixes; registering/committing now.
- [x] P4-B08 Backend compatibility and UI freeze verification — Noether approved; registering/committing now.
- [ ] Phase 3 Palimpsest/source brics, including Apple Note `Suite` wiki-layer bric: ask Pro how to integrate immutable `raw/`, generated `wiki/`, file links, and Obsidian-style graph visualization without making raw notes builder context.
- [x] Phase 4 Switchboard/backend-control brics.
- [ ] End packaging only after all phases: create clean release branch with new surfaces only, then old/new parallel hosting plan, cleanup pass, human test gate, Claude review, and Pro review.

### Completed List

- **P2-B01/P2-B02:** transaction intent and account evidence gates pushed; no git command path, full route secret scan, credential-bearing remotes rejected, commit does not authorize push.
- **P2-B03:** pull-bundle sync lane is read/package/review only; no file IO, bundle creation, git/gh, commit, push, PR, or generated history rewrite; reviewer approved.
- **P2-B04:** commit/PR intent lane is validation-only; no git/gh/subprocess/network/filesystem mutation; push/PR gates and account permissions enforced; reviewer approved at 398 LOC.
- **P2-B05:** sync/commit cross-lane transitions require an explicit human gate; same-lane read-only inspection remains allowed; sync-lane write-shaped metadata is blocked; local slice passed at 395 LOC across code/test/schema.
- **P2-B06:** Switchboard compatibility adapter is a thin supplied-evidence wrapper over existing Git Gateway walls; inspect/sync/commit/status covered; Sagan approved and local cumulative tests passed at 364 LOC.
- **P3-B01:** Palimpsest source bridge maps supplied source refs into Suite SourceRecords without file reads/raw text; manual/private/blocked lanes default-exclude; Erdos approved at 282 LOC.
- **P3-B03:** Source policy wall centralizes default context, summary, raw review, migration, and public projection eligibility. Jason found duplicate `source_refs`; fixed by denying duplicates with unique refs. Local test slices passed: Agent Ops 9, Switchboard 42, Palimpsest 18. Bric LOC: 397 across schema/code/test.
- **P3-B04/P3-B06:** built as the only parallel-safe Phase 3 pair. P3-B04 emits metadata-only AI ingest manifests from supplied refs and requires Suite `source_...` policy refs; artifact refs stay lineage only. P3-B06 emits redacted retrieval eligibility rows from SourceRecords and P3-B03 decisions. Hubble approved; local test slices passed: Agent Ops 9, Switchboard 42, Palimpsest 32. LOC: P3-B04 400, P3-B06 338.
- **P3-B05:** complaint/correction pattern records are ref-only and cleaned: source/raw refs required, raw payload keys rejected even empty, raw venting language blocked from summary/guardrail fields, task-like candidates require work ledger refs. Archimedes approved; local test slices passed: Agent Ops 9, Switchboard 42, Palimpsest 41. LOC 382.
- **P3-B07:** source reconciliation report is ref-only and in-memory only: supplied source records/maps, AI manifests, complaint patterns, and retrieval rows produce deterministic counts, refs, stale/missing refs, rejects, blockers, and input hash. Chandrasekhar approved; local test slices passed: Agent Ops 9, Switchboard 42, Palimpsest 46. LOC 398.
- **P4-B01/P4-B03:** built as the first parallel-safe Phase 4 pair. P4-B01 adds pure route ownership metadata with generated evidence barred as endpoint truth. P4-B03 adds in-memory bric v2 semantic records, deterministic fingerprints, and legacy migration lineage without reading/writing registry evidence. Planck approved; local test slices passed: Agent Ops 9, Switchboard 53, Palimpsest 46. LOC: P4-B01 323, P4-B03 400.
- **P4-B02:** context packet assembler is deterministic, ref-only, not durable truth, and has a thin Switchboard adapter. Private/raw sources are omitted unless explicitly approved; included sources require summary/policy/lineage evidence. Anscombe approved; local test slices passed: Agent Ops 9, Switchboard 59, Palimpsest 46. LOC 393.
- **P4-B04:** task ledger bridge reads old Switchboard task rows as migration candidates only, rejects completed rows without approved completion and approval event matches, regenerates missing task-list projection from bridge records, and leaves the old ledger read-only. Curie approved; local test slices passed: Agent Ops 9, Switchboard 64, Palimpsest 46. LOC 334.
- **P4-B05:** approval gate decisions fail closed for completion, git write, source expansion, and destructive actions. Bacon blocked request-level and mixed-field gate downgrade paths; fixed with protected gate floors and highest-risk action classification. Lamport approved; local test slices passed: Agent Ops 9, Switchboard 73, Palimpsest 46. LOC 382.
- **P4-B06:** canonical backend edit path wraps Phase 1 `validate_edit`, requires approved action-gate decisions, exact generated projection allowlist, generator metadata, and reviewer notes for allowlist-sensitive paths. Dijkstra blocked broad generated paths and malformed approval crashes; Sartre approved after fixes. Local test slices passed: Agent Ops 9, Switchboard 79, Palimpsest 46. LOC 219.
- **P4-B07:** agent-control state is evidence-only with `execution_enabled=false`, explicit blocked command/browser/Chrome/scheduler/background/self-promotion/polluted-context actions, required refs, and schema-clean `state_ref`. Tarski blocked schema gaps; Aristotle approved after fixes. Local test slices passed: Agent Ops 9, Switchboard 85, Palimpsest 46. LOC 218.
- **P4-B08:** backend compatibility tests verify route ownership, legacy endpoint compatibility/deprecation, generated evidence not being endpoint truth, old task ledger migration/reject behavior, and UI freeze/no generated client artifacts. Noether approved. Local test slices passed: Agent Ops 9, Switchboard 88, Palimpsest 46. LOC 85.
- **Apple Notes review 2026-05-31 19:45 IST:** latest note `Suite` recommends a reusable Wiki Layer; parked for Phase 3 Palimpsest schema/storage, not mixed into Phase 2 Git Gateway.

### Open Review Notes For Final Old-vs-New Pass

- **Git target/account:** active build remote is `https://github.com/Pratikreddy/suite.git` on branch `suite-v1`. `gh` is restored to `pratikreddy9` after pushes only because Agent Ops routing says that is the default CLI account. Final review must confirm whether Pratik's `ps41066` label maps to `Pratikreddy/suite` before any release handoff language is finalized.
- **Sub-suite cleanliness:** Agent Ops owns governance/manager walls, Palimpsest owns source registry walls, and Switchboard owns git/control walls. Final review must check that duplicated concepts stayed as thin adapters over the same contracts, not copied agent-written metadata.
- **Software-owned metadata:** registry, bridge, context, policy, and approval outputs should be computed from supplied records and validators. Agents may write semantic notes, but fingerprints, projections, migration decisions, and gate results should come from code.
- **Old-to-new removal gate:** old suite code can only be retired after P4-B08 proves compatibility, old task rows migrate or reject with reasons, old/new stats are compared, and human tests pass. Until then, the new branch is a clean backend candidate, not the deletion authority.
- **`.47` deployment shape:** intended direction is Switchboard-only runtime on `.47`; Agent Ops and Palimpsest remain manager/source packages unless explicitly promoted. Final deploy review must prove Switchboard v2 can run without dragging old full-suite roots.
- **Ultimate compatibility test:** feed representative old `tasks-completed.md` rows through P4-B04 and P4-B08 to prove phase-wise migration, approved completion projection, rejects, and UI-freeze compatibility before Claude/Pro review.

### Final Backend Build Handoff - 2026-05-31 IST

- Branch/repo evidence: `suite-v1` at `b32e4f304ee0ef5c99e8db6e4895371f33419b0f`, remote `https://github.com/Pratikreddy/suite.git`. `Pratikreddy/suite` resolves private when `gh` is switched to `Pratikreddy`; `ps41066/suite` did not resolve in CLI checks, so final reviewer must confirm whether `ps41066` is a label for `Pratikreddy` or a separate unavailable owner.
- Clean-root evidence: top-level entries are only `.git`, `.gitignore`, `documentation`, `agent-ops`, `palimpsest`, `switchboard`. Tracked files: 81. No tracked media/env/cache/build/generated-client paths matched the cleanup scan.
- Registry evidence: `switchboard/switchboard/evidence/brick-registry.json` has 23 brics and 23 done. Phase 4 registered brics are P4-B01 through P4-B08.
- Test evidence: final clean-layout tests passed with `PYTHONPATH=archive/2026-06-04-root-cleanup/agent-ops:switchboard:palimpsest`: Agent Ops 9, Switchboard 88, Palimpsest 46.
- New branch stats: 77 tracked `.py/.json/.md` suite files under the three suite roots, 10,897 total lines. Old comparison surfaces before exclusions: Agent Ops 314 files / 129,166 lines; Palimpsest 196 files / 576,622 lines; Dashboard/Switchboard area 2,377 files / 1,448,555 lines. Treat these old numbers as rough review inputs, not deletion proof.
- Similar-bric cleanliness claim to review: governance stays in Agent Ops, source registry in Palimpsest, and git/control in Switchboard. Shared concepts are adapters over contracts, not separate hand-written agent metadata systems.
- Software-owned metadata claim to review: fingerprints, registries, migration decisions, context packets, gate decisions, and compatibility reports are computed by code from supplied records. Agent-written notes remain reasoning/checkoff only in this document.
- `.47` deployment note: intended clean direction is Switchboard-only runtime on `.47`; Agent Ops/Palimpsest remain package/source layers unless explicitly promoted. Reviewer must verify Switchboard v2 can deploy without pulling old full-suite roots.
- Old-to-new removal gate: not authorized by this build alone. Removal requires old task-ledger migration compatibility on representative real rows, old/new stats review, human tests, Claude review, and Pro review.
- Review packet should include this document, `switchboard/switchboard/local/tasks-completed.md`, `switchboard/switchboard/evidence/brick-registry.json`, final commit list, old-vs-new stats above, and the P4-B08 tests proving old ledger rows migrate/project/reject through P4-B04.

### Final Backend Closeout Update - 2026-06-01 IST

- Latest verified release root remains `/Users/p/Desktop/suite-v1-build` on branch `suite-v1`, remote `https://github.com/Pratikreddy/suite.git`.
- Clean-root evidence remains only `.git`, `.gitignore`, `documentation`, `agent-ops`, `palimpsest`, and `switchboard`.
- Closeout fix: Phase 1 completed-task projection now requires matching `ApprovalEvent` evidence before `tasks-completed` rows render.
- Latest clean-layout tests passed with `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=archive/2026-06-04-root-cleanup/agent-ops:switchboard:palimpsest pytest -q -p no:cacheprovider`: `148 passed`.
- Root split after the fix: Agent Ops `11 passed`, Switchboard `91 passed`, Palimpsest `46 passed`.
- New branch stats after the fix: 77 tracked `.py/.json/.md` files under the three suite roots, 11,104 total lines; runtime Python 4,890 lines; tests 2,805 lines.
- Old sampled root stats after cache/dependency exclusions: Agent Ops 307 files / 126,780 lines; Palimpsest 195 files / 576,614 lines; Dashboard/Switchboard 181 files / 80,646 lines.
- Final reviewer packet: `sysdocs/documentation/2026-06-01-suite-v1-final-reviewer-packet.md`.

## 0. Source-of-truth block

1. **Pratik raw notes, complaints, corrections, and preserved source language are primary.** Do not soften them into polite generic requirements when the complaint itself is the signal.
2. **Claude and GPT Pro are planners/reviewers.** They may classify, critique, and approve/reject future commits. They are not the default builders for these backend phases.
3. **Codex local is builder/tester.** Codex implements, runs local tests, produces evidence, and stops at human gates.
4. **Current UIs are frozen.** Existing UI files may be read as consumers and drift evidence only. They can be rebuilt later by Claude UI agents after backend contracts stabilize.
5. **Existing plan stays canonical.** This file is a companion snippet for execution order, exact brics, acceptance tests, and review notes.
6. **No pull + push chain is automatic.** Source packaging, pull bundles, commits, pushes, and PRs are separate lanes with explicit transaction records and human gates.
7. **No source dump becomes truth.** Raw text stays preserved with lineage; generated summaries and context packets are projections, not authority.

## 1. Phase 1 baseline summary

Phase 1 governance foundation is now carried forward on clean `suite-v1` under `agent-ops/suite`.

- Governance walls now exist under `suite/walls/`: work ledger, approval ledger, canonical editor adapter, task projections, and source registry.
- Contract schemas now exist under `suite/core/contracts/`: work item, completion event, approval event, and source record.
- `approved_done` requires matching completion evidence, an approved approval event, and an independent reviewer. Builder self-closeout is invalid.
- Source context is default-deny. Private, blocked, manual-review, blocked-public, or blocked-sync sources do not enter default context.
- `task-list.md` and `tasks-completed.md` are generated projections, not canonical task ledgers.
- The canonical editor is the narrow writer boundary. It must reject raw protected block edits, secret-like values, unsafe paths, and any attempt to use the allowlist as a bloat smuggling tunnel.
- Phase 1 did **not** implement Git Gateway, Switchboard API refactor, Palimpsest migration, UI work, broad file moves, generated data dumps, or GitHub commit-layer routing.
- Local Phase 1 baseline verification command: `python3 -m unittest suite.tests.test_phase1_governance`.

## 2. Global anti-bloat and safety rules

These rules apply to every bric below.

- No generated dumps as source. Generated files must carry generator name, input refs/hash, timestamp when relevant, stale policy, and regeneration command.
- No broad god-files. Any file approaching mixed responsibility must split before more behavior is added.
- No duplicate ledgers. A lane-specific log is allowed only with a schema, owner, and canonical reference path; it must not become a second task/completion truth.
- No hidden agent autonomy. Switchboard may expose state, gates, and task routing evidence. It must not quietly become an agent-command harness.
- No unapproved UI work. Backend brics may update UI consumers only after contracts stabilize and only for minimal compatibility, never new panels/models.
- No direct factual hand edits. Computed fields, timestamps, counts, SHAs, lineage, and generated projections belong to software.
- No raw private prompt or complaint dumping into builder context. Builders receive source refs and approved summaries unless Pratik explicitly opens a raw lane.
- No source ingestion expansion by vibes. Every source lane needs owner, privacy, prompt-use policy, sync status, lineage, and acceptance/reject counts.
- No repo deletion, remote server login, `.47` operation, secret discovery, Apple Notes media sync, or broad local-source crawl without explicit G5/CEO gate.
- No plan churn disguised as implementation. If a bric requires changing the canonical architecture, stop and request reviewer/Pratik approval before code.

## 3. Universal bric acceptance template

Every implementation bric must leave this evidence before review:

- `bric_id`
- changed files list
- forbidden files untouched proof
- input records/schemas used
- output contracts generated or modified
- acceptance checks passed
- local tests run with command and result
- rollback path
- blocker rule, if acceptance fails
- reviewer note slot filled by Claude/GPT Pro reviewer

## 4. Phase 2 backend checklist: Git Gateway

Phase goal: split source synchronization, pull bundles, GitHub commit/push, archive/report, and account routing into explicit Git Gateway lanes. A pull bundle must never auto-trigger a commit or push. A commit/push must never auto-trigger pull-bundle creation. The boundary is explicit because these lanes have caused account-routing and safety confusion before.

### P2-B01 — Git Gateway transaction contract

- **Goal:** define the canonical Git transaction object before writing Git behavior.
- **Files likely touched:** `suite/core/contracts/git-transaction.schema.json`; `suite/walls/git_gateway/transactions.py`; `suite/tests/test_phase2_git_gateway_transactions.py`.
- **Files forbidden:** `switchboard/src/**`; `switchboard/switchboard/api.py`; `sysdocs/documentation/2026-05-31-suite-blank-slate-refactor-plan.md`; generated evidence JSON dumps.
- **Inputs:** Phase 1 work/approval/source schemas; canonical plan Git Architecture section; existing Switchboard pull-bundle evidence as read-only examples.
- **Outputs/contracts:** `git_transaction_id`, `project_id`, `repo`, `account_id`, `lane`, `operation`, `input_artifact_refs`, `preflight_status`, `exposure_status`, `approval_ref`, `result_refs`, `rollback_plan`, `created_at`.
- **Acceptance checks:** schema rejects missing account/lane/approval refs; only allowed lanes are `sync`, `commit`, `archive`, `account`; every write-capable operation has a rollback plan.
- **Local tests:** `python3 -m unittest suite.tests.test_phase2_git_gateway_transactions`; rerun `python3 -m unittest suite.tests.test_phase1_governance`.
- **Builder reasoning:** implemented transaction intent only, with no git command path. Lane enum is limited to `sync`, `commit`, `archive`, `account`; sync operations cannot emit commit/push/PR refs; write-capable `commit`, `push`, and `archive` operations require `rollback_plan`. The bric is registered as `suite-phase2-p2-b01-git-transaction-contract` through Switchboard-generated registry evidence.
- **Reviewer note slot:** Pascal approved P2-B01 for commit: scope stayed limited, no UI/API/P2-B02+ behavior landed, the transaction contract is intent-only, write operations require rollback, sync cannot emit commit/push/PR refs, tests passed, and the Switchboard bric registry contains the explicit P2-B01 bric.
- **Rollback/blocker rule:** block all Phase 2 implementation if the transaction schema cannot express pull-bundle and commit lanes separately; rollback by deleting the new Git Gateway contract files before any adapter uses them.

### P2-B02 — Account routing and identity preflight

- **Goal:** make account/repo identity explicit before any local or GitHub write path.
- **Files likely touched:** `suite/core/contracts/git-account.schema.json`; `suite/walls/git_gateway/accounts.py`; `suite/tests/test_phase2_git_account_routing.py`.
- **Files forbidden:** credential files, `.env*`, `.ssh/**`, GitHub token stores, UI account pickers, remote login scripts.
- **Inputs:** repo target, local git config read-only output, approved source record for repo/project, human-selected account id.
- **Outputs/contracts:** account route record with `account_id`, `provider`, `repo_allowlist`, `permission_mode`, `identity_check`, `human_selected`, and `preflight_status`.
- **Acceptance checks:** commit lane refuses unknown account; account cannot be inferred from stale config alone; repo mismatch fails; no secret values are stored.
- **Local tests:** `python3 -m unittest suite.tests.test_phase2_git_account_routing`.
- **Builder reasoning:** implemented the account gate as supplied-evidence validation only: no `gh`, git, network, filesystem, token-store, or remote mutation path exists. The route requires known account id, allowlisted repo, human-selected verified identity for passed/write paths, matching remote repo authority, authenticated-account evidence, and operation-specific permission (`commit` does not authorize `push`). Secret-like strings in any route field and credential-bearing remotes are rejected before any transaction can use the route.
- **Reviewer note slot:** `Reviewer note: pending final reviewer check after local registration/tests.`
- **Rollback/blocker rule:** block write lanes if identity preflight is ambiguous; rollback by disabling account adapter and falling back to read-only Git inspection.

### P2-B03 — Pull bundle sync lane

- **Goal:** preserve pull-bundle safety as a read/package/review lane, not a commit lane.
- **Files likely touched:** `suite/walls/git_gateway/sync_lane.py`; `switchboard/switchboard/pull_bundle_adapter.py`; `suite/tests/test_phase2_pull_bundle_sync_lane.py`.
- **Files forbidden:** `switchboard/src/**`; direct push/commit helpers; generated `pull-bundle-history.json` rewrites except through a generator-backed fixture.
- **Inputs:** existing Switchboard pull-bundle manifests/history, source registry allowlist, project id, exposure scan result.
- **Outputs/contracts:** pull bundle artifact ref, exposure findings ref, source package manifest, Git transaction with lane `sync` and no commit result.
- **Acceptance checks:** sync lane cannot call commit/push; output has source refs and exposure status; private/blocked source records are excluded unless approved.
- **Local tests:** `python3 -m unittest suite.tests.test_phase2_pull_bundle_sync_lane`.
- **Builder/reviewer note:** contract-only adapter: no file IO, no real bundle creation, no git/gh, sync transaction only, private/blocked source filtering; LOC before registration was +398 including this plan file and excluding heartbeat; Schrodinger approved.
- **Rollback/blocker rule:** block if pull bundle generation mutates repo state or stages files; rollback by disabling the `sync_lane` adapter and keeping existing read-only bundle command.

### P2-B04 — GitHub commit/PR lane separation

- **Goal:** create a separate commit lane that starts from approved work evidence, not from source packaging side effects.
- **Files likely touched:** `suite/walls/git_gateway/commit_lane.py`; `suite/core/contracts/git-commit-request.schema.json`; `suite/tests/test_phase2_commit_lane.py`.
- **Files forbidden:** pull-bundle adapter internals except typed input refs; remote archive/delete scripts; UI push buttons; broad `api.py` route accretion.
- **Inputs:** approved work item, completion evidence, approval event, account route, explicit diff/artifact refs, human push/PR gate.
- **Outputs/contracts:** commit request, preflight diff summary, allowed file list, result commit/PR refs, rollback plan.
- **Acceptance checks:** commit lane refuses pending/rejected work; refuses unapproved generated dumps; refuses forbidden paths; can prepare commit without pushing.
- **Local tests:** `python3 -m unittest suite.tests.test_phase2_commit_lane`.
- **Builder/reviewer note:** validation-only commit/PR intent lane; no pull-bundle side effect, no git/gh execution, rollback required for commit/push, PR request creates no transaction; Avicenna approved at 398 LOC.
- **Rollback/blocker rule:** block push/PR if commit request does not point to an approval ref; rollback by reverting only the commit-lane adapter.

### P2-B05 — No pull+push back-to-back gate

- **Goal:** enforce the human gate between sync lane artifacts and commit/push lane operations.
- **Files likely touched:** `suite/walls/git_gateway/gates.py`; `suite/tests/test_phase2_git_lane_gates.py`; optional `suite/core/contracts/git-human-gate.schema.json`.
- **Files forbidden:** any code path that auto-stages bundle output; scheduler/daemon hooks; UI automation that chains buttons.
- **Inputs:** previous Git transaction, current requested lane, approval gate record, source exposure status.
- **Outputs/contracts:** lane transition decision: `allowed`, `blocked`, `requires_human_gate`, with reason and evidence refs.
- **Acceptance checks:** `sync -> commit`, `sync -> push`, and `commit -> sync` are blocked without explicit human gate; same-lane read-only inspection remains allowed.
- **Local tests:** `python3 -m unittest suite.tests.test_phase2_git_lane_gates`.
- **Builder/manager note:** implemented as pure validation with no git/gh/subprocess/network/file IO path; added explicit `not_requested` gate status and blocked write-shaped sync metadata so pull-bundle evidence cannot launder commit/push claims. External review waits until the end-of-backend pass.
- **Rollback/blocker rule:** block all Git write operations if gate checks are not central; rollback by disabling write lanes while retaining read-only Git Gateway inspection.

### P2-B06 — Git Gateway compatibility adapter for Switchboard

- **Goal:** let Switchboard call Git Gateway through a thin adapter without bloating Switchboard API.
- **Files likely touched:** `switchboard/switchboard/git_gateway_adapter.py`; `suite/walls/git_gateway/__init__.py`; `suite/tests/test_phase2_switchboard_git_adapter.py`.
- **Files forbidden:** `switchboard/src/**`; unrelated Switchboard collectors; full `switchboard/switchboard/api.py` rewrite; new dashboard flows.
- **Inputs:** Git transaction service, existing Switchboard repo/pull-bundle routes as read-only compatibility targets.
- **Outputs/contracts:** small adapter methods: inspect repo, create sync transaction, prepare commit request, read transaction status.
- **Acceptance checks:** adapter imports wall code without circular ownership; no UI-facing model expansion; old behavior remains readable behind compatibility wrapper.
- **Local tests:** `python3 -m unittest suite.tests.test_phase2_switchboard_git_adapter`.
- **Builder/reviewer note:** implemented as a thin adapter only: supplied repo evidence inspection, pull-bundle sync package creation through existing adapter, commit-request preparation through P2-B04, and transaction status readback. No UI/API route, no git/gh/subprocess/network/file IO path, no circular ownership; Sagan approved and the sync no-side-effect coverage was added.
- **Rollback/blocker rule:** block if adapter grows into a new god-module; rollback by reverting adapter file and keeping Switchboard existing paths untouched.

## 5. Phase 3 backend checklist: Palimpsest sources and AI/raw-word ingestion

Phase goal: make Palimpsest the source/evidence memory root with source registry integration, raw-word preservation, Apple Notes text lane, AI conversation ingestion, complaint-pattern extraction, lineage, privacy, and prompt-use gates. This phase is not a chatbot feature and not a raw transcript dumping path.

### P3-B01 — Palimpsest source registry bridge

- **Goal:** bridge existing Palimpsest source-state records into Suite source records without moving raw data.
- **Files likely touched:** `suite/walls/source_registry/palimpsest_bridge.py`; `suite/core/contracts/palimpsest-source-map.schema.json`; `suite/tests/test_phase3_palimpsest_source_bridge.py`.
- **Files forbidden:** raw Palimpsest source files; generated RAG chunks; UI timeline redesign; broad source crawlers.
- **Inputs:** `palimpsest/sources/source-state-v1.json`, Palimpsest source manifests, Phase 1 `source-record.schema.json`.
- **Outputs/contracts:** source map records with `source_record_id`, Palimpsest source id/path ref, privacy, exposure, sync status, lineage refs, prompt-use policy.
- **Acceptance checks:** ready/manual/partial/blocked lanes map deterministically; blocked/private lanes are default-excluded; no raw text copied into git-safe records.
- **Local tests:** `python3 -m unittest suite.tests.test_phase3_palimpsest_source_bridge`.
- **Builder/reviewer note:** implemented as supplied-record mapping only: deterministic Suite source ids, Palimpsest id/path refs, lineage refs, privacy/exposure/sync/prompt-use normalization, and raw text field rejection. Erdos approved; stdlib JSON parse and 56-test slice passed.
- **Rollback/blocker rule:** block if mapping requires changing raw Palimpsest files; rollback by deleting only the bridge and schema.

### P3-B02 — Apple Notes and raw-word preservation lane

- **Goal:** preserve exact words from Apple Notes/text exports as private source refs while emitting only reviewed summaries to builders.
- **Files likely touched:** `suite/core/contracts/raw-source-ref.schema.json`; `suite/walls/source_registry/raw_preservation.py`; `suite/tests/test_phase3_raw_word_preservation.py`.
- **Files forbidden:** Apple Notes background sync; inline images/attachments; binary media import; raw private note dumps in committed markdown.
- **Inputs:** approved text export path/ref, source owner, project id, privacy policy, manual-review gate.
- **Outputs/contracts:** raw source ref with private storage pointer, summary ref placeholder, lineage hash, prompt-use policy `manual_review` or `private_no_prompt` by default.
- **Acceptance checks:** exact raw text can be referenced but not copied into builder context; missing media is recorded as omitted/gated, not inferred; summaries require reviewer approval.
- **Local tests:** `python3 -m unittest suite.tests.test_phase3_raw_word_preservation`.
- **Builder/reviewer note:** implemented as a ref-only compatibility bridge from existing Switchboard task rows into Suite work/completion/approval records. Completed rows require matching approved completion plus approval events; missing `task-list.md` is regenerated from bridge records, not guessed; no file IO, no direct ledger edits, no duplicate completion ledger. Curie approved. LOC 334.
- **Rollback/blocker rule:** block if any implementation tries to sync live Notes or commit raw/private content; rollback by removing raw preservation adapter and keeping source refs external.

### P3-B03 — Lineage, privacy, and prompt-use enforcement

- **Goal:** centralize source eligibility so context assembly and ingestion cannot bypass privacy policy.
- **Files likely touched:** `suite/walls/source_registry/policy.py`; `suite/core/contracts/source-policy-decision.schema.json`; `suite/tests/test_phase3_source_policy.py`.
- **Files forbidden:** ad hoc privacy filters in Switchboard or Palimpsest adapters; prompt builders that read raw files directly.
- **Inputs:** source records, approval events, project id, requested use: `default_context`, `summary`, `raw_review`, `migration`, or `public_projection`.
- **Outputs/contracts:** policy decision with `allowed`, `denied_reason`, `required_gate`, `source_refs`, `lineage_refs`, `redaction_mode`.
- **Acceptance checks:** private/manual/blocked sources are denied by default; G5-only sources require CEO gate; every allowed snippet has source ref and why-included reason.
- **Local tests:** `python3 -m unittest suite.tests.test_phase3_source_policy`.
- **Builder/reviewer note:** implemented as a pure policy decision wall with no raw file reads and no raw text/content fields. Private/manual/blocked and raw review require G5 before use; public projection is public-only; allowed snippets include source refs, lineage refs, and why-included text. Jason blocked duplicate refs against schema `uniqueItems`; fixed with duplicate denial and regression test. Newton's remaining block used an invalid test path; canonical clean-layout test command passed with `PYTHONPATH=archive/2026-06-04-root-cleanup/agent-ops:switchboard:palimpsest`. LOC 397.
- **Rollback/blocker rule:** block downstream context/ingest brics if this policy layer is not the only eligibility path; rollback by disabling adapters that bypass it.

### P3-B04 — AI conversation ingestion lanes

- **Goal:** model ChatGPT, Claude, and Codex conversations as source lanes with manifests, rejects, counts, and privacy gates.
- **Files likely touched:** `suite/core/contracts/ai-conversation-source.schema.json`; `suite/walls/source_registry/ai_conversation_ingest.py`; `palimpsest/source_ingest/ai_conversations.py`; `suite/tests/test_phase3_ai_conversation_ingest.py`.
- **Files forbidden:** chat UI features; public RAG dumps; raw transcript commits; provider-specific secrets; broad downloads scanning unapproved folders.
- **Inputs:** approved export/session refs, provider type, project id, parser status, source policy decision.
- **Outputs/contracts:** per-provider manifest with discovered, parsed, rejected, blocked, ingested, earliest/latest timestamp, parser version, lineage hash, privacy mode.
- **Acceptance checks:** non-chat sidecar files become rejects; zero-ingest closeout is invalid when parseable exports exist; every record has provider/source path/parser status.
- **Local tests:** `python3 -m unittest suite.tests.test_phase3_ai_conversation_ingest`.
- **Builder/reviewer note:** implemented as metadata-only manifest helpers: supplied export/session refs and conversation metadata rows only; sidecars rejected, raw transcript/content/messages blocked, parseable rows require an allowed source policy decision, and Suite `source_...` ids are enforced separately from artifact refs. Hubble approved after this boundary fix. LOC 400.
- **Rollback/blocker rule:** block if ingestion cannot reconcile counts; rollback by deleting only generated manifests/chunks and keeping raw export refs untouched.

### P3-B05 — Complaint and correction pattern ingestion

- **Goal:** preserve Pratik complaints/corrections as source truth and extract recurring anti-patterns into compact operational records.
- **Files likely touched:** `suite/core/contracts/complaint-pattern.schema.json`; `suite/walls/source_registry/complaint_patterns.py`; `agent-ops/MISTAKES.md` adapter tests only if approved; `suite/tests/test_phase3_complaint_patterns.py`.
- **Files forbidden:** rewriting raw complaints into sanitized requirements; duplicate mistake ledgers; direct hand edits to canonical `MISTAKES.md` unless delegated/approved.
- **Inputs:** AI conversation source records, Agent Ops mistake ledger refs, raw source refs, reviewer-approved extraction rules.
- **Outputs/contracts:** pattern records with raw source refs, summary, affected root, bloat/loop/autonomy/privacy label, recommended guardrail, confidence, reviewer id.
- **Acceptance checks:** every pattern cites source refs; profanity or frustration is preserved in raw refs and not silently laundered; no pattern becomes a task without work ledger entry.
- **Local tests:** `python3 -m unittest suite.tests.test_phase3_complaint_patterns`.
- **Builder/reviewer note:** implemented as compact metadata extraction from supplied candidates only. Raw complaint language is preserved by `raw_source_refs`, while emitted `summary` and `recommended_guardrail` reject raw venting markers; forbidden raw payload keys are rejected even when empty; source refs, raw refs, reviewer id, strict label, confidence, duplicates, and task/work-ledger gate are enforced. Archimedes approved. LOC 382.
- **Rollback/blocker rule:** block if extraction creates a second mistake ledger; rollback by deleting pattern projections and keeping source refs.

### P3-B06 — Palimpsest evidence and RAG compatibility adapter

- **Goal:** keep existing Palimpsest evidence/RAG value while making it subordinate to source registry policy.
- **Files likely touched:** `palimpsest/source_ingest/suite_source_registry_adapter.py`; `suite/walls/source_registry/palimpsest_rag_policy.py`; `suite/tests/test_phase3_palimpsest_rag_adapter.py`.
- **Files forbidden:** RAG chunk dumps in repo; timeline UI redesign; Palimpsest-as-bric-registry paths; remote operations.
- **Inputs:** Palimpsest timeline schema, RAG source manifest, source registry policy decisions, lineage refs.
- **Outputs/contracts:** redacted summary projection refs, retrieval eligibility manifest, reject/block ledger with reasons.
- **Acceptance checks:** retrieval uses summaries/refs, not raw dumps; blocked `.47` and private sources remain blocked; Switchboard registry facts are references only.
- **Local tests:** `python3 -m unittest suite.tests.test_phase3_palimpsest_rag_adapter`.
- **Builder/reviewer note:** implemented as redacted retrieval eligibility rows and manifest from supplied SourceRecords plus P3-B03 policy decisions. Missing/denied policy, duplicate decisions, missing summaries, and raw-review redaction are blocked. Hubble approved; no source tree scanning, chunks, raw text, or Switchboard registry truth copying. LOC 338.
- **Rollback/blocker rule:** block if RAG path can bypass source registry policy; rollback by disabling adapter and retaining existing Palimpsest manifests read-only.

### P3-B07 — Source reconciliation and migration proof

- **Goal:** prove migrated source records reconcile with existing Palimpsest/Agent Ops evidence before Phase 4 consumes them.
- **Files likely touched:** `suite/walls/source_registry/reconcile.py`; `suite/projections/generated/source-reconciliation.json`; `suite/tests/test_phase3_source_reconciliation.py`.
- **Files forbidden:** hand-authored reconciliation JSON; generated dumps without generator metadata; archive/delete actions.
- **Inputs:** source records, bridge outputs, AI ingest manifests, complaint patterns, Palimpsest source manifests.
- **Outputs/contracts:** generated reconciliation report with counts by source type, privacy, prompt-use policy, rejects, blockers, stale refs, generator metadata.
- **Acceptance checks:** counts reconcile or explain rejects; blocked/private default-deny counts are visible; report regeneration is deterministic.
- **Local tests:** `python3 -m unittest suite.tests.test_phase3_source_reconciliation`; `git diff --check`.
- **Builder/reviewer note:** implemented as deterministic in-memory reconciliation only, with no generated JSON report committed. Supplied source records/maps, AI ingest manifests, complaint pattern records, and retrieval manifests/rows produce counts, sorted refs, missing/stale refs, rejects, blockers, and stable `input_hash`; raw payload keys are rejected even when empty. Chandrasekhar approved. LOC 398.
- **Rollback/blocker rule:** block Phase 4 dynamic context if reconciliation is stale or hand-edited; rollback by deleting generated report and regenerating from canonical source records.

## 6. Phase 4 backend checklist: Switchboard control and canonical backend paths

Phase goal: make Switchboard a thin project/runtime/git/control backend over Suite walls, not a single backend for every suite concern. Agent control means bounded state, approvals, task routing, and evidence. It does **not** mean hidden autonomous dashboard commands.

### P4-B01 — Switchboard backend ownership split

- **Goal:** split Switchboard API ownership into thin backend routers/adapters over Suite walls.
- **Files likely touched:** `switchboard/switchboard/api_routes/`; `switchboard/switchboard/api.py` only as routing shim; `suite/tests/test_phase4_switchboard_api_boundaries.py`; existing Switchboard backend tests as regression seeds.
- **Files forbidden:** new UI panels; broad React client/type rewrites; collector god-file expansion; generated evidence as endpoint truth.
- **Inputs:** Phase 1 governance walls, Phase 2 Git Gateway adapter, Phase 3 source registry policy, existing Switchboard API route inventory.
- **Outputs/contracts:** route ownership map for manager state, project registry, runtime health, bric registry, Git Gateway, pull-bundle safety, and context packet status.
- **Acceptance checks:** `api.py` is a shim, not a mixed feature landfill; every route maps to one wall/adapter owner; old endpoints have compatibility/deprecation map.
- **Local tests:** `python3 -m unittest suite.tests.test_phase4_switchboard_api_boundaries`; existing `switchboard` backend tests that still apply.
- **Builder/reviewer note:** implemented as pure metadata under `switchboard/switchboard/api_routes/ownership.py` plus schema/test only. No `api.py` rewrite, UI work, web framework, filesystem, or evidence read path. Every required route key maps to one owner/wall/adapter; generated evidence cannot be endpoint truth; legacy endpoints are compatibility/deprecated. Planck approved. LOC 323.
- **Rollback/blocker rule:** block if route split requires UI redesign; rollback by restoring old API shim while leaving wall contracts intact.

### P4-B02 — Dynamic project injection and context assembler

- **Goal:** assemble project-scoped context from project id, work item, bric scope, source policy, approval state, and current ledger refs.
- **Files likely touched:** `suite/walls/context_assembler/assembler.py`; `suite/core/contracts/context-packet.schema.json`; `switchboard/switchboard/context_adapter.py`; `suite/tests/test_phase4_context_assembler.py`.
- **Files forbidden:** static keyword-only prompt tables as authority; raw transcript injection; UI prompt panels; direct Palimpsest raw file reads.
- **Inputs:** project id, active work item, bric id, source policy decisions, approval records, complaint pattern summaries, mistake guardrails.
- **Outputs/contracts:** context packet with source refs, why-included reasons, privacy mode, budget tier, omitted/blocked source list, generated metadata.
- **Acceptance checks:** blocked/private raw sources are excluded; packet is deterministic for same inputs; every included snippet has lineage and reason; packet is not durable truth.
- **Local tests:** `python3 -m unittest suite.tests.test_phase4_context_assembler`; rerun Phase 3 source policy tests.
- **Builder/reviewer note:** implemented as a reference-only context packet assembler plus thin Switchboard adapter. Packet uses supplied work item, bric id, source policy decisions, approval refs, complaint pattern summaries, and guardrail refs; `durable_truth` is false; raw/private sources are omitted by default; included sources require at least one summary, policy, or lineage ref. Anscombe approved. LOC 393.
- **Rollback/blocker rule:** block if context assembler can include raw private text by default; rollback to existing hook context compatibility wrapper.

### P4-B03 — Bric registry v2 adapter

- **Goal:** make bric registry records explicit implementation units with semantic fields proposed by agents and computed fields owned by software.
- **Files likely touched:** `suite/core/contracts/bric.schema.json`; `switchboard/switchboard/brics/registry_v2.py`; `switchboard/switchboard/bric_registry_adapter.py`; `suite/tests/test_phase4_bric_registry.py`.
- **Files forbidden:** Agent Ops as bric registry; Palimpsest as bric registry; hand-written computed fields; Bric Board UI changes.
- **Inputs:** existing Switchboard bric registry generator, work ledger records, approval ledger records, Git commit refs, source refs.
- **Outputs/contracts:** bric records with id, owner, wall id, project id, intent, inputs, outputs, allowed/forbidden paths, tests, evidence refs, approval gate, rollback plan, drift budget, status.
- **Acceptance checks:** bric cannot be registered without tests and rollback; agents cannot write computed fields; old registry rows migrate through adapter with lineage.
- **Local tests:** `python3 -m unittest suite.tests.test_phase4_bric_registry`.
- **Builder/reviewer note:** implemented as stdlib in-memory v2 registry and compatibility adapter. Agent semantic fields are validated; computed fields are rejected from input; fingerprint is deterministic; tests and rollback are mandatory; legacy rows migrate with lineage; no evidence read/write or second ledger. Planck approved. LOC 400.
- **Rollback/blocker rule:** block if registry becomes a second task ledger; rollback by disabling v2 projection and reading v1 generator output read-only.

### P4-B04 — Task ledger bridge to Suite work ledger

- **Goal:** keep Switchboard task-ledger compatibility while moving intended/completed work truth to Suite work and approval ledgers.
- **Files likely touched:** `switchboard/switchboard/task_ledger_adapter.py`; `suite/walls/work_ledger/switchboard_bridge.py`; `suite/tests/test_phase4_task_ledger_bridge.py`.
- **Files forbidden:** direct edits to `switchboard/switchboard/local/tasks-completed.md`; duplicate `task-list.md`; new standalone completion ledgers.
- **Inputs:** Phase 1 work items, completion events, approval events, existing Switchboard `tasks-completed.md` rows as migration candidates.
- **Outputs/contracts:** bridge records mapping old ledger rows to work/completion/approval records with migration status and rejects.
- **Acceptance checks:** no completed row projects without approved approval event; missing old `task-list.md` is regenerated, not guessed; old ledger remains readable.
- **Local tests:** `python3 -m unittest suite.tests.test_phase4_task_ledger_bridge`; rerun `python3 -m unittest suite.tests.test_phase1_governance`.
- **Builder/reviewer note:** implemented as an in-memory action gate wall plus thin Switchboard adapter. Protected actions cannot downgrade gates through request `required_gate`, gate maps, or mixed `action_type`/`operation`; destructive/source/git risk wins classification. Completion requires independent approval, G5 requires CEO, and git/source/destructive actions fail closed without approval. Bacon blocked two downgrade paths; both fixed; Lamport approved. LOC 382.
- **Rollback/blocker rule:** block if old ledger migration loses evidence refs; rollback by disabling bridge and keeping old ledger read-only.

### P4-B05 — Approval gate enforcement in Switchboard actions

- **Goal:** require Suite approval gates before Switchboard exposes completion, Git write, source expansion, or destructive operations.
- **Files likely touched:** `switchboard/switchboard/approval_adapter.py`; `suite/walls/approval_ledger/action_gates.py`; `suite/tests/test_phase4_switchboard_approval_gates.py`.
- **Files forbidden:** UI-only confirmation as approval truth; hidden bypass flags; manager self-approval paths.
- **Inputs:** action request, work item, completion event, approval event, G5 gate requirement map, Git/source policy decisions.
- **Outputs/contracts:** action decision with `allowed`, `blocked`, `required_gate`, `approval_ref`, `reviewer_id`, and evidence refs.
- **Acceptance checks:** completion requires independent reviewer; G5 actions require CEO role; Git write/source expansion/destructive ops fail closed without approval.
- **Local tests:** `python3 -m unittest suite.tests.test_phase4_switchboard_approval_gates`.
- **Builder/reviewer note:** implemented as a thin backend mutation validator over Phase 1 canonical edit rules. It returns blocked decisions rather than crashing on malformed approvals, rejects broad generated projection paths, requires exact generated projection allowlist plus `generated_by`, and requires reviewer notes for contract/canonical-editor path classes. Dijkstra blocked two malformed/broad cases; Sartre approved after fixes. LOC 219.
- **Rollback/blocker rule:** block if any Switchboard action can mark done or write remote state without approval; rollback by disabling action endpoint and keeping read-only state.

### P4-B06 — Canonical edit path for backend mutations

- **Goal:** route backend ledger/projection mutations through the canonical editor boundary instead of ad hoc file writes.
- **Files likely touched:** `suite/walls/canonical_editor/backend_paths.py`; `switchboard/switchboard/canonical_edit_adapter.py`; `suite/tests/test_phase4_canonical_edit_path.py`.
- **Files forbidden:** widening canonical editor allowlist without reviewer approval; raw protected source blocks; secret-like payloads; broad generated directories.
- **Inputs:** edit candidate, allowed path class, before/after text, work item, approval ref, source refs.
- **Outputs/contracts:** validated edit decision, normalized path, rejected reason, generated projection write request when applicable.
- **Acceptance checks:** unsafe paths rejected; raw protected ranges rejected; generated projections can only be written by generator outputs; allowlist growth has reviewer note.
- **Local tests:** `PYTHONPATH=archive/2026-06-04-root-cleanup/agent-ops:switchboard:palimpsest pytest switchboard/suite/tests/test_phase4_canonical_edit_path.py -q`; `PYTHONPATH=archive/2026-06-04-root-cleanup/agent-ops:switchboard:palimpsest pytest archive/2026-06-04-root-cleanup/agent-ops/suite/tests -q`; `PYTHONPATH=archive/2026-06-04-root-cleanup/agent-ops:switchboard:palimpsest pytest switchboard/suite/tests -q`; `PYTHONPATH=archive/2026-06-04-root-cleanup/agent-ops:switchboard:palimpsest pytest -q` (147 passed).
- **Builder/reviewer note:** tightened the canonical edit allowlist only for required backend mutation files (`switchboard_bridge.py`, `backend_paths.py`) and mapped generated-projection allowlist failures to explicit reject reasons before generic allowlist messages. Dijkstra rejected earlier malformed broad-path behavior; Sartre approved after the adapter-shim fix. LOC 10 on this commit.
- **Rollback/blocker rule:** block if canonical editor becomes a free-bloat pass; rollback by restoring Phase 1 allowlist and disabling new backend mutation adapter.

### P4-B07 — Switchboard agent-control state, not hidden autonomy

- **Goal:** represent agent task routing/control evidence without giving Switchboard silent autonomous command authority.
- **Files likely touched:** `suite/core/contracts/agent-control-state.schema.json`; `switchboard/switchboard/agent_control_adapter.py`; `suite/tests/test_phase4_agent_control_state.py`.
- **Files forbidden:** dashboard command harnesses; background agent spawn daemons; Chrome/tab automation; UI control panels; hidden scheduler actions.
- **Inputs:** work item, bric record, approval state, assigned role, source/context packet refs, human gate state.
- **Outputs/contracts:** agent control state with `assigned_role`, `allowed_actions`, `blocked_actions`, `requires_human_gate`, `context_packet_ref`, `ledger_refs`, `last_evidence_ref`.
- **Acceptance checks:** blocked actions are explicit; no action executes merely because state exists; agents cannot self-promote scope; old polluted agent contexts are not reused for new work.
- **Local tests:** `python3 -m unittest suite.tests.test_phase4_agent_control_state`.
- **Builder/reviewer note:** implemented as compatibility tests only. It proves backend route ownership covers old consumers, generated evidence is not endpoint truth, old `tasks-completed.md` rows migrate or reject through P4-B04, and no UI/generated client files are part of the backend pass. Noether approved. LOC 85.
- **Rollback/blocker rule:** block if adapter can launch/control agents without explicit approval; rollback by making the endpoint read-only evidence state.

### P4-B08 — Backend compatibility and UI freeze verification

- **Goal:** verify backend contract changes without treating UI as the design source.
- **Files likely touched:** `suite/tests/test_phase4_backend_compatibility.py`; compatibility fixtures; minimal generated OpenAPI/client artifacts only if backend tests require them.
- **Files forbidden:** new UI features; new panels; layout polish; UI-driven model invention; hand-mirrored broad TypeScript sprawl.
- **Inputs:** route ownership map, contract schemas, old endpoint deprecation map, existing UI consumer inventory.
- **Outputs/contracts:** compatibility report showing old consumers that still work, consumers parked, and endpoints removed/gated.
- **Acceptance checks:** backend tests pass before UI compatibility checks; generated clients come from contracts; no UI file changed unless explicitly listed as minimal consumer repair.
- **Local tests:** `python3 -m unittest suite.tests.test_phase4_backend_compatibility`; existing Switchboard frontend tests only after backend contracts pass.
- **Reviewer note slot:** `Reviewer note: _pending_`.
- **Rollback/blocker rule:** block if UI changes imply new backend truth; rollback UI compatibility edits and keep backend contracts under review.

## 7. Phase sequencing and merge gates

1. **Phase 2 must land before Phase 3 consumes Git metadata.** Source sync and commit lanes must be split first.
2. **Phase 3 must land before Phase 4 dynamic context.** Switchboard context cannot safely inject sources until Palimpsest/source registry policy exists.
3. **Phase 4 must land backend-first.** UI compatibility is last and minimal.
4. **Every phase must preserve Phase 1 tests.** `python3 -m unittest suite.tests.test_phase1_governance` remains a required regression command.
5. **Every phase must preserve the canonical plan.** The canonical plan is review evidence, not an implementation scratchpad.
6. **Every phase must produce reviewable commits.** One bric or tightly coupled bric cluster per commit. No kitchen-sink backend mega-commit; the goal is to avoid recreating the original bloat pattern.

## 8. Reviewer closeout checklist for future commits

Reviewers should reject a future implementation commit if any answer is missing.

- Which bric id is implemented?
- Which source-of-truth record authorized it?
- Which files were touched, and are forbidden files untouched?
- Which schema/contract changed?
- Which tests prove the boundary?
- Does any generated artifact pretend to be source truth?
- Did any UI change create backend scope?
- Did any approval state move to done without an independent reviewer?
- Did any pull-bundle path chain into commit/push?
- Did any raw/private source enter builder context by default?
- Is rollback mechanical and documented?
- Did Codex run tests locally and include evidence?

## 9. Exact handoff instruction

Codex will implement and test locally after Phase 1. GPT Pro should review future commits only. Claude/GPT may plan, critique, and approve/reject; they must not silently become builders in this backend phase lane. Current UIs remain frozen and may be rebuilt later by Claude UI agents after backend contracts are stable.

## 10. 2026-06-01 Round 2 Fix Notes

- `85c7e76` hardened G5/private-source approvals because the first-pass reviewers found partial approval-shaped mappings could unlock private/raw context. Source policy and context assembly now require full `ApprovalEvent` validation.
- `0693ff6` rejects duplicate completion and approval ids before old Switchboard task rows are projected, because dict indexing was silently overwriting duplicate event ids.
- `c13b9d3` aligns `task-list.json` metadata with `task-list.md`, because the JSON companion was hashing empty events while the Markdown projection hashed real inputs.
- `a58e1f8` refreshes registry truth: 22 code-backed brics plus 1 branch event, computed `depends_on`, `used_by`, and data-flow edges, and no product-code row without evidence path.
- `ce7bf47` adds namespace and cross-root integration tests so Agent Ops, Palimpsest, and Switchboard reuse shared `suite.*` contracts without duplicate module paths.
- `32420c1` trims `git_gateway/accounts.py` to exactly 250 lines to keep the bloat guard active before second review.
- Verification after the fixes: Agent Ops 12 passed, Palimpsest 47 passed, Switchboard 95 passed, full clean-layout suite 154 passed. Old-remnant smoke covered ChatGPT export metadata, Desktop meeting video ref, Twit manifest ref, local twit repo pull-package metadata, and old task-ledger sample rows without committing raw payloads.
- `warning-closeout` closes Claude round-2 WARNs before UI prompts: Phase 1 has `member_paths[]`, Git Gateway keeps an intentional facade package, account-routing IO wording is restored, and action-gate style is less compressed. Full clean-layout suite now reports 155 passed.
