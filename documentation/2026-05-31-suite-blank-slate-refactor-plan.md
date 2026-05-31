# Suite Blank-Slate Refactor Review and Phase 1 Build Plan

Verified repository: `Pratikreddy/suite`
Verified commit: `be28c4c4f818830a3bec54e8f243cd0ef0af0e0f`
Branch target: `phase-1-build`
Review mode: repo-first, no historical Switchboard phase continuation
Date: 2026-05-31 IST

## Evidence Anchors

This plan treats the current repo as evidence, not as a contract to preserve every surface.

Primary evidence used:

- `docs/GPT_PRO_HANDOFF.md`: explicit mandate for a from-scratch backend refactor, backend/API first, no old phase continuation, UI freeze, and source-of-truth order.
- `docs/ARCHITECTURE_RUNTIME_MAP.md`: root roles, runtimes, entry points, stores, generated evidence, cross-root contracts, and dependency gaps.
- `docs/KEEP_KILL_UNSURE.md`: keep/kill/unsure dossier for Agent Ops, Switchboard, Palimpsest, and cross-system concerns.
- `agent-ops/canonical-edits/suite-edit-log.jsonl`: canonical log-first instruction, commit-vs-pull distinction, approval/state records, and current GPT Pro handoff history.
- `agent-ops/tools/canonical_editor.py`: current deterministic editor candidate and approval validation.
- `agent-ops/tools/agent_ops_intake.py`: deterministic Agent Ops intake and manager mirror model.
- `switchboard/switchboard/api.py`: current API surface mixing runtime, project, pull-bundle, git, GitHub backup, bric board, and entity CRUD.
- `switchboard/switchboard/bricks/registry.py`: current deterministic bric accounting and agent/software authority split.
- `switchboard/switchboard/hooks/context.py`: current static/keyword context packet builder.
- `palimpsest/sources/source-state-v1.json`, `palimpsest/rag/rag-source-manifest.json`, and `palimpsest/timeline/timeline-record-schema.json`: current source, AI ingest, privacy, prompt-use, and evidence schemas.
- `switchboard/switchboard/local/tasks-completed.md`: current completion ledger format and Switchboard update gate.

Important evidence limitation: in this verified commit, `tasks-completed.md` is present under `switchboard/switchboard/local/tasks-completed.md`, but I did not find a tracked `task-list.md` under the likely Switchboard local paths or by package-wide text search. The future architecture below still defines `task-list.md` because the operating model says it exists, but treats it as an omitted/external current source until migrated into the unified work ledger.

---

## 1. Executive Verdict

### Architectural health

Current health is **salvageable but not healthy**.

The repo contains valuable machinery:

- Agent Ops has deterministic intake and canonical edit candidates.
- Switchboard has executable backend code, a task-ledger collector, runtime/node flows, pull-bundle safety concepts, and deterministic bric accounting.
- Palimpsest has stronger source-state and privacy modeling than the other roots.
- The handoff docs already correctly say not to continue the old phase path.

The problem is that these strengths are not arranged under one authority model. They overlap. Each root has local truth, generated truth, manager truth, and projection truth. That makes the system feel productive while silently spreading authority across files, generated artifacts, UI panels, and agent-written plans.

### Main causes of failure

1. **No Suite-level ownership contract**
   - Agent Ops, Switchboard, and Palimpsest each contain partial governance.
   - Switchboard owns bric registry facts, Agent Ops owns manager/source-language records, and Palimpsest owns evidence/source-state, but no root owns the cross-root contract itself.

2. **Generated artifacts became pseudo-truth**
   - The repo has generated evidence files, registries, snapshots, histories, and projections.
   - These are useful only when the generator and refresh command are authoritative.
   - Without generator-first authority, generated files become stale scripture.

3. **Backend scope was shaped by UI and agent accretion**
   - Switchboard API currently exposes many unrelated concerns in one app surface: workspace/service CRUD, runtime actions, node deployment, sync, git pull/push, GitHub backup, pull bundles, exposure review, action locks, bric board, and aliases for companies/projects.
   - That is a symptom of missing walls, not proof those concerns belong in one module.

4. **Git split into two independent systems**
   - One lane packages/syncs project source through pull bundles and node/runtime state.
   - Another lane commits/pushes through GitHub/GitHub CLI account flows.
   - The canonical edit log already records this distinction as a required future projection, which means the split is known but not resolved.

5. **Context injection is not sufficiently project-owned**
   - Current hook context is compact and privacy-aware, but it is mostly keyword/task-context based.
   - It has static task contexts, budget tiers, and optional Palimpsest RAG packet loading.
   - It does not yet resolve a project ownership graph, active bric, source allowlist, approval state, and current project ledger as the primary assembly path.

6. **Agent freedom exceeded governance**
   - The system has rules saying agents may propose semantic fields while software computes factual fields.
   - That idea is correct.
   - It is not yet universal. Builders can still create abstractions, panels, ledgers, and pseudo-contracts faster than governance can reject them.

### Top risks

| risk | impact | immediate mitigation |
| --- | --- | --- |
| Generated state treated as source | stale architecture, false completion | move generated outputs behind projection contracts and regeneration checks |
| Git sync and commit chained accidentally | unsafe pushes, fragmented state | introduce Git Gateway transactions and prohibit auto-chain from pull bundle to commit |
| Canonical editor candidate not made mandatory | approval bypass and ledger drift | Phase 1 makes canonical editor the only writer for work/approval ledgers |
| AI ingest used as prompt dumping | privacy leak and context overload | Palimpsest owns raw AI ingest; context packets carry only approved summaries/source refs |
| Task intent/completion drift | false done state | unify `task-list.md` and `tasks-completed.md` as projections from one work ledger |
| Bric/wall confusion | more abstractions instead of less | bric registry accepts only bounded build units; walls are shared services with owners |
| Switchboard remains god-backend | bloat persists | thin API into wall adapters and contracts before UI work |

---

## 2. Source of Truth Map

### Canonical

| source | owner | authority | notes |
| --- | --- | --- | --- |
| CEO directives and preserved source language | CEO, recorded by Agent Ops | strategic intent and decision truth | Raw text is preserved locally/private where needed. Builders receive cleaned operational prompts. |
| `agent-ops/canonical-edits/suite-edit-log.jsonl` | Suite governance wall | canonical change-intake log for suite manager edits | Current log-first model is correct, but projection must become deterministic and enforced. |
| `agent-ops/AGENT_OPS.md` | Agent Ops | manager state, guardrails, handoffs | Canonical for manager workflow, not for bric facts. |
| `agent-ops/MISTAKES.md` | Agent Ops | operational anti-pattern memory | Canonical for recurring agent mistakes and guardrails. |
| Suite work ledger, new | Suite governance wall | canonical intended/completed work lifecycle | Replaces direct authority of scattered task ledgers. |
| `task-list.md`, as projection | Project owner through Suite work ledger | intended work view | Should no longer be independently canonical. |
| `tasks-completed.md`, as projection | Project owner plus reviewer approval | completed work view | Append-only projection from approved completion events. |
| Switchboard bric registry generator | Switchboard bric wall | canonical bric facts after regeneration | Agents propose semantic rows only; software computes versions, counts, commits, lineage. |
| Palimpsest source-state and timeline schemas | Palimpsest source wall | canonical evidence/source schema | Owns source IDs, privacy, exposure, lineage, sync status, and prompt-use policy. |
| Git commit SHAs | Git Gateway wall | canonical code revision state | Only after work ledger and approval state point at the commit. |

### Derived

| source | derived from | use |
| --- | --- | --- |
| Switchboard Bric Board UI | bric registry JSON | compact bric visibility |
| `switchboard/evidence/brick-registry.json` | task ledgers and generator | bric facts after regeneration |
| `switchboard/evidence/completed-tasks.json` | task completion ledger | machine-readable completion projection |
| frontend API client/types | backend OpenAPI/contracts | UI consumers only |
| Palimpsest `switchboard/evidence` copies | Switchboard redacted projection | references only, not registry authority |
| context packets | source registry, work ledger, mistakes, Palimpsest summaries | prompt input, not durable truth |

### Generated

| source | policy |
| --- | --- |
| `switchboard/evidence/*.json` | generated, must carry generator, inputs, timestamp, and stale policy |
| pull-bundle manifests/history | generated safety evidence, not commit authority |
| scope snapshots/update-gates | generated validation evidence |
| package static/build outputs | not architecture truth |
| hook registries/context packets | generated operational evidence |
| RAG chunks/vector stores | private generated data, outside git unless redacted manifests only |

### Historical

| source | role |
| --- | --- |
| `agent-ops/_archive/` | historical source-language and manager evidence |
| `archives/apple-notes/apple-notes-export.md` | source text export, redacted, historical/current planning evidence depending on record |
| old phase plans | historical evidence only |
| GitHub archive proof manifests | archive/deletion evidence, not backend architecture truth |
| old transcripts/conversations | AI ingest sources after Palimpsest normalization and policy filtering |

### Should be removed, quarantined, or demoted

| source/problem | action |
| --- | --- |
| generated evidence committed without explicit generator contract | quarantine, regenerate, then either ignore or mark generated |
| stale runtime caches used as UI truth | demote to cache, require freshness envelope |
| duplicate/alias API concepts such as workspace/company/project without one entity model | migrate to one Project Ownership model with compatibility aliases only |
| UI panels that imply backend models | freeze, audit as consumers, remove product authority |
| side ledgers created by agents | archive and map to canonical work/source records |
| direct hand edits of factual fields | reject through canonical editor |
| `task-list.md` and `tasks-completed.md` as independent twin truth | replace with one work ledger and deterministic projections |

### Required lifecycle for `task-list.md` and `tasks-completed.md`

New canonical object: `work_item`.

Required fields:

- `work_item_id`
- `project_id`
- `bric_id`, optional until promoted
- `owner`
- `source_record_id`
- `intent`
- `status`: `proposed | approved | active | blocked | review_ready | approved_done | rejected | superseded`
- `approval_gate`
- `evidence_refs`
- `completion_event_id`, optional
- `created_at`, software-owned
- `updated_at`, software-owned

`task-list.md`:

- Projection of all non-terminal work items.
- Shows intended work only.
- Cannot mark work done.
- Owned by project owner and Suite governance wall.
- Generated from canonical work ledger.
- Manual edits rejected except through canonical editor commands.

`tasks-completed.md`:

- Projection of approved completion events.
- Append-only.
- Every row must reference a `work_item_id`, `reviewer_id`, `approval_ref`, and evidence.
- No task appears here merely because a builder says it is done.
- Separate approval is mandatory.

Synchronization rules:

- Every completed item must reference an intended task or an explicit emergency exception.
- Every active task must have zero approved completion events.
- Every superseded task must point to the replacement work item.
- Regeneration produces both files plus machine-readable JSON.
- Drift check fails when hand-written facts differ from generated projection.

---

## 3. Governance Model

### Authority roles

| role | may do | may not do |
| --- | --- | --- |
| CEO | define goals, approve destructive gates, approve ownership changes, final acceptance | be silently converted into low-level scope without read-back |
| Manager | read source, triage, create work items, assign teams, prepare prompts, summarize risk | mark own work done, bypass reviewer, create product code unless explicitly assigned |
| Canonical editor | write canonical logs, validate transitions, block unsafe paths/secrets, regenerate projections | decide product scope or semantic approval |
| Builder | implement approved bric scope, run tests, produce evidence, request review | create new top-level abstractions, mutate ledgers directly, expand scope to compensate for bad architecture |
| Reviewer | compare code to bric contract, approve/reject completion, flag drift | approve own build, ignore missing evidence |
| Agent | perform assigned role with bounded authority | become a source of truth merely by producing markdown |

### Approval gates

| gate | name | required before |
| --- | --- | --- |
| G0 | Source intake | any planning or build action |
| G1 | Ownership classification | any bric creation |
| G2 | Bric contract approval | builder writes code |
| G3 | Build evidence | reviewer sees work |
| G4 | Independent review | completion projection |
| G5 | CEO gate | deletion, remote ops, secrets, broad ingestion, GitHub archive/delete, `.47` |
| G6 | Projection regeneration | UI/manager surfaces show updated facts |
| G7 | Drift audit | merge to main or promotion to canonical |

A task is not done until:

1. the work item is approved,
2. the builder evidence exists,
3. the reviewer is independent,
4. the canonical editor validates the transition,
5. projections regenerate,
6. rollback path is documented.

---

## 4. New Suite Architecture

### Target layout

```text
suite/
  core/
    contracts/
    ids/
    events/
    approvals/
    projections/
  walls/
    source_registry/
    work_ledger/
    approval_ledger/
    canonical_editor/
    context_assembler/
    git_gateway/
    evidence_store/
    artifact_store/
    runtime_registry/
  agent_ops/
    manager_workflows/
    prompts/
    guardrails/
    source_language_refs/
  switchboard/
    project_registry/
    runtime_gateway/
    bric_registry/
    pull_bundle_adapter/
    api/
  palimpsest/
    source_ingest/
    ai_ingest/
    timeline/
    meeting_records/
    decision_records/
    retrieval/
  brics/
    active/
    archived/
  projections/
    generated/
  archive/
    historical/
```

### Ownership diagram

```text
CEO
 |
 v
Suite Governance Wall
 |-- Canonical Editor
 |-- Work Ledger
 |-- Approval Ledger
 |-- Source Registry
 |-- Projection Engine
 |
 +--> Agent Ops
 |     owns manager workflow, prompts, guardrails, source-language references
 |
 +--> Switchboard
 |     owns project registry, runtime state, git/pull-bundle adapters, bric registry projection
 |
 +--> Palimpsest
       owns source ingest, AI ingest, evidence records, timeline, retrieval summaries
```

### Root roles

#### Agent Ops

Keep:

- manager/control-plane role,
- raw source preservation references,
- deterministic intake,
- mistake ledger,
- prompt preparation and manager handoff.

Move out:

- bric registry authority,
- project runtime truth,
- source ingestion storage,
- generated factual fields.

Agent Ops becomes a **manager workflow adapter** over Suite governance walls.

#### Switchboard

Keep:

- project registry,
- runtime/node health,
- pull-bundle safety,
- bric registry generation,
- Git Gateway adapter surface,
- local API for manager state.

Move out:

- global context ownership,
- raw AI conversation capture/storage,
- approval authority,
- manager source-language authority,
- UI-driven backend model creation.

Switchboard becomes the **project/runtime/git operations root**, not the overall truth engine.

#### Palimpsest

Keep:

- evidence reservoir,
- source-state schema,
- timeline schema,
- AI ingest as source lane,
- meeting records,
- RAG/retrieval summaries,
- source privacy/exposure/confidence policy.

Move out:

- bric registry,
- remote operation behavior,
- project runtime ownership,
- raw prompt injection.

Palimpsest becomes the **source and evidence memory root**.

---

## 5. Bric / Wall Refactor

### Bric definition

A bric is a bounded implementation unit.

Required fields:

- `bric_id`
- `owner`
- `wall_id`, if it touches shared services
- `project_id`
- `intent`
- `inputs`
- `outputs`
- `allowed_paths`
- `forbidden_paths`
- `tests`
- `evidence_refs`
- `approval_gate`
- `rollback_plan`
- `drift_budget`
- `status`

A bric is not:

- a vague feature area,
- a UI panel,
- a generated JSON row by itself,
- a plan document,
- a reason to invent a new service.

### Wall definition

A wall is a shared reusable boundary service.

Walls:

- have one owner,
- expose contracts,
- serve multiple brics,
- prevent duplicate local inventions,
- own migrations and projections.

Required walls:

- Source Registry Wall
- Work Ledger Wall
- Approval Ledger Wall
- Canonical Editor Wall
- Context Assembler Wall
- Git Gateway Wall
- Evidence Store Wall
- Artifact Quarantine Wall
- Runtime Registry Wall
- Projection Engine Wall

### Current likely violations

| violation | evidence pattern | refactor response |
| --- | --- | --- |
| god backend/API | Switchboard API spans many unrelated operational concerns | split into thin routers over walls |
| static context injection | hook context uses static keyword task contexts and optional RAG packet | move to project-scoped context assembler |
| bric registry mixed with manager mirror | Agent Ops mirror warns it is not canonical | enforce one bric wall |
| generated evidence committed as truth | multiple generated evidence stores are listed in runtime map | mark generated, require regeneration |
| pull bundle vs git push split | canonical log records this as distinct future projection | Git Gateway transaction wall |
| UI creates model pressure | keep/kill dossier calls out UI-led backend creep | backend contracts first, UI later |
| task completion without intended sync | completed ledger exists, task-list missing in package | unify work ledger and project projections |

---

## 6. Dynamic Context Architecture

### Principle

Context belongs to the **project and source ownership graph**, not to Switchboard alone.

AI Ingest is a source ingestion lane:

- ChatGPT conversations are sources.
- Claude conversations are sources.
- Codex sessions are sources.
- planning conversations are sources.
- review conversations are sources.
- AI ingest does not equal a chatbot feature.

### Source record

```json
{
  "source_id": "assistant-gpt-web-export",
  "source_type": "chatgpt_web_export",
  "owner": "palimpsest",
  "project_ids": ["suite"],
  "privacy": "private_default",
  "exposure": "private_default",
  "sync_status": "ready_to_normalize",
  "prompt_use": "manual_review",
  "raw_storage": "private",
  "summary_storage": "git_safe_projection",
  "lineage": {}
}
```

### Context assembly flow

```text
incoming task
  -> classify requested action
  -> resolve project_id
  -> load project ownership graph
  -> load active work item and bric scope
  -> load approval state
  -> load relevant source records
  -> apply privacy and prompt-use policy
  -> pull summaries, not raw dumps
  -> rank compact rules and evidence
  -> emit context packet with source refs
  -> store packet audit event
```

### Context packet rules

- No raw private text by default.
- No raw complaint dumps to builders unless explicitly required.
- Every snippet has `source_ref`, `confidence`, `privacy`, `sync_status`, and `why_included`.
- Project owner controls included sources.
- Approval state controls whether blocked sources can be used.
- Generated packets are not source truth.

### Records

| record type | owner | purpose |
| --- | --- | --- |
| source record | Palimpsest | what exists, where it came from, privacy, sync status |
| meeting record | Palimpsest | meeting extraction evidence and summaries |
| decision record | Suite governance | accepted decisions and gates |
| task record | Work Ledger wall | intended work lifecycle |
| completion record | Approval Ledger wall | reviewed completion event |
| context packet | Context Assembler wall | generated prompt context with provenance |
| bric record | Switchboard bric wall | implementation/accounting facts |

### `task-list.md` and `tasks-completed.md`

These become projections:

- `task-list.md`: generated open/intended work.
- `tasks-completed.md`: generated approved completion history.

Do not let agents hand-edit either as canon. The canonical writer is the Work Ledger wall.

---

## 7. Git Architecture

### Current split

The repo evidence and manager log point to two separate Git concerns:

1. Pull bundles, project synchronization, safety/exposure review, runtime freshness.
2. GitHub/GitHub CLI commit and push flows across accounts.

These must not chain automatically.

### New Git Gateway Wall

```text
Git Gateway
 |
 |-- Project Sync Lane
 |     read-only inspect, pull bundle, safety scan, source package
 |
 |-- Commit Lane
 |     stage, diff, commit, push, PR
 |
 |-- Archive Lane
 |     mirror, branch/tag archive, deletion candidate report
 |
 |-- Account Lane
       account identity, permissions, repo target validation
```

### Transaction model

```json
{
  "git_transaction_id": "git_txn_...",
  "project_id": "suite",
  "repo": "Pratikreddy/suite",
  "account": "Pratikreddy",
  "lane": "commit",
  "operation": "create_commit",
  "input_artifact_refs": [],
  "preflight_status": "passed",
  "exposure_status": "not_applicable",
  "approval_ref": "reviewer-approved",
  "result_commit": "...",
  "rollback_plan": "revert commit or close PR"
}
```

### Hard rules

- Pull bundle creation cannot trigger commit/push.
- Commit/push cannot trigger pull bundle creation.
- A reviewed artifact can move from Sync Lane to Commit Lane only through an approved Git transaction.
- GitHub backup/archive work is separate from product commit flow.
- Any repo deletion stays CEO-gated with named repo approval.
- Account identity is explicit in every transaction.
- The UI may display Git Gateway state but must not become the authority.

---

## 8. Migration Strategy

No destructive rewrite.

### Migration modes

| mode | use |
| --- | --- |
| archive | preserve historical plans, old generated outputs, stale ledgers |
| quarantine | isolate generated/stale/bloated artifacts that may be useful but are not truth |
| migrate | convert active records into canonical schemas |
| regenerate | rebuild projections from canonical stores |

### Steps

1. Freeze the current evidence commit.
2. Create inventory and classify files as source, canonical, generated, derived, historical, or quarantine.
3. Create Suite governance walls without changing existing behavior.
4. Import Agent Ops canonical log into the Work Ledger and Approval Ledger.
5. Import Switchboard `tasks-completed.md` as completion-event candidates.
6. Register missing `task-list.md` as external/omitted current source until located or recreated from work ledger.
7. Import Switchboard bric rows into the bric wall using existing generator rules.
8. Import Palimpsest source-state and AI ingest manifests into Source Registry.
9. Mark all generated evidence as generated and rebuild it into `projections/generated/`.
10. Keep compatibility adapters reading old file paths.
11. Run drift checks comparing old projections with new projections.
12. Only after parity is proven, update agents to write exclusively through canonical commands.

Rollback:

- Keep old roots readable.
- Keep old files untouched.
- Disable new projections and point adapters back to old files.
- No delete. Move/archive only.

---

## 9. Parallel Team Build Plan

### Team lanes

| team | scope |
| --- | --- |
| Governance Team | canonical editor, work ledger, approval ledger, projection contracts |
| Switchboard Team | API thinning, project/runtime registry adapters, bric registry |
| Palimpsest Team | source registry, AI ingest normalization, evidence schemas |
| Git Team | Git Gateway and transaction model |
| Context Team | dynamic context assembler |
| Migration/Review Team | inventory, parity checks, rollback validation |

### Phase 0 - Evidence Freeze and Ownership Inventory

Objective:

- Freeze truth and classify the repo before building.

Deliverables:

- repo inventory,
- source-of-truth map,
- generated/derived/historical classification,
- current API surface map,
- missing `task-list.md` note,
- branch rules for parallel teams.

Dependencies:

- verified commit,
- read-only review.

Validation:

- every file category has owner,
- every active root has a role,
- no product code changes.

Rollback:

- discard inventory branch/file only.

### Phase 1 - Governance Walls and Ledger Contracts

Objective:

- Build the minimum Suite-level authority layer.

Deliverables:

- Work Ledger schema,
- Approval Ledger schema,
- Source Registry schema stub,
- Canonical Editor v1 contract,
- projection generators for `task-list.md` and `tasks-completed.md`,
- approval transition tests.

Dependencies:

- Phase 0 classification.

Validation:

- done state rejected without separate reviewer,
- projections regenerate deterministically,
- generated files include generator metadata,
- secrets/raw private text rejected,
- old ledgers remain readable.

Rollback:

- keep old ledgers as source,
- disable new projection command.

### Phase 2 - Git Gateway and Dynamic Context Foundation

Objective:

- Stop git fragmentation and move context ownership out of static Switchboard hooks.

Deliverables:

- Git transaction schema,
- separate Sync Lane and Commit Lane commands,
- account identity validation,
- context assembler resolving `project_id`, work item, bric scope, source allowlist, approval state,
- compatibility wrapper for current `suite-hooks build-context`.

Dependencies:

- Phase 1 work/source/approval records.

Validation:

- pull bundle cannot auto-commit,
- commit cannot auto-create pull bundle,
- context packet includes project/source refs,
- blocked sources are excluded,
- packet budget tests pass.

Rollback:

- keep existing hook context command,
- disable Git Gateway write lane.

### Phase 3 - Palimpsest AI Ingest and Evidence Migration

Objective:

- Make AI ingest a first-class source lane with privacy and lineage.

Deliverables:

- AI source record schema,
- provider/source lanes for ChatGPT, Claude, Codex, meeting, notes, exports,
- private raw store policy,
- summary-only projection policy,
- decision record and meeting record adapters,
- migration from current RAG/source manifests.

Dependencies:

- Phase 1 Source Registry,
- Phase 2 context assembler.

Validation:

- raw text remains private,
- prompt-use policy enforced,
- source counts reconcile,
- rejects/sidecars recorded,
- blocked `.47` and private sources stay blocked.

Rollback:

- keep existing Palimpsest manifests,
- disable AI ingest projection.

### Phase 4 - Backend Refactor Bric Implementation and UI Consumer Repair

Objective:

- Refactor backend surfaces into walls and thin adapters, then repair UI consumers only after contracts stabilize.

Deliverables:

- Switchboard API split into contract routers,
- bric registry wall adapter,
- runtime registry adapter,
- pull-bundle adapter,
- generated OpenAPI/types,
- minimal UI compatibility changes,
- old endpoint deprecation map.

Dependencies:

- Phases 1-3.

Validation:

- backend contract tests pass,
- old file-ledger compatibility tests pass,
- UI tests only for consumer compatibility,
- LOC and drift budgets enforced,
- independent review approves every bric.

Rollback:

- keep old endpoints behind compatibility router,
- revert adapter switch,
- regenerate old evidence projections.

---

## 10. Commit Review Checklist

Use this for every implementation bric.

### Universal checklist

- What changed?
- Which owner approved the scope?
- Which source of truth changed?
- Which generated projections changed?
- What can break?
- What tests prove the boundary?
- What rollback exists?
- Which agent reviewed it independently?
- Are there new abstractions?
- Is any generated data being treated as source?
- Did any UI change imply backend truth?
- Did any task move to done without separate approval?

### Implementation bric checklist table

| bric | what changed | can break | must review | drift signals | rejection criteria |
| --- | --- | --- | --- | --- | --- |
| B01 Source Registry Wall | source schemas and owner graph | context assembly, Palimpsest adapters | privacy, prompt-use, blocked sources | raw text leaks, source without owner | source accepted without privacy/exposure |
| B02 Work Ledger Wall | canonical task lifecycle | task projections, manager flow | task statuses, IDs, sync | task-list and completed diverge | done without approved completion |
| B03 Approval Ledger Wall | approval records and gates | all closeout flow | reviewer independence | manager approves own work | missing reviewer/ref |
| B04 Canonical Editor v1 | mandatory writer and validators | all ledger writes | allowlist, secret blocking, raw block protection | manual factual edits | unsafe path or secret accepted |
| B05 Projection Engine | generated `task-list.md`, `tasks-completed.md`, evidence | visible state | generator metadata, determinism | hand-edited generated output | no reproducible regeneration |
| B06 Git Gateway | split sync/commit/archive lanes | repo sync, commit/push, archive | account identity, transaction logs | pull bundle auto-pushes | lane chain without approval |
| B07 Context Assembler | project-scoped context packets | agent prompts | source refs, budget, privacy | static keyword-only context | blocked/raw source included |
| B08 AI Ingest Adapter | AI conversations as source records | Palimpsest RAG/source store | counts, rejects, source lanes | chatbot feature creep | raw prompt dump in builder context |
| B09 Bric Registry Adapter | bric contracts through Switchboard | Bric Board, manager reports | semantic vs computed fields | agents write computed fields | bric accepted without tests/review |
| B10 Switchboard API Thinning | routers call walls | UI/API consumers | compatibility, endpoint ownership | god API grows | new unrelated route in same module |
| B11 Palimpsest Evidence Migration | timeline/source/meeting/decision records | evidence recall, retrieval | lineage and sync status | inferred facts as exact | source row lacks lineage |
| B12 UI Compatibility Pass | minimal consumers only | dashboard views | backend contract use | new panels/models | UI creates backend scope |

---

## Recommended Phase 1 Build Branch Work Items

These are the first build tasks for the `phase-1-build` branch.

### P1-B01: Work Ledger Schema

Output:

- `suite/core/contracts/work-item.schema.json`
- `suite/core/contracts/completion-event.schema.json`
- tests for lifecycle transitions.

Acceptance:

- `done` impossible without approval event.
- `tasks-completed.md` projection cannot contain unreviewed rows.
- `task-list.md` projection cannot contain completed rows.

### P1-B02: Approval Ledger and Reviewer Gate

Output:

- `suite/walls/approval_ledger/`
- approval event schema,
- reviewer independence validator.

Acceptance:

- manager cannot approve own work.
- CEO gates represented as explicit gate types.
- rejected work produces no completion projection.

### P1-B03: Canonical Editor Adapter

Output:

- wrapper around existing `agent-ops/tools/canonical_editor.py`,
- migration path from Agent Ops absolute paths to Suite-root relative paths,
- safety tests retained.

Acceptance:

- raw protected blocks stay protected.
- secret-like patterns rejected.
- only approved ledger/projection paths are writable.

### P1-B04: Projection Generator for Twin Task Files

Output:

- generator for `task-list.md`,
- generator for `tasks-completed.md`,
- machine-readable JSON companion.

Acceptance:

- deterministic output.
- drift check fails on manual edit.
- missing current `task-list.md` is recreated from canonical ledger, not guessed.

### P1-B05: Source Registry Stub

Output:

- minimal source record schema based on Palimpsest source-state fields,
- project ownership links,
- prompt-use policy enum.

Acceptance:

- blocked/private/manual-review sources excluded from default context.
- AI ingest sources modeled as sources, not chat UI features.

---

## Final Recommendation

Do not rewrite the Suite by copying the three roots into a cleaner folder and hoping discipline appears.

Build the Suite-level walls first:

1. Work Ledger
2. Approval Ledger
3. Source Registry
4. Canonical Editor
5. Projection Engine
6. Git Gateway
7. Context Assembler

Then migrate Agent Ops, Switchboard, and Palimpsest as adapters over those walls.

The old roots should survive as evidence and compatibility inputs until their useful contracts are migrated and their generated/stale surfaces can be safely archived or regenerated.
