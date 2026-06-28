# Suite v1.5

Current as of 2026-06-28.

## Current Annotation Truth

Annotation is now a real-only, canonical-row workflow. The current contract is
documented in `documentation/2026-06-28-annotation-canonical-readiness.md`.
Old mock rows, dead-image screenshots, capped 20/50-row viewers, and
pre-canonical packet notes are historical debugging evidence only.

Current backend-rendered Annotation surfaces on the read API:

- Live run: `/annotation/live?run_id=<run_id>`
- Run review: `/annotation/review?type=<lane>&run_id=<run_id>&limit=200`
- Current/latest packet: `/annotation/packet?run_id=<run_id>`
- Run failures: `/annotation/failures?run_id=<run_id>`

These pages are rendered by Python and refresh through plain HTML, not a custom
JavaScript polling viewer. X annotation V1 is now an exact-row/versioned retry
workflow: the controlled backend test wrote 10 dense V1 rows while preserving
prior annotations under `versions[]`. OpenRouter calls prefer JSON schema mode
with response healing; blind bulk runs should wait until the selected retry set
and review surface are checked.

Suite v1.5 is a local manager node with one read-only HTTP API, a Switchboard
page served by that API, and one HTML Palimpsest UI. The current live backend is
Postgres, selected by `runtime/suite-db.json`; the SQLite file at
`runtime/suite-v1.5.sqlite3` is retained only as rollback/local fallback
storage. JSON files in this repository are source/control material, not the
live product database.

This package is data-agnostic. The checked-in source file names show the
expected shapes, but private raw data is not required and should not be exposed.
Use redacted or sample source files with the same contracts when running Suite
for another node.

## Runtime Surfaces

- Read API and Suite Status: `http://127.0.0.1:8790`
- Switchboard: `http://127.0.0.1:8790/switchboard`
- Palimpsest UI: `http://127.0.0.1:8788`
- Metabase table viewer: `http://127.0.0.1:3030`
- Suite Postgres: `127.0.0.1:5433`
- Matrix/Synapse: `http://100.81.48.106:8008/health`

The read API is implemented with Python standard-library HTTP code in
`runtime/services/suite_read_api.py`. Switchboard is now a read-API HTML page,
not a separate Streamlit service.
Palimpsest is the fast HTML UI at `palimpsest/html/palimpsest_fast.html`,
served by `runtime/services/suite_palimpsest_fast_server.py`.
`start.sh` owns the local app layer together: read API, Palimpsest UI, Matrix
collector, Metabase, and portchecker. Postgres and Matrix/Synapse are probed in
the same status surface.

## Install

Run from the repository root:

```bash
python3 -m venv runtime/venv
. runtime/venv/bin/activate
python -m pip install --upgrade pip
chmod +x ./start.sh
./start.sh reload
```

The packaged UI/runtime path does not require Streamlit. The read API and the
Palimpsest HTML server use Python standard-library HTTP code.

## Runtime Commands

```bash
./start.sh start
./start.sh stop
./start.sh reload
./start.sh restart
./start.sh status
./start.sh logs
./start.sh tail
```

`reload` and `restart` are equivalent: stop tracked Suite services, then start
the read API, Palimpsest HTML UI, and portchecker. Running `./start.sh` with no
argument starts all services in the foreground.

For non-terminal local control, double-click `Suite Control.app` on the Desktop
or run `./Suite Control.command` from the repo root. It opens a small macOS
popup menu for status, start, stop, full restart, read-api-only restart,
Palimpsest-UI-only restart, URLs, and logs. This is a wrapper around
`start.sh` plus existing PID/log paths; it is not a separate Suite service.

## Logs And PIDs

Logs:

- `runtime/logs/read-api.log`
- `runtime/logs/palimpsest-ui.log`
- `runtime/logs/portchecker.log`

PID files:

- `runtime/pids/read-api.pid`
- `runtime/pids/palimpsest-ui.pid`
- `runtime/pids/portchecker.pid`

Useful checks:

```bash
./start.sh status
./start.sh logs
curl -sS http://127.0.0.1:8790/api/health
curl -sS http://127.0.0.1:8790/api/status
curl -sS http://127.0.0.1:8790/api/data/tables
curl -sS http://127.0.0.1:8790/api/lanes
curl -sS http://127.0.0.1:8790/api/palimpsest/source-refs
lsof -nP -iTCP:8788 -iTCP:8790 -sTCP:LISTEN
```

## Data Model

The current data-system map is
`documentation/2026-06-21-suite-current-data-system.md`.

The lane story, mother/father/child ID contract, annotation column behavior,
and step-by-step guide for adding new data types or row types are documented in
`documentation/2026-06-28-data-lane-stories-and-agent-guide.md`.

The node configuration lives in `suite-data-gate.json`. It defines ports,
enabled root items, lane state, lane visibility, source file paths, and held
actions. The live engine switch lives in `runtime/suite-db.json`.

Current product tables:

- Mother/control map: `suite_data_registry`
- Father timeline spine: `palimpsest`
- 13 child tables: `aichats`, `x`, `meetings`, `switchboard`, `agentops`,
  `maps`, `charts`, `articles`, `youtube`, `notes`, `media`,
  `communications`, `finances`

Live verified shape:

- 15 public product tables
- 235 registry rows
- 21,221 Palimpsest parent rows
- 351,780 AI Chat typed rows
- 11,502 Finance typed rows

All child tables are typed-ready, source-lane-aware, indexed by
`palimpsest_id`, and linked to `palimpsest` as the parent spine. `aichats`, `x`,
`finances`, and the media-backed public-data lanes now carry detailed rows;
`notes` remains typed-ready but blocked until real OCR/source rows exist.

Current root items:

- `switchboard`
- `palimpsest`
- `agent_ops`

Fresh installs create these root folders automatically:

- `agent-ops/`
- `runtime/`
- `documentation/`

Agent Ops content files are lazy: `AGENT_OPS.md`, `research.md`, `MISTAKES.md`,
`start.md`, proof logs, and canonical logs are created only on first canonical
editor write through `runtime/services/suite_bootstrap.py`, not assumed to exist
at checkout.

Lane state semantics:

- `live`: status-visible and backed by the current read API path; `running` is
  `true`.
- `partial`: status-visible, but not end-to-end live; `running` is `false`.
- `hold`: visible as held or blocked work; `running` is `false`.

Only `live` lanes should be treated as currently running. `partial` and `hold`
lanes may appear in the UI/API for planning and status, but they are not
end-to-end live product lanes.

## Replacing Bootstrap Data

To run Suite against different data:

1. Keep private raw data out of the package.
2. Replace source JSON files with redacted/sample files that preserve the
   expected shapes, or point lanes in `suite-data-gate.json` at your own files.
3. Configure the live engine in `runtime/suite-db.json`.
4. Run `./start.sh reload`.

Do not wire source syncs into read routes. Sync/import tools are explicit,
operator-run tasks; read routes should stay read-only.

## HTTP API

All documented HTTP points are in `documentation/API.md`. Every endpoint is local, read-only,
and accepts no request body. The main groups are:

- Node and lane status: `/`, `/status`, `/api/status`, `/api/health`, `/api/node`, `/api/suite-data-gate`,
  `/api/lanes`, `/api/lanes/{root_key}`,
  `/api/lanes/{root_key}/{lane_key}`
- Data browser JSON: `/api/data/tables`, `/api/data/table?table=<table>&limit=5`
- Switchboard projections: `/api/switchboard/companies`,
  `/api/switchboard/task-ledger`
- Palimpsest projections: `/api/palimpsest/streams`,
  `/api/palimpsest/source-refs`, `/api/palimpsest/activities`, `/api/palimpsest/calendar`,
  `/api/palimpsest/tool/{meeting|x|switchboard|agentops|aichat}`,
  `/api/palimpsest/observability`

## .47 Deployment

`.47` is human-gated. Automation and agents must not SSH, SCP, SFTP, rsync,
mutate remote files, restart services, or bypass the gate. The human-run deployment runbook is
`sysdocs/deploy/dot47-human-run-deploy.md`, using the local package:

```bash
/Users/p/Desktop/suite/sysdocs/deploy/suite-v1-dot47-20260604.tar.gz
```
