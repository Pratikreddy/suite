# Suite

Local-first personal data platform: every artifact (AI chats, tweets, meetings,
media, finances, tasks, notes, agent-ops records...) is compressed onto one
searchable timeline spine ("Palimpsest") backed by Postgres, served by a single
read API, and rendered by a single-file HTML UI.

All facts below are live-verified as of 2026-07-02.

## Architecture

```
collectors/sync ──> Postgres (truth) ──> Redis (derived read cache) ──> read API :8790 ──> UI :8788
                        │                       fallback: API reads Postgres directly
                        └── Redpanda (action-event orchestration, delivery/locking proof only)
```

### Data model — mother / father / children

| Layer | Table(s) | Role |
|---|---|---|
| Mother | `suite_data_registry` | Control/id registry: every row type, source lane, consumption lane, id rule, privacy rule, content type, and annotation version is a registered id. No id exists outside the mother except each row's own unique id. |
| Father | `palimpsest` | The spine: one row per item with compressed `search_text` from child content, `body_text`, metadata, and deterministic `palimpsest_id` (uuid5). Product/default reads come from here. |
| Children | `aichats`, `x`, `meetings`, `media`, `switchboard`, `agentops`, `articles`, `maps`, `charts`, `youtube`, `notes`, `communications`, `finances` | Source-detail/ingest evidence, joined by `palimpsest_id` FK. Read directly only by labeled admin/source-detail/tool exception routes. |

Every API payload states its source: `source: palimpsest father` or
`source: child table/internal`. The confidence gate enforces both directions.

Row shape examples (live counts): `aichats` 461,842 rows compressed to 6,847
fathers (chat/message/tool_call/token_receipt/model_usage row types);
`palimpsest` ~21,800 rows total.

## Services and ports

Managed by `./start.sh start|stop|reload|restart <svc>|status|logs`:

| Service | Port | What |
|---|---|---|
| read-api | 8790 | `backend/api/read_api.py` — all `/api/*` routes + `/switchboard` (plain HTML) |
| palimpsest-ui | 8788 | `backend/api/ui_server.py` serving `frontend/suite.html` (one file, no build step) |
| action-consumer | — | `backend/sync/action_consumer.py`, Kafka group `suite-action-consumer` |
| portchecker | — | uptime sampler → `runtime/logs/portchecker.jsonl` |

Infra, started by `./start.sh start` and also available through
`./start.sh infra-start|infra-stop|infra-status`
(`docker-compose.infra.yml`):

| Service | Port | Role |
|---|---|---|
| postgres@16 (brew, not docker) | 5433 | truth (`suite` db, user `p`, trust auth; `./start.sh start` starts/waits for this service; a separate 5432 PG belongs to another project — never touch) |
| redis | 6379 | derived read cache only, TTL ~120s per route, full route coverage accounting at `/api/infra/status` |
| redpanda | 9092/19092 | topic `suite.actions.events`; consumer proves delivery/locking only (`full_kafka_executor=false`) |

ClickHouse is removed from compose and disabled. Matrix is part of the default
Suite runtime; set `SUITE_MATRIX_ENABLED=0` only for a minimal local run.
Metabase remains behind `SUITE_METABASE_ENABLED` and defaults off.

Engine switch: `runtime/suite-db.json` (`postgres` ⇄ `sqlite` rollback; the
sqlite file is a stale snapshot — do not analyze it as truth). Always run
Python with `runtime/venv/bin/python` (system python lacks psycopg2).

## Hard rules (enforced, not aspirational)

- Postgres/Palimpsest is the only durable truth. Redis is rebuildable cache;
  UI correctness must never depend on it being warm (fallback proven by
  stopping Redis live).
- Exactly one Kafka consumer in the group. A second member steals the single
  partition and the tracked heartbeat silently flatlines (live incident
  2026-07-02: 4 zombie in-container members). The consumer purges stale group
  members at startup; never clean up consumers by killing `docker exec`.
- AI is only for annotation/extraction/transformation — never math, never
  replacing a pure-Python function.
- Canonical agent-ops ledgers are chmod 444; the only write path is
  `python3 agent-ops/agent_ops_write.py --key <lane> --agent <who> --content ...`.
- Wide sparse single tables are intentional. Do not split/normalize; document
  sparsity via the registry instead.

## Tests and gates

```
for t in backend/tests/test_*.py; do runtime/venv/bin/python "$t"; done
SUITE_CONFIDENCE_API=http://127.0.0.1:8790 runtime/venv/bin/python backend/tools/suite_confidence_gate.py --json
```

10 test files (~236 checks). The confidence gate runs 12 gates
(identity/tie-out, father search compression, mother registrar + metadata,
lane registry, compressed projection, API source contract, aichat hot-path
schema safety, redis/kafka truth, cost/latency ledger, annotation versioning)
and prints `completion_permission: GRANTED|DENIED`. Gate PASS with a tolerance
threshold is not the same claim as "count is zero" — state actual numbers when
reporting.

Unit-test caveat learned the hard way: tests that set
`SUITE_ACTION_EVENTS_DISABLE_POSTGRES=1` do not cover the live Postgres path;
keep at least one live-path test per queue/ledger feature.

UI verification: drive `http://localhost:8788` with puppeteer-core + installed
Chrome (headless), assert zero console errors and zero failed requests, save
screenshots under `agent-ops/proof/<date-slug>/`.

## Repo layout

```
backend/
  api/        read_api.py (~18k lines, all routes), ui_server.py, db.py (sqlite-API-compatible
              psycopg2 adapter + dialect translation), portchecker.py, bootstrap.py
  mother/     schema.py (all table DDL incl. suite_data_registry)
  children/   per-lane sync/ingest (aichats, x, media, meetings, ...), _shared/annotation.py
  sync/       manager.py (registry + mother metadata), action_queue.py, action_events.py,
              action_consumer.py, telemetry_ledger.py, palimpsest_projection.py
  tools/      suite_confidence_gate.py, suite_father_search_backfill.py
  tests/      10 self-running test files (no pytest needed)
frontend/     suite.html — the entire UI, inline CSS/JS
data/         per-child source + runtime artifact stores (gitignored except grandfathered files)
agent-ops/    canonical ledgers (444), agent_ops_write.py, generated/ handoffs, proof/ artifacts
documentation/ dated historical design/review docs (not living docs — see AGENTS.md for contracts)
runtime/      venv, logs, pids, engine config (gitignored except suite-db*.json)
```

## Roadmap state (2026-07-02)

Done: view layer, Postgres cutover, Redis full read-cache, Redpanda consumer,
confidence gates, father search compression, mother id registrar, direct-write
spine for aichats/meetings. Not started: paid annotation runs (#9-#12 scaffolding
exists, zero rows annotated), Ollama embeddings (#14), Milvus RAG (#13), and
the planned `.47`-machine pull (same lanes: aichats, sys docs, switchboard;
agent-ops lane on `.47` likely doesn't exist yet).
