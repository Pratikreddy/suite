"""Father-only RAG status, source coverage, and restored sqlite-vec search."""

from __future__ import annotations

from pathlib import Path

from psycopg2.extras import RealDictCursor

from backend.children._shared.annotation import _openrouter_api_key_with_source
from backend.father.palimpsest_rag_access import local_vector_search
from backend.father.rag.common import MEDIA_DIM, MULTIMODAL_EMBED_MODEL, TEXT_DIM, TEXT_EMBED_MODEL
from backend.father.rag.store import Collection

from ..context import RequestContext
from ..errors import ApiError
from ..manifest import RouteRegistry, RouteSpec
from ..models import RagRequest
from ..read_cache import cache_key, redis_first_read


TEXT_COLLECTION = "palimpsest_text"
MEDIA_COLLECTION = "palimpsest_media"


def _collection_root(context: RequestContext) -> Path:
    root = Path(str(context.config.extensions.get("suite_root") or "")).resolve()
    return root / "data" / "father" / "rag" / "collections"


def _collection_info(context: RequestContext, name: str, dim: int) -> dict[str, object]:
    info = Collection(name, dim, root=_collection_root(context)).info()
    return {
        "name": name,
        "backend": str(info.get("backend") or "sqlite-vec"),
        "backend_version": str(info.get("backend_version") or ""),
        "vector_backend": bool(info.get("vector_backend")),
        "count": int(info.get("count") or 0),
        "dim": int(info.get("dim") or dim),
        "last_inserted_at": str(info.get("last_inserted_at") or ""),
        "active": True,
        "kind": "father_media" if name == MEDIA_COLLECTION else "father_text",
        "model": MULTIMODAL_EMBED_MODEL if name == MEDIA_COLLECTION else TEXT_EMBED_MODEL,
    }


def status(context: RequestContext) -> dict[str, object]:
    def load() -> dict[str, object]:
        connection = context.connection()
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute("SELECT count(*) AS total FROM palimpsest WHERE state='active'")
                father_total = int(cursor.fetchone()["total"])
                cursor.execute("""
                    SELECT kind,count(*) AS total FROM palimpsest
                    WHERE state='active' GROUP BY kind ORDER BY total DESC,kind
                """)
                by_kind = {str(row["kind"]): int(row["total"]) for row in cursor.fetchall()}
            connection.rollback()
        finally:
            connection.close()
        text = _collection_info(context, TEXT_COLLECTION, TEXT_DIM)
        media = _collection_info(context, MEDIA_COLLECTION, MEDIA_DIM)
        _key, key_source = _openrouter_api_key_with_source()
        return {
            "schema_version": "suite-rag-status-v2",
            "source_label": "source: palimpsest father; vectors: rebuildable sqlite-vec cache",
            "backend": "sqlite-vec",
            "vector_backend": True,
            "openrouter_key_present": bool(_key),
            "key_source": key_source or "missing",
            "configured": bool(_key),
            "key_error": "" if _key else "OpenRouter key is not configured in Wallet",
            "text_model": TEXT_EMBED_MODEL,
            "media_model": MULTIMODAL_EMBED_MODEL,
            "collections": [text, media],
            "collection_count": 2,
            "index_count": int(text["count"]) + int(media["count"]),
            "father": {"total": father_total, "by_kind": by_kind},
            "source_count": father_total,
        }

    return redis_first_read(
        context.config.extensions.get("redis_client"),
        key=cache_key("rag.status", {}),
        loader=load,
        ttl_seconds=30,
    )


def sources(context: RequestContext) -> dict[str, object]:
    params = context.request.query_params
    if set(params.keys()) - {"limit", "kind", "q"}:
        raise ApiError(400, "invalid_rag_sources", "RAG source filters are invalid", audit=True)
    try:
        limit = max(1, min(int(params.get("limit") or 80), 300))
    except ValueError:
        raise ApiError(400, "invalid_rag_sources", "RAG source limit is invalid", audit=True)
    kind = str(params.get("kind") or "").strip()
    query = str(params.get("q") or "").strip()

    def load() -> dict[str, object]:
        text_keys = Collection(TEXT_COLLECTION, TEXT_DIM, root=_collection_root(context)).existing_keys()
        media_counts = Collection(MEDIA_COLLECTION, MEDIA_DIM, root=_collection_root(context)).key_counts("palimpsest_id")
        clauses = ["state='active'"]
        values: list[object] = []
        if kind:
            clauses.append("kind=%s")
            values.append(kind)
        if query:
            clauses.append("search_vector @@ websearch_to_tsquery('simple', %s)")
            values.append(query)
        connection = context.connection()
        try:
            with connection.cursor(cursor_factory=RealDictCursor) as cursor:
                cursor.execute(f"""
                    SELECT palimpsest_id,kind,title,summary,event_at,source_system,
                           source_record_id,privacy_level::text AS privacy_level,
                           word_count,jsonb_array_length(links) AS media_count
                    FROM palimpsest WHERE {' AND '.join(clauses)}
                    ORDER BY event_at DESC,palimpsest_id DESC LIMIT %s
                """, (*values, limit))
                rows = [dict(row) for row in cursor.fetchall()]
            connection.rollback()
        finally:
            connection.close()
        for row in rows:
            father_id = str(row["palimpsest_id"])
            row["palimpsest_id"] = father_id
            row["indexed"] = father_id in text_keys
            row["indexed_text"] = row["indexed"]
            row["indexed_media_count"] = int(media_counts.get(father_id, 0))
        return {
            "schema_version": "suite-rag-sources-v2",
            "source_label": "source: palimpsest father",
            "limit": limit,
            "kind": kind,
            "q": query,
            "rows": rows,
        }

    return redis_first_read(
        context.config.extensions.get("redis_client"),
        key=cache_key("rag.sources", {"limit": limit, "kind": kind, "q": query}),
        loader=load,
        ttl_seconds=30,
    )


def search(context: RequestContext) -> dict[str, object]:
    body = context.body
    assert isinstance(body, RagRequest)
    raw = local_vector_search(
        body.query,
        k=min(50, max(body.limit * 5, body.limit)),
        collection_root=_collection_root(context),
    )
    if raw.get("status") == "error":
        raise ApiError(503, "rag_vector_search_unavailable", "Vector search is unavailable")
    hits = [row for row in raw.get("results", []) if isinstance(row, dict)]
    ids = [str(row.get("palimpsest_id") or "") for row in hits if row.get("palimpsest_id")]
    if not ids:
        return {
            "schema_version": "suite-rag-search-v2", "status": "empty",
            "source_label": "source: palimpsest father; vectors: rebuildable sqlite-vec cache",
            "backend": "sqlite-vec", "vector_backend": True, "results": [],
        }
    clauses = ["state='active'", "palimpsest_id=ANY(%s)", "privacy_level::text=ANY(%s)"]
    values: list[object] = [ids, body.privacy_levels]
    if body.source_systems:
        clauses.append("source_system=ANY(%s)")
        values.append(body.source_systems)
    if body.kinds:
        clauses.append("kind=ANY(%s)")
        values.append(body.kinds)
    if body.event_from:
        clauses.append("event_at >= %s")
        values.append(body.event_from)
    if body.event_to:
        clauses.append("event_at <= %s")
        values.append(body.event_to)
    connection = context.connection()
    try:
        with connection.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute(f"""
                SELECT palimpsest_id,kind,title,summary,source_system,source_record_id,event_at
                FROM palimpsest WHERE {' AND '.join(clauses)}
            """, tuple(values))
            fathers = {str(row["palimpsest_id"]): dict(row) for row in cursor.fetchall()}
        connection.rollback()
    finally:
        connection.close()
    results = []
    for hit in hits:
        father_id = str(hit.get("palimpsest_id") or "")
        father = fathers.get(father_id)
        if father is None:
            continue
        results.append({
            "palimpsest_id": father_id,
            "packet_id": father_id,
            "score": float(hit.get("score") or 0),
            "collection": str(hit.get("collection") or ""),
            "kind": str(father.get("kind") or ""),
            "title": str(father.get("title") or father_id),
            "summary": str(father.get("summary") or ""),
            "snippet": str(hit.get("snippet") or father.get("summary") or ""),
            "source_system": str(father.get("source_system") or ""),
            "source_record_id": str(father.get("source_record_id") or ""),
            "timestamp": father.get("event_at"),
        })
        if len(results) >= body.limit:
            break
    return {
        "schema_version": "suite-rag-search-v2",
        "status": "ok" if results else "empty",
        "source_label": "source: palimpsest father; vectors: rebuildable sqlite-vec cache",
        "backend": "sqlite-vec", "vector_backend": True, "results": results,
    }


def register(registry: RouteRegistry) -> None:
    registry.register(RouteSpec(
        route_id="rag.status", method="GET", path="/v2/rag/status", module="rag",
        handler=status, mutation=False, scopes=("read",), response_schema="suite-rag-status-v2",
        description="Redis-first Father and rebuildable vector-cache status without storage paths.",
    ))
    registry.register(RouteSpec(
        route_id="rag.sources", method="GET", path="/v2/rag/sources", module="rag",
        handler=sources, mutation=False, scopes=("read",), response_schema="suite-rag-sources-v2",
        description="Redis-first Father source coverage for RAG.",
    ))
    registry.register(RouteSpec(
        route_id="rag.vector-search", method="POST", path="/v2/rag/search", module="rag",
        handler=search, mutation=False, scopes=("read",), request_model=RagRequest,
        response_schema="suite-rag-search-v2", csrf_for_session=False,
        description="Vector search over rebuildable embeddings with exact Father filters.",
    ))
