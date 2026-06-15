# Suite v1 .47 Human-Run Deploy

Date: 2026-06-04

This package is prepared locally, but `.47` is human-gated. Automation and
agents must not use SSH, SCP, SFTP, rsync, probe keys, mutate remote files,
restart remote services, or bypass that gate. The human operator runs the
remote copy and commands.

## Package

Local package path:

```bash
/Users/p/Desktop/suite/sysdocs/deploy/suite-v1-dot47-20260604.tar.gz
```

## Copy To .47

Use your approved human route to place the package on `.47`, for example in:

```bash
~/suite-v1-dot47-20260604.tar.gz
```

## Install On .47

Run on `.47`:

```bash
mkdir -p ~/suite-v1
tar -xzf ~/suite-v1-dot47-20260604.tar.gz -C ~/suite-v1
cd ~/suite-v1

python3 -m venv runtime/venv
. runtime/venv/bin/activate
python -m pip install --upgrade pip
python -m pip install streamlit==1.58.0

chmod +x ./start.sh
./start.sh reload
```

The runtime has one local SQLite backend at `runtime/suite-v1.5.sqlite3`. JSON
files in the package are bootstrap/import source material. The read API is
stdlib Python HTTP and serves the Suite status page; the two product frontends
are Streamlit.

## Verify On .47

Run on `.47`:

```bash
python3 -m py_compile runtime/services/runtime/services/suite_read_api.py
bash -n start.sh
curl -sS http://127.0.0.1:8790/api/health
curl -sS http://127.0.0.1:8790/ | grep 'Suite Lanes'
curl -sS http://127.0.0.1:8790/api/status
curl -sS http://127.0.0.1:8790/api/node
curl -sS http://127.0.0.1:8790/api/suite-data-gate
curl -sS http://127.0.0.1:8790/api/lanes
curl -sS http://127.0.0.1:8790/api/switchboard/companies
curl -sS http://127.0.0.1:8790/api/switchboard/bric-board
curl -sS http://127.0.0.1:8790/api/palimpsest/streams
curl -sS http://127.0.0.1:8790/api/palimpsest/source-refs
curl -sS 'http://127.0.0.1:8790/api/palimpsest/activities?from=2026-01-01&to=2026-12-31'
curl -sS 'http://127.0.0.1:8790/api/palimpsest/calendar?year=2026&month=6'
curl -sS http://127.0.0.1:8790/api/palimpsest/tool/meeting
lsof -nP -iTCP:8787 -iTCP:8788 -iTCP:8790 -sTCP:LISTEN
./start.sh status
./start.sh logs
```

Expected local ports:

- Read API and Suite Status: `127.0.0.1:8790`
- Switchboard UI: `8787`
- Palimpsest UI: `8788`

## Notes

- The read API is stdlib Python and serves redacted/materialized Suite v1 data.
- One local SQLite DB is the backend: `runtime/suite-v1.5.sqlite3`.
- JSON files are import/bootstrap sources only.
- Streamlit is the only external Python runtime dependency for the two product UIs.
- Runtime logs are under `runtime/logs/`: `read-api.log`, `switchboard-ui.log`,
  `palimpsest-ui.log`.
- Runtime commands: `./start.sh start`, `./start.sh stop`,
  `./start.sh reload`, `./start.sh restart`, `./start.sh status`,
  `./start.sh logs`, `./start.sh tail`.
- `live` lanes are status-visible and running. `partial` and `hold` lanes are
  status-visible only; they are not end-to-end live.
- Held actions remain held by `suite-data-gate.json`.
- To replace/bootstrap data, edit `suite-data-gate.json` and source JSON files
  with redacted data in the same shapes, then run `./start.sh reload` and let
  SQLite rebuild. Do not claim a separate importer exists in this package.
- If `.47` should expose only Switchboard plus hooks/structured files, keep
  Palimpsest private or firewall-local; do not treat it as a required public
  `.47` product surface without a separate approval.
