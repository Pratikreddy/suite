# Suite Desktop Cleanup Manifest

Date: 2026-06-01 IST
Canonical release worktree: `/Users/p/Desktop/suite-v1-build`
Canonical branch: `suite-v1`
Canonical remote: `https://github.com/Pratikreddy/suite.git`

## Cleanup Intent

Keep one live Suite v1 release workspace on Desktop and archive the two older Suite worktrees plus the safety bundle before removal.

## Preserved Inputs

| Source | State before cleanup | Preservation action |
| --- | --- | --- |
| `/Users/p/Desktop/suite` | clean worktree on `ps-clean` | archive as `suite-ps-clean-files.tar.gz` |
| `/Users/p/Desktop/suite-phase-1-build` | clean tracked state on `phase-1-build`, with one untracked heartbeat note | archive as `suite-phase-1-build-files.tar.gz`; preserve heartbeat note in this documentation folder |
| `/Users/p/Desktop/suite-phase-1-build-safety.bundle` | verified Git bundle containing main, phase-1-build, ps-clean, remote refs, and stash ref | copy into archive folder |

## Release Workspace To Keep

`/Users/p/Desktop/suite-v1-build` remains the only active Suite v1 workspace for Agent Ops v1, Switchboard v2, and Palimpsest v1.

## Cleanup Guardrails

- No product code changes in this cleanup.
- No old GitHub branches are deleted or rewritten.
- Historical code is archived before worktree removal.
- Old-to-new deletion/migration remains review-gated and is not authorized by this cleanup.
