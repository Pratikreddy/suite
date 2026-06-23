# Suite Full Reformat Move - 2026-06-23

Timestamp: 2026-06-23T15:34:18+05:30
Owner: Codex manager
Repo: `/Users/p/Desktop/suite`
Branch: `main`

## Summary

Moved Suite from the old mixed Palimpsest/Switchboard/runtime layout into one project layout:

- `backend/` for all Python code.
- `frontend/` for the single Suite UI file.
- `runtime/` for the single Suite venv, logs, pids, DB fallback files, Metabase runtime, secrets, and generic observability.
- `data/children/<child>/` for child-table source/storage payloads.
- `data/father/palimpsest/` for father private data.
- `agent-ops/` for the record trail.
- `documentation/` for docs only.

The old top-level `palimpsest/`, `switchboard/`, root `logs/`, and `runtime/services/` product/code folders are gone from the live tree.

## Moves

| Old home | New home |
| --- | --- |
| `runtime/services/*.py` | `backend/api`, `backend/sync`, `backend/mother`, `backend/tests`, and child folders |
| `palimpsest/tools/*` | `backend/children/*` and `backend/father/rag_retrieval_build.py` |
| `palimpsest/suite/*` | `backend/father/suite/*` |
| `palimpsest/meeting-extractor/scripts/*` | `backend/children/meetings/*` |
| `palimpsest/meeting-extractor/library` | `data/children/meetings/library` |
| `palimpsest/meeting-extractor/state` | `data/children/meetings/state` |
| `palimpsest/meeting-extractor/models` | `data/children/meetings/models` |
| `runtime/twitter` | `data/children/x/runtime` |
| `runtime/communications` | `data/children/communications/runtime` |
| `runtime/matrix` | `data/children/communications/matrix` |
| `runtime/media` | `data/children/media/runtime` |
| `runtime/evidence` | `data/children/media/evidence` |
| `palimpsest/private` | `data/father/palimpsest/private` |
| `switchboard/switchboard/*` | `data/children/switchboard/source/*` |
| `runtime/db-observability` | `runtime/metabase` |
| `runtime/suite-v1*.sqlite3*` | `runtime/db/` |
| `agent-ops/football extraction` | `/Users/p/Desktop/suite-backups/fallen-projects-20260623/football-extraction` |

## Locked/Preserved

- No database rows were dropped.
- Existing child table data stayed append/upsert-only.
- Meeting artifacts, Matrix files, media files, X DB, AI chat private index, Agent Ops records, and proof screenshots were moved, not rebuilt.
- The only Suite venv left in the repo is `runtime/venv`.
- The football project was moved out of Suite to desktop backup so it does not create a second Suite venv.

## Start Contract

`./start.sh restart` now launches the Suite stack from the new layout:

- read API: `backend/api/read_api.py` on `8790`
- UI server: `backend/api/ui_server.py` on `8788`
- Matrix collector: `backend/children/communications/tools.py`
- Matrix/Synapse compose: `data/children/communications/matrix/docker-compose.yml` on `8008`
- Metabase: `runtime/metabase/metabase` on `3030`
- portchecker: `backend/api/portchecker.py`
- Suite venv: `runtime/venv`

## Verification

- `runtime/venv/bin/python -m py_compile $(find backend -name '*.py' -print)` passed.
- `bash -n start.sh` passed.
- `PYTHONPATH=backend/father runtime/venv/bin/python backend/tests/test_engine_parity.py` passed: 37 checks.
- `./start.sh restart` passed and reported all services alive/listening where applicable.
- `/api/tools` returned 12 children and 14 tools.
- `/api/registry` paths now show `data/children/...` for meetings, communications, media, X, and Switchboard.
- AI chat recent thread reader returned `has_text=true`, 230 messages for the latest sampled thread.
- `backend/sync/manager.py status --json` passed with zero duplicate/missing/orphan proof failures on every child table.

## Data Proof

Latest row counts after the move:

- `palimpsest`: 9556
- `aichats`: 322232
- `x`: 1388
- `meetings`: 14
- `communications`: 5
- `media`: 41
- `agentops`: 141
- `switchboard`: 102
- `maps`: 169
- `charts`: 147
- `articles`: 44
- `youtube`: 8
- `notes`: 0

Two new proof screenshots were captured and materialized into `media` with tags `suite-reformat` and `proof`:

- `data/children/media/evidence/suite-reformat-20260623/01-suite-ui-root.png`
- `data/children/media/evidence/suite-reformat-20260623/02-read-api-status.png`

Media sync inserted 2 rows and left duplicate IDs, missing required fields, and orphans at 0.
