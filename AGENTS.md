# Suite Agent Instructions

## Source of truth

- The checked-in architecture contract is `architecture/suite-architecture.v1.json`.
- The original hand-drawn source is `architecture/source/CANONICAL-MAP.png`.
- PostgreSQL is the only durable runtime database.
- `suite_data_registry` is the Mother/control table for identity, row types,
  source lanes, consumption lanes, privacy, and cardinality.
- `palimpsest` is the Father timeline, search, and normal product-read spine.
- Typed Child tables store source detail and admin evidence. A Child-table UI
  read must be visibly labeled `source: child table/internal`.
- Normal product UI reads Father projections and labels them
  `source: palimpsest father`.

## Agent Ops

- Agent Ops is the singular PostgreSQL `agentops` table.
- A permanent `agent-ops` source folder is forbidden.
- Validated writes use the `agentops_direct` source lane and append a new
  version; rows are not edited in place.
- Markdown, JSON, and agent-context files are disposable consumption output
  generated from current table rows. Generated files are never durable truth.

## Runtime

- `./suite` is the only production command surface. Use `./suite setup`,
  `./suite start`, `./suite status`, `./suite logs`, and `./suite stop`.
- The managed application set is exactly two processes:
  - `web`: same-origin FastAPI API v2 and modular SPA on `127.0.0.1:8788`.
  - `orchestrator`: jobs, transactional outbox delivery, the sole broker
    consumer, and configured collector scheduling.
- The Compose project is `suite-runtime`.
- Redis is a rebuildable derived cache. UI correctness must fall back to
  PostgreSQL/Palimpsest when Redis is cold, stale, or unavailable.
- Redpanda topic `suite.actions.events` sequences actions. Exactly one member
  may own group `suite-action-consumer`.
- Business truth must never exist only in Redis or Redpanda.
- ClickHouse is disabled. Do not start or probe it without explicit approval;
  if approved later it may only be an analytical mirror.

## Collectors and integrations

- The closed collector registry has 13 approved typed lanes. Unconfigured providers
  must report `unconfigured`; they must not invent data or call a provider.
- Repository inventory of `/Users/p/Desktop/twitter-x-repos-all` is read-only.
  Never execute downloaded repository code during inventory or review.
- Obsidian and Pratikr outputs are generated consumption artifacts. Their
  database receipts remain truth; temporary generated test trees are removed.
- Pratikr website-event pulling must remain honestly unconfigured until the
  fixed server URL and token are supplied.
- Preserve Matrix containers, data, signing keys, and credentials unless a
  request explicitly places Matrix in scope.

## API and UI

- API v2 is default-deny and exposes only routes in its machine manifest.
- Mutations require declared scopes, idempotency where specified, explicit
  confirmation where specified, audit events, and safe error envelopes.
- Never return secrets, absolute local paths, raw job payloads, or storage
  locations over HTTP.
- UI counts, cards, and tables must be API-backed. Do not infer totals from a
  loaded page or use fake balances, counts, statuses, or source claims.
- Buttons show selected state, then loading, then the real result.
- Keep card text contained with snippets, line clamps, paging, read-more, or
  scrollable fixed areas.

## Proof and verification

- Store current before/after screenshots and sanitized machine evidence under
  `proof/final/`.
- If proof becomes Suite data, ingest it through the Media collector so it has
  Child and Father identities; do not create a second proof source folder.
- For backend changes, run syntax checks, focused tests, and live endpoint
  probes before reporting done.
- For frontend changes, run `npm test` in `frontend/app` and capture the live UI.
- `./suite-test` is the authoritative isolated 14-gate system suite. It must
  use guarded scratch databases and isolated broker identities, never live data.
- Close browser/headless processes and remove generated test vaults, scratch
  databases, and test containers before completion.
- Do not commit until the repository cleanup, live proof, and final tests pass.

## GitHub account routing

- `gh` has two GitHub accounts on `github.com`: `pratikreddy9` and
  `Pratikreddy`.
- Keep `pratikreddy9` active by default unless the repository owner requires
  `Pratikreddy`.
- The Git remote owner is authoritative; folder location is only a hint.
- `/Users/p/Desktop/work` usually maps to `pratikreddy9`.
- `/Users/p/Desktop/main` usually maps to `Pratikreddy`.
- Known exceptions:
  - `/Users/p/Desktop/main/statements/switchboard` maps to
    `pratikreddy9/switchboard`.
  - `/Users/p/Desktop/work/slp/aichat/api_backend` maps to
    `Pratikreddy/ai-chat`.
  - `/Users/p/Desktop/work/claude-code-voice` maps to
    `Pratikreddy/claude-code-voice`.
- Before any commit, push, or pull request, run `gh auth status`,
  `git remote -v`, and `git config --local --get user.email`; confirm the
  origin owner and intended account match.
- Do not rewrite remotes or introduce SSH aliases unless HTTPS authentication
  fails or stricter separation is explicitly requested.
- Do not write repository documentation from a name alone. Inspect code,
  entrypoints, dependencies, and current docs first.
