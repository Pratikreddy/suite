# Suite V1 Round 2 Goals

Prepared: 2026-06-01 IST

## Scope

- Repo: `Pratikreddy/suite`
- Branch: `suite-v1`
- Worktree: `/Users/p/Desktop/suite-v1-build`
- Active GitHub account for this lane: `Pratikreddy`
- No UI build in this pass.

## Goals

1. Commit both first-pass review docs and supporting Claude workbench notes.
2. Fix first-pass backend WARN/BLOCK items with small scoped commits.
3. Keep registry truth clear: code-backed brics vs branch/release events.
4. Add tests for registry invariants, namespace uniqueness, duplicate bridge IDs, and cross-root integration.
5. Re-run each sub-suite test set: Agent Ops, Palimpsest, Switchboard, then full root suite.
6. Run representative old-remnant input smoke tests for chats/source refs, meeting/video metadata, code repo pull, and old task-ledger rows.
7. Produce one checklist-style second-review prompt for Claude and one for GPT Pro.
8. Push to `Pratikreddy/suite` only after route checks.

## Do Not

- Do not edit UI.
- Do not commit raw notes, raw chats, transcripts, audio/video, screenshots, secrets, envs, caches, or repo dumps.
- Do not treat old `main` as the release candidate.
- Do not touch `.47`; only prepare deploy-readiness evidence.
