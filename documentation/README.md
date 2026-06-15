# Suite v1.5

Suite v1.5 is a local manager node with one read-only HTTP API, one Streamlit
Switchboard UI, and one HTML Palimpsest UI. The current backend is one local
SQLite database whose path is resolved from `suite-data-gate.json`
`storage.path_template`; the current configured path is
`runtime/suite-v1.5.sqlite3`. JSON files in this repository are
bootstrap/import source material; the API serves materialized rows from SQLite
and rebuilds that database when source files are newer.

This package is data-agnostic. The checked-in source file names show the
expected shapes, but private raw data is not required and should not be exposed.
Use redacted or sample source files with the same contracts when running Suite
for another node.

## Runtime Surfaces

- Read API and Suite Status: `http://127.0.0.1:8790`
- Switchboard UI: `http://127.0.0.1:8787`
- Palimpsest UI: `http://127.0.0.1:8788`

The read API is implemented with Python standard-library HTTP code in
`runtime/services/runtime/services/suite_read_api.py`. Switchboard is a Streamlit app at `switchboard/ui/app.py`.
Palimpsest is the fast HTML UI at `palimpsest/html/palimpsest_fast.html`,
served by `runtime/services/runtime/services/suite_palimpsest_fast_server.py`.

## Install

Run from the repository root:

```bash
python3 -m venv runtime/venv
. runtime/venv/bin/activate
python -m pip install --upgrade pip
python -m pip install streamlit==1.58.0
chmod +x ./start.sh
./start.sh reload
```

`streamlit` is the only required external Python package for the packaged
runtime. The read API itself uses only the Python standard library.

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
the read API and all Streamlit UIs. Running `./start.sh` with no argument starts
all services in the foreground.

## Logs And PIDs

Logs:

- `runtime/logs/read-api.log`
- `runtime/logs/switchboard-ui.log`
- `runtime/logs/palimpsest-ui.log`

PID files:

- `runtime/pids/read-api.pid`
- `runtime/pids/switchboard-ui.pid`
- `runtime/pids/palimpsest-ui.pid`

Useful checks:

```bash
./start.sh status
./start.sh logs
curl -sS http://127.0.0.1:8790/api/health
curl -sS http://127.0.0.1:8790/api/status
curl -sS http://127.0.0.1:8790/api/lanes
curl -sS http://127.0.0.1:8790/api/palimpsest/source-refs
lsof -nP -iTCP:8787 -iTCP:8788 -iTCP:8790 -sTCP:LISTEN
```

## Data Model

The node configuration lives in `suite-data-gate.json`. It defines ports,
storage, enabled root items, lane state, lane visibility, source file paths, and
held actions.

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
editor write through `runtime/services/runtime/services/suite_bootstrap.py`, not assumed to exist at checkout.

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
3. Keep `storage.path` set to a local SQLite path such as
   `runtime/suite-v1.5.sqlite3`.
4. Run `./start.sh reload`.

There is no separate polished importer command in this package. The read API
checks source mtimes and rebuilds the SQLite database on startup or first
request when the DB is missing or stale.

## HTTP API

All documented HTTP points are in `documentation/API.md`. Every endpoint is local, read-only,
and accepts no request body. The main groups are:

- Node and lane status: `/`, `/status`, `/api/status`, `/api/health`, `/api/node`, `/api/suite-data-gate`,
  `/api/lanes`, `/api/lanes/{root_key}`,
  `/api/lanes/{root_key}/{lane_key}`
- Switchboard projections: `/api/switchboard/companies`,
  `/api/switchboard/bric-board`
- Palimpsest projections: `/api/palimpsest/streams`,
  `/api/palimpsest/source-refs`, `/api/palimpsest/activities`, `/api/palimpsest/calendar`,
  `/api/palimpsest/tool/{meeting|x|switchboard|agentops|aichat}`

## .47 Deployment

`.47` is human-gated. Automation and agents must not SSH, SCP, SFTP, rsync,
mutate remote files, restart services, or bypass the gate. The human-run deployment runbook is
`sysdocs/deploy/dot47-human-run-deploy.md`, using the local package:

```bash
/Users/p/Desktop/suite/sysdocs/deploy/suite-v1-dot47-20260604.tar.gz
```
