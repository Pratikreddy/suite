# Suite V1 Old vs New Smoke Addendum

Prepared: 2026-06-01 IST

## Checklist Contract

- Suite v1 means Agent Ops v1, Palimpsest v1, and Switchboard v2.
- Do not review Suite v1 as a continuation of the old suite roots.
- Old Agent Ops, old Palimpsest, and old Switchboard were used during the build as version-0 tools and evidence sources.
- Old roots are not authority. Import and migration claims must be proven by a new bridge, reject, policy decision, projection, or transaction record.
- Reviewer handoffs must be checklist style.
- Raw human notes, raw chats, transcripts, audio/video, screenshots, and private source text stay private. Reviewer docs may include counts, hashes, local refs, parser status, redacted summaries, and session paths.
- `.47` target scope is Agent Ops plus Switchboard. Switchboard is the deployable runtime/control surface; Agent Ops is the manager/evidence layer. Palimpsest remains source/memory/input infrastructure unless Pratik explicitly promotes it into `.47` scope.

## Smoke Method

- No old repo was mutated.
- No raw media, transcript, or source tree was committed.
- Old Palimpsest used the existing temporary meeting smoke output from the old meeting extractor.
- Old Agent Ops used `canonical_editor.py log-append --json` without `--apply`.
- Old Switchboard pull storage was modeled from the old pull-bundle history shape and a real scan of `/Users/p/Desktop/dashboard/switchboard`, excluding dependency/cache/archive directories.
- New Suite v1 used in-memory contract calls from the clean backend:
  - Palimpsest source registry and raw ref/reconciliation walls.
  - Agent Ops work/approval/projection walls.
  - Switchboard Git Gateway sync package adapter.
- Timestamp smoke value used by the contracts: `2026-06-01T08:36:12+05:30`.

## Smoke 1 - Palimpsest Meeting

Task: represent a Desktop meeting/video ingest without committing raw media or transcript.

Old path:

- Old extractor output root: `/tmp/suite-v1-palimpsest-smoke-root/library/suite-v1-desktop-video-smoke-20260601`
- Old status: `transcript_complete_whisper_fallback`
- Old metadata files counted: 8
- Old metadata bytes: 42,830
- Old metadata lines: 517
- Largest old files:
  - `manifest.json`: 11,364 bytes / 237 lines
  - `meeting_breakdown_mlx.json`: 10,418 bytes / 157 lines
  - `meeting_breakdown_mlx.jsonl`: 5,439 bytes / 4 lines
  - `meeting_breakdown_mlx.csv`: 4,319 bytes / 5 lines
  - `PROCESSING_STATUS.md`: 3,314 bytes / 48 lines
  - `screenshots_index_mlx.json`: 3,096 bytes / 42 lines

New path:

- New records created in memory only: `raw_source_ref`, `SourceRecord`, and reconciliation report.
- New metadata bytes: 3,597
- New metadata lines: 101
- New top-level keys: `raw_source_ref`, `source_record`, `reconciliation`

Result:

- New Suite v1 is much smaller because it stores refs, lineage, review status, privacy, prompt policy, and reconciliation counts.
- Old Palimpsest stores extraction artifacts and per-breakdown outputs. That is useful source evidence, but it is too bulky to become reviewer/build context by default.
- Remaining gap: a dedicated meeting metadata adapter is still needed before claiming full old meeting migration.

## Smoke 2 - Agent Ops Canonical Edit

Task: make one canonical manager/work entry and see how related task/completed views are represented.

Old path:

- Old command shape: `/Users/p/Desktop/agent-ops/tools/canonical_editor.py log-append --json ...`
- The test was dry-run JSON only; it did not append to the old log.
- Old emitted bytes: 737
- Old emitted lines: 25
- Old top-level keys: `approval`, `blocker`, `id`, `kind`, `next_action`, `owner`, `projection`, `raw_source`, `source`, `status`, `summary`, `targets`, `timestamp`
- Old projection mode: `pending`

New path:

- New records created in memory: one `WorkItem`, one `CompletionEvent`, one independent `ApprovalEvent`.
- New generated projections: `task-list.md`, `task-list.json`, `tasks-completed.md`, `tasks-completed.json`
- New projection bytes: 2,026
- New projection lines: 58
- New projection behavior: the completed row appears only after the matching approval event exists.

Result:

- Old Agent Ops can log a canonical intent with a timestamp, but projection is a separate pending step.
- New Agent Ops makes the task/completed files software-generated projections from typed records and independent approval evidence.
- This is cleaner and less agent-driven because timestamps, approval relationships, and projection files are computed/validated by code instead of a manager manually editing several files.

## Smoke 3 - Switchboard Pull Storage

Task: represent pulling old Switchboard itself without chaining into commit/push and without copying the old repo dump into Suite v1.

Old path:

- Old source root scanned: `/Users/p/Desktop/dashboard/switchboard`
- Dependency/cache/archive directories excluded from the scan.
- Old pull history shape includes per-file list, bundle path, manifest path, service/server/workspace fields, and created timestamp.
- Old modeled file count: 89
- Old modeled metadata bytes: 6,955
- Old modeled metadata lines: 369

New path:

- New record created in memory: `PullBundleSyncPackage` through the Switchboard Git Gateway adapter.
- New metadata bytes: 2,209
- New metadata lines: 61
- New manifest status: `ready_for_review`
- New `no_downstream_write`: `true`
- New transaction lane: `sync`
- New operation: `pull_bundle`

Result:

- Old Switchboard pull storage records the file list and bundle material shape directly.
- New Switchboard stores a reviewable sync package, source refs, exposure status, source exclusions, and a transaction. It does not auto-copy, auto-stage, commit, push, or PR.
- This is cleaner for `.47`: reviewers should verify Switchboard v2 can receive a thin pull/sync package and not drag the old dashboard bulk or old Palimpsest data into deployment.

## Cross-Smoke Comparison

| Smoke | Old shape | New shape | Cleaner? | Less agent-driven? |
| --- | --- | --- | --- | --- |
| Palimpsest meeting | extraction artifact files and breakdown outputs | source refs, raw ref, reconciliation counts | yes, for review context | yes, policy/ref driven |
| Agent Ops canonical edit | one JSON log entry with projection pending | typed work/completion/approval records plus generated projections | yes | yes, projection is code-generated |
| Switchboard pull | per-file bundle/history shape | sync transaction package with no downstream write | yes | yes, lane/gate driven |

## Reviewer Checklist Additions

- Verify the new suite stays software-owned for facts: timestamps, hashes, projections, approvals, source policy, and transaction records.
- Verify old roots are evidence only, not authority.
- Verify old data either imports through new bridges or rejects with reasons.
- Verify generated evidence is not treated as product code or hand-authored truth.
- Verify `.47` package shape is Agent Ops plus Switchboard only unless Palimpsest is explicitly promoted.
- Verify passing unit tests are not treated as enough; old-vs-new storage behavior must also be clean.

## Chat And Agent Evidence Index

Do not commit raw JSONL bodies into the repo. Use these local paths as private references if Pratik explicitly allows the reviewer to inspect them on this machine:

- Main current thread: `/Users/p/.codex/sessions/2026/05/31/rollout-2026-05-31T09-05-12-019e7c19-957e-74d1-92ea-359e1780de06.jsonl`
- Prior Pro-builder orchestration thread: `/Users/p/.codex/sessions/2026/05/31/rollout-2026-05-31T15-29-58-019e7d79-dc3c-7540-9cdb-c5db076ee985.jsonl`
- Old-data agents, testers, doc-gap agents, LOC-gap checker, and roundup agent live under `/Users/p/.codex/sessions/2026/06/01/`.
- Roundup agent id for this addendum: `019e8122-5ab3-7380-a3e7-b6c5ec007087`.

Reviewer prompt rule:

- Every prompt shared with a reviewer or future agent should be checklist style.
- Include exact repo/branch/worktree, do-not-touch rules, allowed evidence, tests to run, expected output format, and stop conditions.
