# Suite API v2

Base URL: `http://127.0.0.1:8788`

The browser app and API are served by the same FastAPI process. OpenAPI and
development documentation endpoints are disabled. `GET /v2/manifest` is the
machine-readable route authority.

## Security

`GET /v2/health/live` is the only unauthenticated API route. Other routes
require either:

- `Authorization: Bearer <token>`; or
- the short-lived HttpOnly browser session created by
  `POST /v2/auth/session`.

Create a bearer credential from the repository root without putting the
PostgreSQL DSN on the command line:

```bash
SUITE_POSTGRES_DSN='postgresql://...' \
  runtime/venv/bin/python -m backend.api_v2 token-create \
  --principal local-owner --role owner \
  --scope read --scope admin --scope spend --scope destructive \
  --scope review --scope export --scope agentops.write \
  --scope collectors.write --scope repos.write \
  --scope model_gate.run --scope jobs.write \
  --label initial-owner --expires-hours 8760
```

The secret is returned once. Suite stores only its hash.

Mutating routes may additionally require:

- `Idempotency-Key: <unique value>`;
- `X-Suite-Confirm: <exact route_id>` for consequential actions;
- `X-CSRF-Token` and an allowed exact `Origin` when using a browser session.

Requests are body-limited, rate-limited, schema-validated, path-redacted, and
audited. Wildcard origins, ambiguous bearer-plus-cookie authentication, local
absolute paths in product payloads, duplicate JSON keys, and unknown routes are
rejected.

## Envelopes

Successful responses:

```json
{"ok":true,"data":{},"request_id":"uuid"}
```

Errors:

```json
{"ok":false,"error":{"code":"stable_code","message":"safe message"},"request_id":"uuid"}
```

Every response carries `X-Request-ID` and `Cache-Control: no-store`.

## Routes

| Area | Method and path | Purpose |
|---|---|---|
| Health | `GET /healthz` | Same-origin web-process liveness. |
| Health | `GET /v2/health/live` | Public API process liveness. |
| Health | `GET /v2/health/status` | Authenticated database/runtime status. |
| Manifest | `GET /v2/manifest` | Exact routes, scopes, and mutation rules. |
| Auth | `GET/POST /v2/auth/session` | Read or create a browser session. |
| Auth | `POST /v2/auth/logout` | Revoke the current browser session. |
| Father | `GET /v2/father/browse` | Filtered Palimpsest product rows. |
| Father | `GET /v2/father/{palimpsest_id}` | One Father row. |
| Search | `GET /v2/search` | Lexical Father search. |
| RAG | `POST /v2/rag/retrieve` | Read-only retrieval over accepted Father rows. |
| Signals | `GET /v2/signals` | Father rows with explicit signal evidence. |
| Agent Ops | `GET/POST /v2/agentops/entries` | Read or append current table truth. |
| Collectors | `GET /v2/collectors/status` | Configuration and checkpoint status. |
| Collectors | `POST /v2/collectors/execute` | Run one bounded allowlisted collector. |
| Jobs | `GET/POST /v2/jobs` | List or submit durable work. |
| Jobs | `GET /v2/jobs/{job_id}` | One job and terminal state. |
| Jobs | `GET /v2/jobs/{job_id}/events` | Ordered job receipts. |
| Jobs | `POST /v2/jobs/{job_id}/cancel` | Confirmed cancellation. |
| Jobs | `POST /v2/jobs/{job_id}/replay-dead-letter` | Idempotent dead-letter replay. |
| Repositories | `GET /v2/repos` | Father-backed repository inventory. |
| Repositories | `POST /v2/repos/mentions` | Record repository source evidence first. |
| Model gate | `GET /v2/model-gate/status` | Gate readiness and policy. |
| Model gate | `GET /v2/model-gate/receipts/{receipt_id}` | One durable model receipt. |
| Model gate | `POST /v2/model-gate/validate` | Validate packet/schema/hash without a provider call. |
| Model gate | `POST /v2/model-gate/run` | Confirmed, wallet-gated provider run. |
| Model gate | `POST /v2/model-gate/review` | Append an approval/rejection review. |
| Tools | `GET /v2/tools` | UI-facing capability catalogue from the manifest. |
| Media | `GET /v2/media/{media_public_id}` | Safe logical media metadata. |
| Obsidian | `GET /v2/integrations/obsidian/status` | Generated-view readiness. |
| Obsidian | `POST /v2/integrations/obsidian/exports` | Confirmed generated export. |
| Obsidian | `GET /v2/integrations/obsidian/exports/{export_id}` | Export receipt. |
| Pratikr | `GET /v2/integrations/pratikr/status` | Public-bundle readiness. |
| Pratikr | `POST /v2/integrations/pratikr/bundles` | Confirmed public-safe bundle. |
| Pratikr | `GET /v2/integrations/pratikr/events/status` | Event-source configuration status. |
| Pratikr | `POST /v2/integrations/pratikr/events/pull` | Bounded event pull through the collector contract. |

Use the manifest rather than duplicating scopes or confirmation rules in a
client. The modular UI binds actions by `route_id`, so an unregistered or
renamed route fails visibly instead of silently calling a fallback.
