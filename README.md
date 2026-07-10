# Suite

Suite is a local-first personal information system. It collects source evidence
into typed Child tables, assigns identity and rules through the Mother registry,
and publishes clean product rows through the Palimpsest Father.

The handwritten design is encoded and validated in
`architecture/suite-architecture.v1.json`. The readable generated contract is
`architecture/SUITE-ARCHITECTURE.md`.

## Runtime

Suite has one command and exactly two application processes:

- `web`: FastAPI, API v2, and the modular browser app on
  `http://127.0.0.1:8788`.
- `orchestrator`: the job worker, outbox publisher, sole Redpanda consumer,
  and configured collector scheduler.

Project-scoped Compose runs PostgreSQL, Redis, and Redpanda. PostgreSQL is the
only durable runtime truth. Redis is a disposable read cache. Redpanda orders
actions; it is not product storage. ClickHouse is disabled.

```bash
cp .env.example .env
chmod 600 .env
# Fill the required private values in .env.

./suite setup
./suite start
./suite status
./suite logs web
./suite logs orchestrator
./suite stop
```

The command rejects missing or conflicting configuration, unknown services,
unpinned infrastructure images, unsafe ports, multiple production consumers,
and any attempt to fall back to SQLite.

## Data contract

```text
source -> typed Child detail -> Mother identity/rules -> Palimpsest Father -> product
```

- `suite_data_registry` is Mother: identity, lane, privacy, cardinality, and
  relationship rules.
- Typed Child tables retain source-specific detail and evidence.
- `palimpsest` is Father: the normal product, search, RAG, and timeline read
  surface.
- Agent Ops is the `agentops` PostgreSQL table. Tools may generate disposable
  files from it, but a folder is never its source of truth.
- Whis is an assistant interface over communications, memory, tools, and
  abilities; it is not a durable source table.
- Obsidian and pratikr.com are generated consumption views over approved Father
  rows. Their files are rebuildable and never become truth.

Old exports and old AI chats are intentionally excluded from the clean rebuild.

## Repository layout

- `architecture/` — executable architecture contract and its source image.
- `backend/db/migrations/` — empty-database PostgreSQL foundation.
- `backend/collectors/` — bounded, checkpointed source ingestion.
- `backend/projection/` — Child-to-Father projection.
- `backend/agentops/` — Agent Ops table API and generated-file consumption.
- `backend/api_v2/` — authenticated, default-deny API.
- `backend/jobs/` — durable jobs, retries, dead letters, and outbox delivery.
- `backend/integrations/` — generated Obsidian and pratikr.com views.
- `backend/runtime/` — one runtime command, two app processes, and pinned infra.
- `frontend/app/` — modular browser UI.
- `tests/system/` — end-to-end, failure, restart, browser, and performance gates.
- `proof/final/` — final desktop/mobile screenshots and proof manifest.
- `vendor/` — intentionally selected reference repositories; not runtime code.

The downloaded reference corpus at `/Users/p/Desktop/twitter-x-repos-all` is
source material outside this repository. Suite records repository mentions
first, then creates organized working copies only through the repositories
workflow.

## Verification

```bash
runtime/venv/bin/python architecture/validate_contract.py
runtime/venv/bin/python -m pytest -q
runtime/venv/bin/python tests/system/run.py
```

UI work is complete only with browser proof, no failed requests, and no console
errors. Production data reset and legacy deletion happen only after the empty
database and full system gates pass.

Current operating notes are in `documentation/README.md`; the API contract is
in `documentation/API.md`. Dependency and collector configuration live beside
their code under `backend/runtime/`.
