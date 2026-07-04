# 2026-07-04 Whis RAG Matrix Agent Access

## State

- Matrix Whis responder is implemented at `backend/children/communications/matrix_rag_bot.py`.
- Default Matrix trigger is `!whis <query>` or `whis: <query>`.
- Default retrieval kind is `tweet`, matching the Palimpsest father `kind` value.
- Retrieval order is:
  1. local read API `/api/rag/search`
  2. local Palimpsest father keyword fallback
  3. existing file-backed tweet RAG collection fallback
- Real Matrix sends are gated by `--send`.
- `start.sh` now manages `matrix-whis-rag` when `SUITE_MATRIX_WHIS_RAG_ENABLED=1`
  (default on with Matrix enabled).
- No browser-backed X collector should run for this path.

## Agent/MCP Access

- Shared access layer: `backend/father/palimpsest_rag_access.py`.
- Stdio tool server: `backend/father/palimpsest_mcp_server.py`.
- Tools exposed:
  - `search_palimpsest`
  - `get_palimpsest_packet`
- `search_palimpsest` accepts `kind`, so agents can request `kind=tweet`.

## UI/API State

- RAG API endpoints exist in `backend/api/read_api.py`:
  - `GET /api/rag/status`
  - `GET /api/rag/sources`
  - `GET /api/rag/search`
  - `POST /api/rag/transfer`
- RAG search reads father `palimpsest` rows and falls back to father keyword search when the embedding collection is empty or unavailable.
- RAG UI page exists in `frontend/suite.html` and uses live father kind counts for its kind filter.
- X media rendering now recognizes video refs and renders playable video elements where local video refs exist.

## Proof

All proof below was local-only:

```sh
runtime/venv/bin/python -m py_compile \
  backend/api/read_api.py \
  backend/father/palimpsest_rag_access.py \
  backend/father/palimpsest_mcp_server.py \
  backend/children/communications/matrix_rag_bot.py \
  backend/children/communications/tools.py \
  backend/tests/test_palimpsest_rag_agent_access.py
```

```text
exit 0
```

```sh
runtime/venv/bin/python -m pytest -q backend/tests/test_palimpsest_rag_agent_access.py
```

```text
5 passed
```

```sh
runtime/venv/bin/python backend/children/communications/matrix_rag_bot.py \
  render --message '!whis Gemini retrieval' --kind tweet --offline
```

```text
matched=true
reply starts with "Whis: Gemini retrieval"
access=local_father_keyword
returned tweet father packets with X status URLs
```

```sh
runtime/venv/bin/python backend/father/palimpsest_mcp_server.py --offline \
  call search_palimpsest --args '{"query":"Gemini retrieval","kind":"tweet","k":2}'
```

```text
status=ok
access_method=local_father_keyword
source_label=source: palimpsest father
returned X status URLs for tweet packets
```

```sh
./start.sh restart matrix-whis-rag
./start.sh status
```

```text
matrix-whis-rag alive=yes
log=runtime/logs/matrix-whis-rag.log
send_enabled=true
kind=tweet
```

```sh
node --check /tmp/suite-inline-script.js
git diff --check -- frontend/suite.html backend/api/read_api.py \
  backend/father/palimpsest_rag_access.py backend/father/palimpsest_mcp_server.py \
  backend/children/communications/matrix_rag_bot.py backend/children/communications/tools.py \
  backend/tests/test_palimpsest_rag_agent_access.py \
  documentation/2026-07-04-palimpsest-rag-agent-access.md
```

```text
exit 0
```

## Guardrail

The earlier accidental X tab burst came from the legacy browser-backed X collector path. `backend/children/x/tools.py` now defaults to no-browser recapture/media/sync; browser discovery requires explicit `--discover-browser`.
