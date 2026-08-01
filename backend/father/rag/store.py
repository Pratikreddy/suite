"""sqlite-vec backed vector collections for Suite RAG.

Each collection is an embedded SQLite database under
collections/<name>/store.sqlite3. sqlite-vec owns vector search; meta.jsonl is
kept as a lightweight export/compatibility file for existing local tooling.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable

import sqlite_vec

# Collections are Suite data (rebuildable), not Agent Ops.
ROOT = Path(__file__).resolve().parents[3] / "data" / "father" / "rag" / "collections"
BACKEND = "sqlite-vec"
STORE_FILENAME = "store.sqlite3"


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalize(vector: Iterable[float], dim: int) -> list[float]:
    values = [float(value) for value in vector]
    if len(values) != dim:
        raise ValueError(f"vector dimension mismatch: got {len(values)}, expected {dim}")
    norm = math.sqrt(sum(value * value for value in values))
    if not norm:
        return [0.0] * dim
    return [value / norm for value in values]


def _score_from_l2(distance: float) -> float:
    # For normalized vectors, squared L2 distance is 2 - 2*cosine.
    score = 1.0 - ((float(distance) ** 2) / 2.0)
    return max(-1.0, min(1.0, score))


class Collection:
    def __init__(self, name: str, dim: int, *, root: Path | None = None) -> None:
        self.name = name
        self.dim = int(dim)
        self.root = root or ROOT
        self.dir = self.root / name
        self.db_path = self.dir / STORE_FILENAME
        self.meta_path = self.dir / "meta.jsonl"
        self.legacy_vectors_path = self.dir / "vectors.npy"
        self._ready = False

    def _connect(self) -> sqlite3.Connection:
        self.dir.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.enable_load_extension(True)
        sqlite_vec.load(conn)
        return conn

    def _ensure(self) -> None:
        if self._ready:
            return
        with self._connect() as conn:
            conn.execute(
                f"CREATE VIRTUAL TABLE IF NOT EXISTS vec_items USING vec0(embedding float[{self.dim}])"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS metadata (
                    rowid INTEGER PRIMARY KEY,
                    doc_id TEXT,
                    palimpsest_id TEXT,
                    key_file TEXT,
                    inserted_at TEXT NOT NULL,
                    data TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_metadata_doc_id ON metadata(doc_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_metadata_palimpsest_id ON metadata(palimpsest_id)")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS collection_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                INSERT INTO collection_meta(key, value) VALUES
                ('backend', ?),
                ('dim', ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value
                """,
                (BACKEND, str(self.dim)),
            )
            count = int(conn.execute("SELECT COUNT(*) FROM metadata").fetchone()[0])
        if count == 0 and self.meta_path.exists() and self.legacy_vectors_path.exists():
            self._migrate_legacy_numpy()
        self._ready = True

    def _migrate_legacy_numpy(self) -> None:
        import numpy as np

        vectors = np.load(self.legacy_vectors_path)
        metas: list[dict[str, Any]] = []
        with self.meta_path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip():
                    continue
                payload = json.loads(line)
                if isinstance(payload, dict):
                    metas.append(payload)
        if len(vectors) != len(metas):
            raise RuntimeError(
                f"legacy collection {self.name} is inconsistent: {len(vectors)} vectors vs {len(metas)} metadata rows"
            )
        self._insert_rows(vectors.tolist(), metas, append_meta=False, inserted_at=_now())

    def _insert_rows(
        self,
        vectors: list[list[float]],
        metas: list[dict[str, Any]],
        *,
        append_meta: bool = True,
        inserted_at: str | None = None,
    ) -> None:
        if len(vectors) != len(metas):
            raise ValueError("vectors/metas length mismatch")
        if not vectors:
            return
        inserted = inserted_at or _now()
        with self._connect() as conn:
            next_rowid = int(conn.execute("SELECT COALESCE(MAX(rowid), 0) + 1 FROM metadata").fetchone()[0])
            rows: list[tuple[int, bytes]] = []
            meta_rows: list[tuple[int, str, str, str, str, str]] = []
            for offset, (vector, meta) in enumerate(zip(vectors, metas, strict=True)):
                rowid = next_rowid + offset
                normalized = _normalize(vector, self.dim)
                payload = dict(meta)
                payload.setdefault("collection", self.name)
                payload.setdefault("vector_backend", BACKEND)
                payload.setdefault("inserted_at", inserted)
                doc_id = str(payload.get("doc_id") or payload.get("id") or "")
                palimpsest_id = str(payload.get("palimpsest_id") or doc_id)
                key_file = str(payload.get("file") or payload.get("path") or "")
                rows.append((rowid, sqlite_vec.serialize_float32(normalized)))
                meta_rows.append((rowid, doc_id, palimpsest_id, key_file, inserted, json.dumps(payload, ensure_ascii=False)))
            conn.executemany("INSERT INTO vec_items(rowid, embedding) VALUES (?, ?)", rows)
            conn.executemany(
                """
                INSERT INTO metadata(rowid, doc_id, palimpsest_id, key_file, inserted_at, data)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                meta_rows,
            )
        if append_meta:
            with self.meta_path.open("a", encoding="utf-8") as fh:
                for *_, data in meta_rows:
                    fh.write(data + "\n")

    def count(self) -> int:
        self._ensure()
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM metadata").fetchone()[0])

    def existing_keys(self, key: str = "doc_id") -> set[str]:
        self._ensure()
        if key in {"doc_id", "palimpsest_id"}:
            column = key
        elif key in {"file", "path"}:
            column = "key_file"
        else:
            column = ""
        with self._connect() as conn:
            if column:
                return {str(row[0]) for row in conn.execute(f"SELECT {column} FROM metadata WHERE {column} != ''")}
            values: set[str] = set()
            for row in conn.execute("SELECT data FROM metadata"):
                payload = json.loads(str(row["data"] or "{}"))
                if isinstance(payload, dict) and payload.get(key):
                    values.add(str(payload[key]))
            return values

    def key_counts(self, key: str) -> dict[str, int]:
        self._ensure()
        counts: dict[str, int] = {}
        if key in {"doc_id", "palimpsest_id"}:
            column = key
            with self._connect() as conn:
                for row in conn.execute(f"SELECT {column} AS value, COUNT(*) AS c FROM metadata WHERE {column} != '' GROUP BY {column}"):
                    counts[str(row["value"])] = int(row["c"])
            return counts
        with self._connect() as conn:
            for row in conn.execute("SELECT data FROM metadata"):
                payload = json.loads(str(row["data"] or "{}"))
                if isinstance(payload, dict) and payload.get(key):
                    value = str(payload[key])
                    counts[value] = counts.get(value, 0) + 1
        return counts

    def insert(self, vectors: list[list[float]], metas: list[dict[str, Any]]) -> None:
        self._ensure()
        self._insert_rows(vectors, metas)

    def search(self, vector: list[float], top_k: int = 8) -> list[dict[str, Any]]:
        self._ensure()
        limit = max(1, int(top_k or 1))
        query = sqlite_vec.serialize_float32(_normalize(vector, self.dim))
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT v.rowid, v.distance, m.data
                FROM vec_items v
                JOIN metadata m ON m.rowid = v.rowid
                WHERE v.embedding MATCH ? AND k = ?
                """,
                (query, limit),
            ).fetchall()
        hits: list[dict[str, Any]] = []
        for row in rows:
            payload = json.loads(str(row["data"] or "{}"))
            if not isinstance(payload, dict):
                continue
            distance = float(row["distance"] or 0.0)
            hits.append(
                {
                    **payload,
                    "score": _score_from_l2(distance),
                    "distance": distance,
                    "rowid": int(row["rowid"]),
                    "collection": self.name,
                    "backend": BACKEND,
                    "vector_backend": True,
                }
            )
        return hits

    def info(self) -> dict[str, Any]:
        self._ensure()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c, MIN(inserted_at) AS first_inserted_at, MAX(inserted_at) AS last_inserted_at FROM metadata"
            ).fetchone()
            version = str(conn.execute("SELECT vec_version()").fetchone()[0])
        return {
            "name": self.name,
            "backend": BACKEND,
            "backend_version": version,
            "vector_backend": True,
            "port": None,
            "persistence_path": str(self.db_path),
            "metadata_path": str(self.meta_path),
            "legacy_vectors_path": str(self.legacy_vectors_path) if self.legacy_vectors_path.exists() else "",
            "count": int(row["c"] or 0),
            "dim": self.dim,
            "first_inserted_at": str(row["first_inserted_at"] or ""),
            "last_inserted_at": str(row["last_inserted_at"] or ""),
        }
