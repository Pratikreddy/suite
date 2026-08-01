"""Versioned offline lexical retrieval over accepted Father projections."""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime
from typing import Any, Callable, Iterable, Mapping, Sequence

from .father import search_father


OFFLINE_RAG_VERSION = "offline-father-lexical-v1"
EmbeddingAdapter = Callable[[str, Sequence[Mapping[str, Any]]], Mapping[str, float]]


class OfflineRagError(ValueError):
    pass


def _tokens(value: Any) -> list[str]:
    return [
        token.lower()
        for token in re.findall(r"[A-Za-z0-9_@#.-]{2,}", str(value or ""))
        if token.strip(".-")
    ]


def _document_tokens(row: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    title = _tokens(row.get("title"))
    body = _tokens(
        " ".join(
            str(row.get(field) or "")
            for field in ("summary", "body_text", "source_system", "kind", "tags")
        )
    )
    return title, body


def retrieve_offline(
    connection: Any,
    query: str,
    *,
    limit: int = 10,
    privacy_levels: Iterable[str] | None = None,
    source_systems: Iterable[str] | None = None,
    kinds: Iterable[str] | None = None,
    event_from: datetime | str | None = None,
    event_to: datetime | str | None = None,
    embedding_adapter: EmbeddingAdapter | None = None,
) -> dict[str, Any]:
    """Retrieve without keys/network; an optional adapter may only rerank filtered rows."""

    q = str(query or "").strip()
    terms = _tokens(q)
    if not terms:
        raise OfflineRagError("query must include searchable terms")
    row_limit = max(1, min(int(limit), 50))
    candidate_limit = min(100, max(30, row_limit * 10))
    candidate_query = " OR ".join(dict.fromkeys(terms[:20]))
    father = search_father(
        connection,
        candidate_query,
        limit=candidate_limit,
        privacy_levels=privacy_levels,
        source_systems=source_systems,
        kinds=kinds,
        event_from=event_from,
        event_to=event_to,
    )
    candidates = [dict(row) for row in father["results"]]
    document_parts = [_document_tokens(row) for row in candidates]
    document_frequency: Counter[str] = Counter()
    for title_tokens, body_tokens in document_parts:
        document_frequency.update(set(title_tokens) | set(body_tokens))
    unique_terms = list(dict.fromkeys(terms))
    count = max(1, len(candidates))
    lexical_scores: dict[str, float] = {}
    for row, (title_tokens, body_tokens) in zip(candidates, document_parts, strict=True):
        title_count = Counter(title_tokens)
        body_count = Counter(body_tokens)
        score = float(row.get("fts_rank") or 0.0)
        matched = 0
        for term in unique_terms:
            frequency = title_count[term] * 4.0 + min(body_count[term], 8)
            if frequency:
                matched += 1
                inverse_frequency = math.log((count + 1) / (document_frequency[term] + 1)) + 1.0
                score += frequency * inverse_frequency
        score += (matched / max(1, len(unique_terms))) * 3.0
        lexical_scores[str(row["palimpsest_id"])] = score

    adapter_scores: dict[str, float] = {}
    adapter_status = "not_configured"
    adapter_error = ""
    if embedding_adapter is not None and candidates:
        safe_candidates = tuple(
            {
                "palimpsest_id": row["palimpsest_id"],
                "title": row["title"],
                "summary": row["summary"],
                "snippet": row["snippet"],
                "kind": row["kind"],
                "source_system": row["source_system"],
                "privacy_level": row["privacy_level"],
            }
            for row in candidates
        )
        try:
            proposed = embedding_adapter(q, safe_candidates)
            if not isinstance(proposed, Mapping):
                raise TypeError("embedding adapter must return palimpsest_id -> score")
            permitted_ids = set(lexical_scores)
            for key, value in proposed.items():
                key_text = str(key)
                number = float(value)
                if key_text in permitted_ids and math.isfinite(number):
                    adapter_scores[key_text] = number
            adapter_status = "reranked" if adapter_scores else "ignored_empty"
        except Exception as exc:
            adapter_status = "failed_offline_fallback"
            adapter_error = f"{type(exc).__name__}: {exc}"[:500]

    ranked = []
    for row in candidates:
        identifier = str(row["palimpsest_id"])
        lexical = lexical_scores.get(identifier, 0.0)
        combined = lexical
        if adapter_scores:
            combined += adapter_scores.get(identifier, 0.0) * 0.25
        row["rag_score"] = combined
        row["lexical_score"] = lexical
        row["optional_adapter_score"] = adapter_scores.get(identifier)
        ranked.append(row)
    ranked.sort(
        key=lambda row: (
            -float(row["rag_score"]),
            str(row.get("event_at") or ""),
            str(row["palimpsest_id"]),
        )
    )
    results = ranked[:row_limit]
    return {
        "schema_version": "suite-offline-rag-result-v1",
        "retrieval_version": OFFLINE_RAG_VERSION,
        "status": "ok" if results else "empty",
        "query": q,
        "limit": row_limit,
        "candidate_count": len(candidates),
        "source": "postgresql.palimpsest",
        "source_label": "source: palimpsest father",
        "accepted_only": True,
        "network_used": False,
        "paid_embeddings_used": False,
        "privacy_filter_preserved": True,
        "optional_adapter": {
            "status": adapter_status,
            "error": adapter_error,
            "can_add_candidates": False,
        },
        "filters": father["filters"],
        "father_generation": father["father_generation"],
        "results": results,
    }
