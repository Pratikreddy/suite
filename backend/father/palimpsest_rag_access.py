#!/usr/bin/env python3
"""Small local/private access layer for Palimpsest RAG retrieval.

The primary path is the Suite read API's local `/api/rag/search` endpoint.
Offline mode uses the same local sqlite-vec collections directly. It does not
fall back to keyword scans.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Iterable, Mapping


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_API_BASE = "http://127.0.0.1:8790"
DEFAULT_COLLECTION_ROOT = ROOT / "agent-ops" / "rag" / "collections"
DEFAULT_COLLECTIONS = ("palimpsest_text", "palimpsest_media")
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _compact(value: Any, max_chars: int = 4000) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3].rstrip() + "..."


def _terms(query: str) -> list[str]:
    return [term.lower() for term in re.findall(r"[A-Za-z0-9_@#]{2,}", query or "") if term.strip()]


def _snippet(text: str, query: str, window: int = 220) -> str:
    compact = _compact(text, 8000)
    if not compact:
        return ""
    lowered = compact.lower()
    terms = _terms(query)
    start = 0
    for term in terms:
        found = lowered.find(term)
        if found >= 0:
            start = max(0, found - window // 3)
            break
    snippet = compact[start : start + window].strip()
    if start > 0:
        snippet = "..." + snippet
    if start + window < len(compact):
        snippet = snippet.rstrip() + "..."
    return snippet


def _private_api_base(base_url: str | None = None) -> str:
    raw = (base_url or os.environ.get("PALIMPSEST_RAG_API") or DEFAULT_API_BASE).strip().rstrip("/")
    parsed = urllib.parse.urlparse(raw)
    host = parsed.hostname or ""
    if host not in LOCAL_HOSTS and os.environ.get("PALIMPSEST_RAG_ALLOW_REMOTE") != "1":
        raise ValueError(
            f"Refusing non-local Palimpsest RAG API host {host!r}; set PALIMPSEST_RAG_ALLOW_REMOTE=1 to override"
        )
    if parsed.scheme not in {"http", "https"}:
        raise ValueError(f"Unsupported Palimpsest RAG API scheme: {parsed.scheme!r}")
    return raw


def _get_json(path: str, params: Mapping[str, Any], *, base_url: str | None = None, timeout: float = 8.0) -> dict[str, Any]:
    api_base = _private_api_base(base_url)
    query = urllib.parse.urlencode({key: value for key, value in params.items() if value not in (None, "")})
    url = f"{api_base}{path}"
    if query:
        url = f"{url}?{query}"
    req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw or "{}")
        except json.JSONDecodeError:
            raise error
        if isinstance(payload, dict):
            payload.setdefault("http_status", error.code)
            payload.setdefault("http_reason", error.reason)
            return payload
        raise error
    payload = json.loads(body or "{}")
    if not isinstance(payload, dict):
        raise ValueError("Palimpsest RAG API returned non-object JSON")
    return payload


def _collection_names(collections: Iterable[str] | None = None) -> list[str]:
    if collections is not None:
        return [str(item).strip() for item in collections if str(item).strip()]
    raw = os.environ.get("PALIMPSEST_RAG_COLLECTIONS") or ",".join(DEFAULT_COLLECTIONS)
    return [item.strip() for item in raw.split(",") if item.strip()]


def _iter_collection_rows(collection_root: Path, collections: Iterable[str] | None = None) -> Iterable[tuple[str, dict[str, Any]]]:
    for name in _collection_names(collections):
        path = collection_root / name / "meta.jsonl"
        if not path.exists():
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                yield name, row


def _row_text(row: Mapping[str, Any]) -> str:
    parts = [
        row.get("title"),
        row.get("summary"),
        row.get("text"),
        row.get("author"),
        row.get("source_system"),
        row.get("source_record_id"),
        row.get("post_url"),
    ]
    return "\n".join(str(part or "") for part in parts if part)


def _normalize_hit(row: Mapping[str, Any], *, query: str, score: float, collection: str) -> dict[str, Any]:
    packet_id = str(row.get("palimpsest_id") or row.get("doc_id") or row.get("id") or "")
    source_url = str(row.get("source_url") or row.get("post_url") or "")
    title = str(row.get("title") or row.get("author") or packet_id)
    text = _row_text(row)
    return {
        "palimpsest_id": packet_id,
        "packet_id": packet_id,
        "score": float(score),
        "kind": str(row.get("kind") or row.get("source_kind") or ""),
        "title": title,
        "summary": str(row.get("summary") or ""),
        "timestamp": str(row.get("timestamp") or row.get("happened_at") or row.get("captured_at") or ""),
        "source_system": str(row.get("source_system") or ("x" if source_url else "")),
        "source_record_id": str(row.get("source_record_id") or row.get("doc_id") or ""),
        "source_url": source_url,
        "snippet": _snippet(text, query),
        "collection": collection,
        "raw": dict(row),
    }


def local_vector_search(
    query: str,
    *,
    k: int = 8,
    kind: str = "",
    collection_root: Path | None = None,
    collections: Iterable[str] | None = None,
) -> dict[str, Any]:
    if not str(query or "").strip():
        return {"schema_version": "suite-palimpsest-retrieval-result-v1", "status": "error", "error": "query required", "results": []}
    try:
        rag_root = ROOT / "agent-ops" / "rag"
        if str(rag_root) not in sys.path:
            sys.path.insert(0, str(rag_root))
        from common import MEDIA_DIM, TEXT_DIM, MULTIMODAL_EMBED_MODEL, TEXT_EMBED_MODEL, embed_multimodal_texts, embed_texts, openrouter_key  # type: ignore
        from store import Collection  # type: ignore

        key = openrouter_key()
        limit = max(1, min(int(k or 8), 50))
        hits: list[dict[str, Any]] = []
        wanted = _collection_names(collections)
        root = collection_root or DEFAULT_COLLECTION_ROOT
        text_vector: list[float] | None = None
        media_vector: list[float] | None = None
        for name in wanted:
            dim = int(MEDIA_DIM if name.endswith("_media") else TEXT_DIM)
            collection = Collection(name, dim, root=root)
            if not collection.count():
                continue
            if name.endswith("_media"):
                if media_vector is None:
                    media_vector = embed_multimodal_texts([query], key)[0]
                vector = media_vector
            else:
                if text_vector is None:
                    text_vector = embed_texts([query], key)[0]
                vector = text_vector
            hits.extend(collection.search(vector, top_k=max(limit * 4, 32)))
        results: list[dict[str, Any]] = []
        for hit in sorted(hits, key=lambda item: float(item.get("score") or 0.0), reverse=True):
            if kind and str(hit.get("kind") or "") != kind:
                continue
            results.append(_normalize_hit(hit, query=query, score=float(hit.get("score") or 0.0), collection=str(hit.get("collection") or "")))
            if len(results) >= limit:
                break
        return {
            "schema_version": "suite-palimpsest-retrieval-result-v1",
            "status": "ok" if results else "empty",
            "q": query,
            "query": query,
            "limit": limit,
            "kind": kind,
            "access_method": "local_sqlite_vec",
            "backend": "sqlite-vec",
            "vector_backend": True,
            "fallback": False,
            "keyword_fallback": False,
            "model": TEXT_EMBED_MODEL,
            "text_model": TEXT_EMBED_MODEL,
            "media_model": MULTIMODAL_EMBED_MODEL,
            "key_source": "openrouter",
            "source": "palimpsest",
            "source_label": "source: local Palimpsest sqlite-vec RAG collection",
            "collection_root": str(root),
            "collections": wanted,
            "results": results,
        }
    except BaseException as error:  # noqa: BLE001 - SystemExit from missing key should become JSON
        return {
            "schema_version": "suite-palimpsest-retrieval-result-v1",
            "status": "error",
            "error": str(getattr(error, "code", error)),
            "q": query,
            "query": query,
            "limit": int(k or 8),
            "access_method": "local_sqlite_vec",
            "backend": "sqlite-vec",
            "vector_backend": True,
            "fallback": False,
            "keyword_fallback": False,
            "results": [],
        }


def _normalize_api_payload(payload: Mapping[str, Any], *, query: str, k: int, endpoint: str) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for item in payload.get("results") or []:
        if not isinstance(item, Mapping):
            continue
        packet_id = str(item.get("palimpsest_id") or item.get("packet_id") or item.get("doc_id") or "")
        results.append(
            {
                "palimpsest_id": packet_id,
                "packet_id": packet_id,
                "score": float(item.get("score") or 0.0),
                "distance": float(item.get("distance") or 0.0),
                "collection": str(item.get("collection") or ""),
                "backend": str(item.get("backend") or payload.get("backend") or ""),
                "vector_backend": bool(item.get("vector_backend") or payload.get("vector_backend")),
                "embedding_type": str(item.get("embedding_type") or ""),
                "kind": str(item.get("kind") or ""),
                "title": str(item.get("title") or packet_id),
                "summary": str(item.get("summary") or ""),
                "timestamp": str(item.get("timestamp") or ""),
                "source_system": str(item.get("source_system") or ""),
                "source_record_id": str(item.get("source_record_id") or ""),
                "source_url": str(item.get("source_url") or item.get("post_url") or ""),
                "snippet": str(item.get("snippet") or ""),
                "media_refs": item.get("media_refs") or [],
                "image_refs": item.get("image_refs") or [],
                "video_refs": item.get("video_refs") or [],
                "media_kind": str(item.get("media_kind") or ""),
                "media_path": str(item.get("media_path") or item.get("path") or ""),
                "raw": dict(item),
            }
        )
    return {
        "schema_version": "suite-palimpsest-retrieval-result-v1",
        "status": str(payload.get("status") or ("ok" if results else "empty")),
        "q": str(payload.get("q") or query),
        "query": str(payload.get("q") or query),
        "limit": int(payload.get("limit") or k),
        "access_method": str(payload.get("access_method") or "endpoint:/api/rag/search"),
        "endpoint": endpoint,
        "backend": str(payload.get("backend") or ""),
        "vector_backend": bool(payload.get("vector_backend")),
        "fallback": bool(payload.get("fallback")),
        "keyword_fallback": bool(payload.get("keyword_fallback")),
        "source": "palimpsest",
        "source_label": str(payload.get("source_label") or "source: palimpsest father"),
        "source_contract": payload.get("source_contract") or {},
        "collection": str(payload.get("collection") or ""),
        "collection_count": int(payload.get("collection_count") or 0),
        "results": results,
        "raw": dict(payload),
    }


def search_palimpsest(
    query: str,
    k: int = 8,
    *,
    kind: str = "",
    endpoint: str | None = None,
    timeout: float = 8.0,
    offline: bool = False,
    allow_local_fallback: bool = False,
    collection_root: Path | None = None,
    collections: Iterable[str] | None = None,
    collection: str = "",
) -> dict[str, Any]:
    if not str(query or "").strip():
        return {"schema_version": "suite-palimpsest-retrieval-result-v1", "status": "error", "error": "query required", "results": []}
    limit = max(1, min(int(k or 8), 50))
    if not offline:
        try:
            api_base = _private_api_base(endpoint)
            payload = _get_json(
                "/api/rag/search",
                {"q": query, "k": limit, "kind": kind, "collection": collection},
                base_url=api_base,
                timeout=timeout,
            )
            if "error" not in payload:
                normalized = _normalize_api_payload(payload, query=query, k=limit, endpoint=api_base)
                if normalized.get("results") or not allow_local_fallback:
                    return normalized
            if not allow_local_fallback:
                return {"schema_version": "suite-palimpsest-retrieval-result-v1", "status": "error", "error": payload.get("error"), "raw": payload, "results": []}
        except (OSError, ValueError, urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError) as error:
            if not allow_local_fallback:
                return {"schema_version": "suite-palimpsest-retrieval-result-v1", "status": "error", "error": str(error), "results": []}
    if offline or allow_local_fallback:
        wanted = [collection] if collection else collections
        return local_vector_search(query, k=limit, kind=kind, collection_root=collection_root, collections=wanted)
    return {
        "schema_version": "suite-palimpsest-retrieval-result-v1",
        "status": "error",
        "error": "RAG endpoint unavailable or empty; keyword fallback is disabled",
        "q": query,
        "query": query,
        "limit": limit,
        "kind": kind,
        "access_method": "endpoint:/api/rag/search",
        "source": "palimpsest",
        "source_label": "source: palimpsest father",
        "fallback": False,
        "keyword_fallback": False,
        "results": [],
    }


def search_palimpsest_sections(
    query: str,
    k: int = 3,
    *,
    kind: str = "tweet",
    endpoint: str | None = None,
    timeout: float = 8.0,
    offline: bool = False,
    allow_local_fallback: bool = False,
    collection_root: Path | None = None,
) -> dict[str, Any]:
    """Source-grouped retrieval: each source has bounded text and media lanes."""
    if not str(query or "").strip():
        return {"schema_version": "suite-palimpsest-retrieval-sections-v1", "status": "error", "error": "query required", "sections": [], "results": []}
    limit = max(1, min(int(k or 3), 10))
    source_id = str(kind or "all").strip() or "all"
    source_label = "Tweets" if source_id == "tweet" else source_id.replace("_", " ").title()
    section_specs = [
        ("text", "Text", "palimpsest_text"),
        ("multimodal", "Multimodal/media", "palimpsest_media"),
    ]
    sections: list[dict[str, Any]] = []
    combined: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for lane_id, lane_label, collection in section_specs:
        payload = search_palimpsest(
            query,
            k=limit,
            kind=("" if source_id == "all" else source_id),
            endpoint=endpoint,
            timeout=timeout,
            offline=offline,
            allow_local_fallback=allow_local_fallback,
            collection_root=collection_root,
            collection=collection,
        )
        results = [item for item in (payload.get("results") or []) if isinstance(item, Mapping)][:limit]
        section = {
            "id": f"{source_id}_{lane_id}",
            "source": source_id,
            "source_label": source_label,
            "lane": lane_id,
            "label": f"{source_label} - {lane_label}",
            "collection": collection,
            "limit": limit,
            "status": str(payload.get("status") or ("ok" if results else "empty")),
            "error": str(payload.get("error") or ""),
            "results": results,
            "raw": payload.get("raw") or {},
        }
        if section["error"]:
            errors.append({"section": section["id"], "error": section["error"]})
        sections.append(section)
        combined.extend(results)
    ok_sections = [section for section in sections if section.get("results")]
    status = "ok" if ok_sections else ("error" if errors and len(errors) == len(sections) else "empty")
    return {
        "schema_version": "suite-palimpsest-retrieval-sections-v1",
        "status": status,
        "q": query,
        "query": query,
        "kind": source_id,
        "limit": limit,
        "limit_per_section": limit,
        "source": source_id,
        "source_label": source_label,
        "source_contract": "source grouped retrieval over palimpsest_text and palimpsest_media",
        "access_method": "endpoint:/api/rag/search:sectioned",
        "backend": "sqlite-vec",
        "vector_backend": True,
        "fallback": False,
        "keyword_fallback": False,
        "sections": sections,
        "errors": errors,
        "error": "; ".join(item["error"] for item in errors) if errors else "",
        "results": combined,
    }


def get_palimpsest_packet(
    packet_id: str,
    *,
    endpoint: str | None = None,
    timeout: float = 8.0,
    offline: bool = False,
    collection_root: Path | None = None,
    collections: Iterable[str] | None = None,
) -> dict[str, Any]:
    wanted = str(packet_id or "").strip()
    if not wanted:
        return {"schema_version": "suite-palimpsest-packet-v1", "status": "error", "error": "id required"}
    if not offline:
        try:
            api_base = _private_api_base(endpoint)
            payload = _get_json("/api/rag/sources", {"q": wanted, "limit": 25}, base_url=api_base, timeout=timeout)
            for row in payload.get("rows") or []:
                if not isinstance(row, Mapping):
                    continue
                row_id = str(row.get("palimpsest_id") or row.get("packet_id") or "")
                if row_id == wanted:
                    return {
                        "schema_version": "suite-palimpsest-packet-v1",
                        "status": "ok",
                        "access_method": "endpoint:/api/rag/sources",
                        "endpoint": api_base,
                        "packet": dict(row),
                    }
        except (OSError, ValueError, urllib.error.URLError, urllib.error.HTTPError, json.JSONDecodeError):
            pass
    root = collection_root or DEFAULT_COLLECTION_ROOT
    for collection, row in _iter_collection_rows(root, collections):
        row_id = str(row.get("palimpsest_id") or row.get("doc_id") or row.get("id") or "")
        if row_id == wanted:
            return {
                "schema_version": "suite-palimpsest-packet-v1",
                "status": "ok",
                "access_method": "local_collection_lookup",
                "collection": collection,
                "packet": _normalize_hit(row, query=wanted, score=1.0, collection=collection),
            }
    return {
        "schema_version": "suite-palimpsest-packet-v1",
        "status": "not_found",
        "id": wanted,
        "access_method": "local_collection_lookup",
        "collection_root": str(root),
        "collections": _collection_names(collections),
    }


def context_block(payload: Mapping[str, Any], *, max_results: int = 5) -> str:
    lines = ["<palimpsest_context>"]
    lines.append(f"query: {payload.get('query') or payload.get('q') or ''}")
    lines.append(f"access_method: {payload.get('access_method') or ''}")
    for index, result in enumerate((payload.get("results") or [])[:max_results], start=1):
        if not isinstance(result, Mapping):
            continue
        source = result.get("source_url") or result.get("source_record_id") or result.get("source_system") or ""
        lines.append(f"{index}. id={result.get('packet_id') or result.get('palimpsest_id') or ''} score={float(result.get('score') or 0.0):.3f}")
        if source:
            lines.append(f"   source={source}")
        if result.get("timestamp"):
            lines.append(f"   timestamp={result.get('timestamp')}")
        if result.get("snippet"):
            lines.append(f"   snippet={_compact(result.get('snippet'), 500)}")
    lines.append("</palimpsest_context>")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local/private Palimpsest RAG retrieval client")
    sub = parser.add_subparsers(dest="command", required=True)
    search = sub.add_parser("search", help="search Palimpsest RAG")
    search.add_argument("query")
    search.add_argument("-k", "--k", type=int, default=8)
    search.add_argument("--kind", default="", help="optional Palimpsest father kind filter, for example x")
    search.add_argument("--endpoint", default="")
    search.add_argument("--offline", action="store_true", help="skip the local HTTP endpoint and use local sqlite-vec vector search")
    search.add_argument("--context", action="store_true", help="print prompt-ready context instead of JSON")
    packet = sub.add_parser("packet", help="lookup one Palimpsest packet/id")
    packet.add_argument("id")
    packet.add_argument("--endpoint", default="")
    packet.add_argument("--offline", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "search":
        payload = search_palimpsest(args.query, args.k, kind=args.kind, endpoint=args.endpoint or None, offline=args.offline)
        if args.context:
            print(context_block(payload))
        else:
            print(json.dumps(payload, indent=2, sort_keys=True))
        return 0 if payload.get("status") != "error" else 2
    payload = get_palimpsest_packet(args.id, endpoint=args.endpoint or None, offline=args.offline)
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0 if payload.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
