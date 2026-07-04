# Palimpsest RAG Agent Access

Local/private access for agents and Matrix replies lives in three small files:

- `backend/father/palimpsest_rag_access.py` - retrieval client. Primary path is the local Suite read API endpoint `/api/rag/search`; offline fallback is read-only keyword search over local file-backed RAG collections.
- `backend/children/communications/matrix_rag_bot.py` - Matrix Whis command responder. It replies only to addressed messages such as `!whis <query>`, `whis: <query>`, `!palimpsest <query>`, or `!rag <query>`.
- `backend/father/palimpsest_mcp_server.py` - tiny stdio JSON-RPC/MCP-style tool server exposing `search_palimpsest(query,k)` and `get_palimpsest_packet(id)`.

## Matrix bot

Function-level render, no Matrix network and no send:

```sh
PY=/Users/p/Desktop/suite/runtime/venv/bin/python
$PY backend/children/communications/matrix_rag_bot.py render \
  --message '!whis local rag agents' \
  --offline
```

Dry-run Matrix sync, reads local Matrix only and does not send:

```sh
$PY backend/children/communications/matrix_rag_bot.py once --kind tweet --offline
```

Actual replies require local Matrix credentials/config and an explicit send gate:

```sh
$PY backend/children/communications/matrix_rag_bot.py watch --kind tweet --send
```

The bot uses the existing communications Matrix config from
`data/children/communications/matrix/.env` and the collector token cache. It does
not ingest or materialize source rows; the existing Matrix collector still owns
that path.

## Agent tool server

Print help:

```sh
$PY backend/father/palimpsest_mcp_server.py --help
```

List tools:

```sh
$PY backend/father/palimpsest_mcp_server.py list-tools
```

One-shot local/offline tweet search, no external services:

```sh
$PY backend/father/palimpsest_mcp_server.py --offline call search_palimpsest \
  --args '{"query":"local rag agents","kind":"tweet","k":3}'
```

Run as a stdio tool server:

```sh
$PY backend/father/palimpsest_mcp_server.py serve
```

By default retrieval prefers `PALIMPSEST_RAG_API` or `http://127.0.0.1:8790`.
Non-local API hosts are refused unless `PALIMPSEST_RAG_ALLOW_REMOTE=1` is set.
Use `--offline` when a command must avoid the local endpoint and any embedding
calls it may trigger.

## Notes

- Matrix defaults to Whis naming and `kind=tweet`, so the first useful behavior is:
  ask Whis in Matrix, retrieve matching tweet packets from Palimpsest/RAG, reply
  with packet ids, snippets, timestamps, and X status URLs.
- Retrieval order is local API `/api/rag/search`, then local Palimpsest father
  keyword search, then the existing tweet collection fallback while
  `palimpsest_text` is still being populated.
- Redis, Kafka, and ClickHouse are not involved.
- Real Matrix sends are gated by `--send`; local proof should use `render`.
