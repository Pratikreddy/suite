# Palimpsest RAG Decision Record - 2026-07-04

## Scope

This records the product RAG lane installed in Suite on 2026-07-04:

- father Palimpsest rows are the source list and consumption spine
- active vector collections are `palimpsest_text` and `palimpsest_media`
- the UI presents father source rows on the left and vector collections on the right
- selected father rows transfer into embeddings through `/api/rag/transfer`
- agent/MCP access uses the same retrieval layer as the API
- no keyword fallback is exposed as RAG

## Decision

Chosen backend: `sqlite-vec` embedded SQLite vector store.

Chosen repo/resource:

- Tweet corpus evidence: `/Users/p/Desktop/suite/agent-ops/rag/x-corpus.md:3460-3478`
- Structured tweet metadata evidence: `/Users/p/Desktop/suite/agent-ops/rag/collections/x_text/meta.jsonl:326`
- Upstream project URL verified separately from installed package lookup: `https://github.com/asg017/sqlite-vec`

Why this is the Suite product choice now:

- The collected tweet resource explicitly describes `sqlite-vec` as a small portable vector database powered by SQLite for on-device RAG.
- The same corpus lines state it is a SQLite extension written in C with no dependencies and dual MIT/Apache-2.0 licensing.
- The same corpus lines name the capability set Suite needs for a local-first lane: Python support, L2/cosine/Hamming distance, binary quantization path, Matryoshka slicing, and local or remote embedding integration.
- Suite already runs Postgres/Palimpsest as durable truth and Redis/Redpanda as derived infrastructure. RAG vectors are a rebuildable consumption index over father rows, so an embedded SQLite vector backend fits the product boundary without adding a second server control plane.
- Persistence lives inside the Suite/Agent Ops collection directory and stays portable with the repo-local runtime.

Installed backend proof:

- Install command: `runtime/venv/bin/python -m pip install sqlite-vec`
- Installed version command: `runtime/venv/bin/python - <<'PY' ... import sqlite_vec ... PY`
- Installed version: `0.1.9`
- Python package path: `/Users/p/Desktop/suite/runtime/venv/lib/python3.13/site-packages/sqlite_vec/__init__.py`
- Runtime dependency recorded in `/Users/p/Desktop/suite/runtime/docker/requirements.txt`
- Server port: none. `sqlite-vec` is embedded in SQLite and loaded in-process by Python.
- Persistence path: `/Users/p/Desktop/suite/agent-ops/rag/collections/<collection>/store.sqlite3`

## Ranked Tweet-Backed Alternatives

1. `sqlite-vec` - selected.
   Evidence: `/Users/p/Desktop/suite/agent-ops/rag/x-corpus.md:3460-3478`, `/Users/p/Desktop/suite/agent-ops/rag/collections/x_text/meta.jsonl:326`.
   Product fit: local-first, embedded, portable, Python-capable, no vector server port, supports cosine/L2/Hamming and binary quantization. This is the best fit for a Palimpsest consumption index that must be rebuildable from father truth.

2. Gemini Embedding 2 - selected as embedding model layer, not vector DB.
   Evidence: `/Users/p/Desktop/suite/agent-ops/rag/x-corpus.md:18940-18946`, Gemini API quickstart repo evidence at `/Users/p/Desktop/suite/agent-ops/rag/x-corpus.md:4001-4008`.
   Product fit: one model family can put text and media into the same embedding space. Current blocker is provider quota on fresh embedding calls, not Suite architecture.

3. Qdrant binary quantization - not selected for the current embedded lane.
   Evidence: `/Users/p/Desktop/suite/agent-ops/rag/x-corpus.md:2601-2617`.
   Rejection reason: the tweet evidence points to self-hosted Qdrant for binary embeddings. That is appropriate when Suite needs a server-backed vector service, multi-process remote serving, or larger binary/Hamming deployment. It adds a vector server and port now, while the selected corpus-backed `sqlite-vec` path already supports local binary quantization and Hamming without a server.

4. Milvus plus LlamaIndex binary quantization - not selected for the current embedded lane.
   Evidence: `/Users/p/Desktop/suite/agent-ops/rag/x-corpus.md:9298-9343`.
   Rejection reason: the tweet evidence describes a larger document-ingest/index/retrieval architecture using LlamaIndex, binary quantization, Milvus, and Hamming retrieval. It is a switch target when Suite needs a dedicated vector database service and larger vector indexes.

5. LlamaIndex knowledge graph and GraphRAG - not selected as the base vector DB.
   Evidence: `/Users/p/Desktop/suite/agent-ops/rag/x-corpus.md:1570-1580` and `/Users/p/Desktop/suite/agent-ops/rag/x-corpus.md:2833-2844`.
   Rejection reason: these are graph retrieval/orchestration layers. They become appropriate when Palimpsest needs relation-aware multi-hop retrieval over father packets, not just semantic search over father rows and media annotations.

6. Code Context MCP - not selected for Palimpsest RAG.
   Evidence: `/Users/p/Desktop/suite/agent-ops/rag/x-corpus.md:7398-7409`, structured metadata at `/Users/p/Desktop/suite/agent-ops/rag/collections/x_text/meta.jsonl:584`.
   Rejection reason: the tweet evidence describes semantic codebase indexing for coding agents. Suite needs Palimpsest father packet retrieval across data lanes. MCP access was implemented over the Suite retrieval layer instead.

7. phidata - not selected as vector backend.
   Evidence: `/Users/p/Desktop/suite/agent-ops/rag/x-corpus.md:1490-1501`, repo URL in corpus `https://github.com/phidatahq/phidata`.
   Rejection reason: it is an assistant/application framework with memory/actions, not the vector index backend for Palimpsest father rows.

8. Shubhamsaboo/awesome-llm-apps - not selected as stack.
   Evidence: `/Users/p/Desktop/suite/agent-ops/rag/x-corpus.md:7732-7741`, structured metadata at `/Users/p/Desktop/suite/agent-ops/rag/collections/x_text/meta.jsonl:590`.
   Rejection reason: it is a catalog/tutorial resource, not a Suite runtime backend.

Switch triggers:

- switch to Qdrant or Milvus if vector indexes must be shared across processes/hosts, served remotely, partitioned at larger scale, or tuned around production binary/Hamming ANN indexes
- add LlamaIndex/GraphRAG if retrieval must reason over explicit relationships between Palimpsest entities instead of only vector-nearest father packets
- add Code Context MCP only for codebase-specific semantic search, not for the general Palimpsest memory lane
- replace Gemini embedding calls only if quota, cost, privacy, or latency requires a local embedding model or a different provider under Suite key policy

## Implemented Shape

Backend code:

- `/Users/p/Desktop/suite/agent-ops/rag/store.py` now uses `sqlite-vec` virtual tables instead of NumPy brute-force search.
- `/Users/p/Desktop/suite/backend/api/read_api.py` exposes truthful RAG status, source listing, transfer, and vector-only search fields.
- `/Users/p/Desktop/suite/backend/father/palimpsest_rag_access.py` uses API-first retrieval and local sqlite-vec vector retrieval only when explicitly requested.
- `/Users/p/Desktop/suite/backend/father/palimpsest_mcp_server.py` hosts tools over the same access layer.
- `/Users/p/Desktop/suite/agent-ops/rag/query.py` is vector-only.
- `/Users/p/Desktop/suite/agent-ops/rag/hook_inject.py` calls `search_palimpsest` instead of direct collection search.

UI:

- `/Users/p/Desktop/suite/frontend/suite.html` RAG panel shows backend, version, port/no-port, model names, key source, collection counts, vector counts, last embed time, and no keyword fallback state.
- Left panel is father Palimpsest source rows.
- Right panel is RAG/vector collection state.
- Transfer control posts selected father rows to `/api/rag/transfer`.

Collections:

- Active text collection: `palimpsest_text`
- Active media collection: `palimpsest_media`
- Legacy direct tweet collections preserved as evidence/source import lanes: `x_text`, `x_media`

## Embedding and Ingestion Evidence

Configured models:

- text embedding model: `gemini-embedding-2`
- media embedding model: `gemini-embedding-2`
- configured key source: `/Users/p/Desktop/suite/runtime/secrets/google-gemini.json`
- no secret values were printed

External calls:

- Fresh Gemini embedding calls were attempted.
- Fresh Gemini calls failed with HTTP 429 `RESOURCE_EXHAUSTED`.
- Quota metric: `generativelanguage.googleapis.com/embed_content_free_tier_requests`
- Quota limit reported by provider response: `1000`
- Current sanitized quota proof: `/Users/p/Desktop/suite/agent-ops/proof/2026-07-04-rag-sqlite-vec/gemini-429-quota-proof.json`
- Current provider retry info: `retryDelay=44s`

Fresh embedding probe commands attempted against a narrow X source-system slice:

- `runtime/venv/bin/python agent-ops/rag/ingest_palimpsest.py --kind tweet --source-system x_scraper --limit 5 --batch-size 5 --media-limit 2`
- `runtime/venv/bin/python agent-ops/rag/ingest_palimpsest.py --kind tweet --source-system x_scraper --limit 5 --batch-size 5 --media-limit 0`

Structured API blocker:

- `GET http://127.0.0.1:8790/api/rag/search?q=sqlite%20vec%20portable%20vector%20database&k=3`
- response: HTTP 503
- response fields: `backend=sqlite-vec`, `access_method=sqlite_vec_vector`, `vector_backend=true`, `fallback=false`, `keyword_fallback=false`, `text_collection_count=962`, `media_collection_count=30`
- error: `gemini embedding failed: HTTP Error 429: Too Many Requests`

No weakening fallback was added. Query embedding is blocked by the provider quota, and the API reports that blocker instead of keyword-searching father rows.

Bootstrap used to materialize father collections from already-collected tweet embeddings:

- text bootstrap script: `/Users/p/Desktop/suite/agent-ops/rag/bootstrap_palimpsest_from_x_text.py`
- media bootstrap script: `/Users/p/Desktop/suite/agent-ops/rag/bootstrap_palimpsest_from_x_media.py`
- no external model calls are made by these bootstrap scripts
- provenance stored in vector metadata: `embedding_bootstrap_source=x_text` or `x_media`, `embedding_model=gemini-embedding-2`, bootstrap timestamp, source record id, and Palimpsest id
- current command proof: `runtime/venv/bin/python agent-ops/rag/bootstrap_palimpsest_from_x_text.py --dry-run` saved to `/Users/p/Desktop/suite/agent-ops/proof/2026-07-04-rag-sqlite-vec/bootstrap-text-dry-run.json`
- current command proof: `runtime/venv/bin/python agent-ops/rag/bootstrap_palimpsest_from_x_media.py --dry-run` saved to `/Users/p/Desktop/suite/agent-ops/proof/2026-07-04-rag-sqlite-vec/bootstrap-media-dry-run.json`

Counts after bootstrap:

- active father tweet rows checked: 1,545 active `tweet` father rows total
- live source-system split: 1,196 `x_fx_recapture`, 349 `x_scraper`
- `palimpsest_text`: 962 sqlite-vec rows
- `palimpsest_media`: 30 sqlite-vec rows
- total active product vectors: 992
- last active insert timestamp observed by status: `2026-07-04T17:20:29Z`

Persistence:

- `/Users/p/Desktop/suite/agent-ops/rag/collections/palimpsest_text/store.sqlite3`
- `/Users/p/Desktop/suite/agent-ops/rag/collections/palimpsest_media/store.sqlite3`

## Proof

Vector backend proof:

- proof file: `/Users/p/Desktop/suite/agent-ops/proof/2026-07-04-rag-sqlite-vec/sqlite-vec-vector-search-proof.json`
- proof method: stored-vector search over `palimpsest_text` using sqlite-vec
- payload fields: `access_method=sqlite_vec_vector`, `backend=sqlite-vec`, `vector_backend=true`, `fallback=false`, `keyword_fallback=false`, `collection_count=962`
- rank 1 result: `item:1ac54930d174580c81fe8a3bc3278194`, source record `1819276123433263115`, title `@_philschmid post`, score `1.0`

API proof:

- `./start.sh restart read-api`
- live service: read API on port `8790`
- `GET /api/rag/status` reports backend `sqlite-vec`, version `v0.1.9`, no port, 2 active collections, 992 active vectors, model `gemini-embedding-2`, key source `runtime/secrets/google-gemini.json`, keyword fallback disabled
- `GET /api/rag/sources?kind=tweet&q=sqlite-vec&limit=5` returns father row `item:1ac54930d174580c81fe8a3bc3278194` with `indexed_text=true`, `image_count=1`, and `source_label=source: father`

MCP proof:

- search tool command: `runtime/venv/bin/python backend/father/palimpsest_mcp_server.py call search_palimpsest --args '{"query":"sqlite vec portable vector database","k":3,"offline":true}'`
- search output status: structured error due Gemini 429
- search output fields: `access_method=local_sqlite_vec`, `backend=sqlite-vec`, `vector_backend=true`, `fallback=false`, `keyword_fallback=false`
- search proof file: `/Users/p/Desktop/suite/agent-ops/proof/2026-07-04-rag-sqlite-vec/mcp-search-tool-proof.json`
- packet tool command: `runtime/venv/bin/python backend/father/palimpsest_mcp_server.py call get_palimpsest_packet --args '{"id":"item:1ac54930d174580c81fe8a3bc3278194","offline":true}'`
- packet proof file: `/Users/p/Desktop/suite/agent-ops/proof/2026-07-04-rag-sqlite-vec/mcp-packet-tool-proof.json`
- packet output status: `ok`, access method `local_collection_lookup`, collection `palimpsest_text`, source record `1819276123433263115`

UI proof:

- screenshot: `/Users/p/Desktop/suite/agent-ops/proof/2026-07-04-rag-sqlite-vec/rag-ui-sqlite-vec-status.png`
- metrics JSON: `/Users/p/Desktop/suite/agent-ops/proof/2026-07-04-rag-sqlite-vec/rag-ui-sqlite-vec-status.json`
- UI metrics: `has_sqlite_vec=true`, `has_gemini_model=true`, `has_no_keyword_fallback=true`, `has_palimpsest_text=true`, `has_palimpsest_media=true`
- browser proof errors: `console_errors=[]`, `failed_requests=[]`
- proof browser was closed after screenshot capture

Hook audit:

- Claude settings path checked: `/Users/p/.claude/settings.json`
- configured hook: `UserPromptSubmit`
- command points at `/Users/p/Desktop/suite/agent-ops/rag/hook_inject.py`
- hook now calls the Suite `search_palimpsest` access layer instead of direct collection search
- injection is not proven live because query embedding currently returns Gemini 429; test input exited `0` with no injected context, which is expected fail-open behavior

Matrix/Whis contract:

- `/Users/p/Desktop/suite/backend/children/communications/matrix_rag_bot.py` imports `search_palimpsest` from `backend.father.palimpsest_rag_access`
- `start.sh` manages this as `matrix-whis-rag`
- current reload proof: `./start.sh restart matrix-whis-rag` stopped PID `11314` and started PID `55714`
- this means Matrix/Whis uses the same retrieval contract; current query embedding blocker applies there too

## Remaining Work and Risk

Not complete because of external provider quota:

- fresh embedding of all 1,545 father tweet rows
- fresh text-query embedding for live `/api/rag/search`
- fresh media embedding beyond the 30 already-collected media vectors
- live proof of Claude prompt-context injection returning context

Complete locally:

- real vector backend installed and used
- NumPy brute-force store bypassed/replaced
- father-backed active collections materialized
- API status/source/transfer/search contract wired truthfully
- UI status and transfer surface wired
- MCP tools wired to the same retrieval layer
- Matrix/Whis wired to the same retrieval contract
- keyword fallback disabled for RAG search

Rollback/switch path:

- `sqlite-vec` collections are rebuildable from father Palimpsest rows and source child evidence.
- To switch to Qdrant or Milvus, keep the `/api/rag/*` and `palimpsest_rag_access.py` contract stable, add a backend adapter under `agent-ops/rag/store.py` or adjacent module, re-embed/reindex father rows, then update `/api/rag/status` to expose server port and backend state.
- No user approval is needed to continue fresh embedding once Gemini quota is available under existing Suite key policy. User approval is needed before adding a new persistent vector server or changing provider/key policy.

## Confidence

- Vector backend integration: 0.92. Proof includes installed package, sqlite-vec persistence, migrated counts, and stored-vector sqlite-vec search output.
- API product contract: 0.86. Status/source/search/transfer are wired and live, but fresh search returns the truthful Gemini 429 blocker.
- UI product surface: 0.88. Screenshot and metrics show the required backend/model/count/transfer surface with no browser errors.
- MCP access: 0.82. Packet lookup works through the MCP host; search tool reaches the same vector layer but fresh query embedding is quota-blocked.
- Claude prompt-context injection: 0.20. Hook is configured and patched to the same retrieval contract, but no live context injection is proven while Gemini query embedding returns 429.
