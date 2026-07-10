# Suite operating guide

This directory intentionally contains only current documentation. Architecture
history, review packets, imports, snapshots, versioned plans, and archived
copies are not runtime truth.

## Sources of truth

Use these in order:

1. The user's latest explicit direction and handwritten architecture.
2. `architecture/suite-architecture.v1.json`.
3. PostgreSQL migrations and current application code.
4. `architecture/SUITE-ARCHITECTURE.md`, which is generated from the JSON
   contract.
5. This guide and `documentation/API.md`.

No Markdown file, export, cache, Redis key, Redpanda event, generated Obsidian
note, or pratikr.com bundle may override PostgreSQL truth.

## Clean start

1. Copy `.env.example` to the ignored `.env`, fill every required value, and
   set mode `600`.
2. Keep the fixed production identities unless the architecture changes:
   project `suite-runtime`, database/user `suite`, web `8788`, PostgreSQL
   `5433`, Redis `6379`, Redpanda `9092`, topic
   `suite.actions.events`, group `suite-action-consumer`.
3. Run `./suite setup`, then `./suite start`.
4. Create the first owner bearer token once with
   `python -m backend.api_v2 token-create`; keep its output outside the
   repository in a mode-`600` file.
5. Use `./suite status` and the API health routes to verify readiness.

Collectors are opt-in. A blank `SUITE_COLLECTORS_CONFIG` means no external
collector runs. Missing external credentials or sources must be reported as
unconfigured, never shown as successful or replaced with sample data.

## Runtime ownership

The root command owns only `web` and `orchestrator`. It stops processes only
when recorded PID, process group, command, working directory, and start identity
still match. Infrastructure is scoped by the configured Compose project.

The orchestrator contains:

- one durable job worker;
- one outbox publisher;
- exactly one broker consumer in the canonical production group;
- an allowlisted scheduler that submits collector jobs.

The Matrix communications deployment is a separate source subsystem. The Suite
runtime must not stop or delete its containers or bind-mounted data.

## Generated consumption

- Agent Ops files are generated from current `agentops` rows and may be
  deleted and rebuilt.
- Obsidian export writes only inside its managed generated root. It does not
  overwrite user-authored notes.
- pratikr.com bundles include only public-safe, accepted Father rows.
- Media references use logical IDs and hashes; product responses do not expose
  local absolute paths.

## Final proof gate

Before a production reset or final commit, prove:

- fresh Agent Ops write, read, search, Father link, and generated-file rebuild;
- repository mention, inventory, and organized working-copy flow;
- media metadata and proof registration;
- job submit, broker delivery, retry/idempotency, and terminal status;
- Obsidian status and generated export;
- pratikr.com status and public-safe bundle;
- truthful status for every empty or unconfigured external lane;
- Redis-down PostgreSQL fallback;
- restart recovery with one broker consumer;
- desktop and mobile UI with no failed requests or console errors.

Old exports and historical AI chats are not imported during this rebuild.
Legacy deletion is verified against the exact read-only inventory in
`backend/runtime/reset/cleanup.py`.
