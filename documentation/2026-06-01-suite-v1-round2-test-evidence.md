# Suite V1 Round 2 Test Evidence

Prepared: 2026-06-01 09:35 IST

## Branch Boundary

- Repo: `Pratikreddy/suite`
- Branch: `suite-v1`
- Head before this evidence doc: `32420c1da8f72721240d1eb7edde887e690b56eb`
- Old baseline for review: `origin/main`
- Transitional branch for provenance only: `origin/phase-1-build`

## Fix Commits Since First Review

- `85c7e76` - approval-shaped mappings now require valid `ApprovalEvent`.
- `0693ff6` - duplicate completion/approval ids reject before bridge projection.
- `c13b9d3` - `task-list.json` metadata now matches `task-list.md` inputs.
- `a58e1f8` - registry reports 22 code-backed brics plus 1 branch event and computed graph edges.
- `ce7bf47` - namespace uniqueness and cross-root integration tests added.
- `32420c1` - `git_gateway/accounts.py` trimmed to 250 LOC.

## Local Tests

- Agent Ops: `12 passed`
- Palimpsest: `47 passed`
- Switchboard: `95 passed`
- Full clean-layout suite: `154 passed`
- Command shape: `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=archive/2026-06-04-root-cleanup/agent-ops:switchboard:palimpsest pytest -q -p no:cacheprovider ...`

## Old Remnant Smoke

- Chat export metadata: `/Users/p/Downloads/drive-download-20260528T161329Z-3-001/conversations.json`; 257 records discovered, 5 metadata rows parsed/ingested in the sample, no raw message payload committed.
- Meeting/video ref: `/Users/p/Desktop/Screen Recording 2026-05-29 at 11.08.26 AM.mov`; file exists, represented as a raw source ref with `media_omitted=true` and builder context blocked until review.
- Twit export ref: `/Users/p/Desktop/main/twit/runtime/exports/palimpsest/manifest.json`; manifest exists, metadata keys read, `threads.jsonl` raw rows not opened.
- Code repo pull-package ref: `/Users/p/Desktop/main/twit`; exists, Switchboard pull-bundle package returned `ready_for_review`, `no_downstream_write=true`.
- Old task ledger: `/Users/p/Desktop/agent-ops/switchboard/local/tasks-completed.md`; first 6 rows parsed as old-shape rows, bridge returned 3 records and 3 explicit rejects.
- Reconciliation: 3 source records accepted, no missing refs, no blockers.

## Old Vs New Size

- Old `origin/main`: 1,146 text files, 1,140,009 lines, 57.4 MB.
- New `suite-v1`: 91 text files, 14,510 lines, 670 KB.
- New top-level lines: Agent Ops 1,587; Palimpsest 2,605; Switchboard 7,458; Documentation 2,838.
- Largest new generated evidence file: `switchboard/switchboard/evidence/brick-registry.json` at 2,248 lines.
- Largest new runtime file after trim: `switchboard/suite/walls/git_gateway/accounts.py` at 250 lines.

## Review Notes

- The huge old/new gap is expected: old `main` includes source inventories, dedupe state, generated evidence, old archives, meeting artifacts, and large proof files. New `suite-v1` keeps only clean backend code, generated registry evidence, and review/build docs.
- No raw videos, chats, transcripts, screenshots, envs, caches, or old repo dumps were committed in these smokes.
- `.47` deployment remains a later human-gated step. Current evidence only proves backend package/readiness boundaries.
