# Palimpsest RAG Lane

This directory backs Suite's Palimpsest RAG consumption lane.

## Contract

- Durable truth remains Postgres `palimpsest`.
- RAG collections are rebuildable vector indexes over father rows.
- Child/source tables feed Palimpsest first; RAG reads father packets.
- `/api/rag/search` uses sqlite-vec vector search only.
- No keyword fallback is exposed as RAG.

## Backend

- Vector backend: `sqlite-vec` embedded SQLite extension.
- Installed package version: `0.1.9`.
- Server port: none. The vector backend is loaded in-process by Python.
- Persistence root: `/Users/p/Desktop/suite/agent-ops/rag/collections`.
- Active product collections:
  - `palimpsest_text`
  - `palimpsest_media`
- Legacy/source evidence collections:
  - `x_text`
  - `x_media`

## Models and Keys (final policy, CEO 2026-07-05)

- TEXT collection (`palimpsest_text`): `qwen/qwen3-embedding-4b` via
  OPENROUTER, 2560d - live-priced cheapest ($0.02/M, tied with
  text-embedding-3-small; qwen chosen as newer). Annotation quality carries
  text recall; the model is deliberately the cheap one.
- MEDIA collection (`palimpsest_media`): `gemini-embedding-2` (multimodal:
  image input verified live, 3072d) via the GOOGLE endpoint - OpenRouter's
  /embeddings is text-only (verified live 2026-07-05), so the small free
  Google key's one embedding job is this multimodal space.
- CHAT (Whis + agents): OpenRouter primary (`deepseek/deepseek-chat-v3-0324`),
  Gemini flash fallback (the Google key is small + flash-only by design).
- Key sources: OpenRouter -> env / suite secrets / pratikr .env.local
  (resolver in backend/children/_shared/llm_chat.py). Google ->
  runtime/secrets/google-gemini.json. Key values are never printed.
- Old 3072d gemini-2 text vectors: archived at
  collections/palimpsest_text.gemini2-3072d.bak (never mix spaces).
- Media pending: agent-ops/rag/resume_when_quota_resets.py (armed, media-only)
  fills the multimodal space when the Google key's daily quota resets.

## Benchmark (planned, notes so nothing is lost)

Goal: same image -> (a) multimodal space (gemini-embedding-2 on pixels) vs
(b) its annotation text -> text space (qwen3-4b). Compare top-k neighbors for
quality. Prereq: media space filled + annotation text per image (Enrichment
lane). Output: small table in agent-ops/reports/, then decide which space
media queries default to.

## Files

| File | Purpose |
|---|---|
| `store.py` | sqlite-vec `Collection` wrapper with insert/search/count/info |
| `common.py` | Gemini embedding config and X document helpers |
| `ingest_palimpsest.py` | transfers father Palimpsest rows into active RAG collections |
| `bootstrap_palimpsest_from_x_text.py` | maps existing `x_text` vectors into `palimpsest_text` |
| `bootstrap_palimpsest_from_x_media.py` | maps existing `x_media` vectors into `palimpsest_media` |
| `query.py` | local vector-only query helper for direct collection checks |
| `hook_inject.py` | Claude hook bridge that calls the same Palimpsest retrieval layer |
| `x-corpus.md` | extracted local tweet corpus/resource evidence |

## Commands

```sh
PY=/Users/p/Desktop/suite/runtime/venv/bin/python

# Fresh father transfer. Currently blocked if Gemini returns quota 429.
$PY agent-ops/rag/ingest_palimpsest.py --kind tweet --limit 100 --batch-size 25 --media-limit 25

# Bootstrap from already-collected X vectors without external model calls.
$PY agent-ops/rag/bootstrap_palimpsest_from_x_text.py
$PY agent-ops/rag/bootstrap_palimpsest_from_x_media.py

# Verify collection state.
$PY - <<'PYCODE'
import sys
from pathlib import Path
sys.path.insert(0, str(Path("agent-ops/rag").resolve()))
from common import MEDIA_DIM, TEXT_DIM
from store import Collection
for name, dim in [("palimpsest_text", TEXT_DIM), ("palimpsest_media", MEDIA_DIM)]:
    print(Collection(name, dim).info())
PYCODE
```

## API and MCP

- Status: `GET http://127.0.0.1:8790/api/rag/status`
- Sources: `GET http://127.0.0.1:8790/api/rag/sources`
- Search: `GET http://127.0.0.1:8790/api/rag/search?q=...`
- Transfer: `POST http://127.0.0.1:8790/api/rag/transfer`
- MCP host: `/Users/p/Desktop/suite/runtime/venv/bin/python /Users/p/Desktop/suite/backend/father/palimpsest_mcp_server.py serve`
- MCP CLI proof:
  - `runtime/venv/bin/python backend/father/palimpsest_mcp_server.py list-tools`
  - `runtime/venv/bin/python backend/father/palimpsest_mcp_server.py call search_palimpsest --args '{"query":"sqlite vec portable vector database","k":3,"offline":true}'`
