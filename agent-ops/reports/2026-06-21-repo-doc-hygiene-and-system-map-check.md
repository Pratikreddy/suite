# Repo Doc Hygiene And System Map Check - 2026-06-21

## Scope

Reviewed the tracked Suite repo state after the all-child typed-readiness commit
and updated active docs/config to match today's live system truth.

This pass did not run a migration, did not rerun AI Chat sync, did not delete
runtime data, and did not commit raw private source exports.

## Current Truth

| Area | Current truth |
|---|---|
| Branch | `main` |
| Live storage | Postgres via `runtime/suite-db.json` |
| Read API | `http://127.0.0.1:8790` |
| Switchboard | `http://127.0.0.1:8790/switchboard` |
| Palimpsest UI | `http://127.0.0.1:8788` |
| Product tables | 14 |
| Product columns | 522 |
| Registry rows | 208 |
| Palimpsest rows | 6,271 |
| AI Chat typed rows | 269,311 |

## Updated Files

| File | Why |
|---|---|
| `documentation/2026-06-21-suite-current-data-system.md` | new current system map and Mermaid Palimpsest spine diagram |
| `documentation/README.md` | active README now says Postgres, `/switchboard` on `8790`, 12 child tables, current counts |
| `documentation/API.md` | active API docs now say Postgres, retired Bric Board route, current data/search/observability routes, real POST helpers |
| `documentation/content.md` | active UI checklist now says Switchboard is on `8790/switchboard` and task-ledger is current |
| `documentation/2026-06-17-ui-state-lockin.md` | lock-in now reflects mother/father/12-child data model |
| `suite-data-gate.json` | gate metadata now reflects Postgres as primary and `/switchboard` on read API |
| `runtime/services/suite_read_api.py` | status service rows now report Switchboard route on read API instead of dead `8787` service |

## Tracked Junk Scan

| Check | Result |
|---|---|
| tracked `__pycache__` / `.pyc` | none |
| tracked runtime SQLite / DB / dump files | none |
| tracked runtime logs/backups/observability output | none |
| tracked raw private export folders | none |
| tracked runtime JSONL output | none |

Tracked JSONL files that remain are intentional control/test artifacts:

- `agent-ops/canonical-edits/suite-edit-log.jsonl`
- `agent-ops/generated/agent-timestamps.jsonl`
- `agent-ops/proof/talk-to-agent.jsonl`
- `agent-ops/proof/talk-to-chrome.jsonl`
- `palimpsest/tools/twitter/backend/tests/fixtures/legacy/*.jsonl`

Tracked archive that remains:

- `documentation/deploy/suite-v1-dot47-20260604.tar.gz`

That deploy archive is historical packaging evidence. It was not removed in
this pass because removing deploy artifacts should be a separate deploy-docs
cleanup with human approval.

## Ignored Local Runtime Findings

Ignored local files still include expected runtime/private material:

- `runtime/venv/`
- `runtime/logs/`
- `runtime/backups/`
- `runtime/observability/`
- local SQLite fallback/archive DB files
- `palimpsest/private/`
- meeting library sidecars and generated `__pycache__`

These are not tracked and were not committed.

## Historical Docs

Older dated docs under `documentation/` are retained as historical evidence.
The current active truth now lives in:

- `documentation/README.md`
- `documentation/API.md`
- `documentation/content.md`
- `documentation/2026-06-17-ui-state-lockin.md`
- `documentation/2026-06-21-suite-current-data-system.md`

When an older dated doc says SQLite, `8787`, or Bric Board, read it as old
evidence for that dated milestone, not as today's operating truth.

## Final Hygiene Verdict

| Area | Verdict |
|---|---|
| Active docs current | yes |
| Current data diagram committed | yes |
| Dead Switchboard `8787` service removed from status metadata | yes |
| Product data model represented as Palimpsest spine | yes |
| Runtime junk staged | no |
| Raw private files staged | no |
| Remaining bloat | structured typed-readiness bloat; monitor/trim later |
