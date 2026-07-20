from pathlib import Path

from backend.api_v2.routes import rag


class _Config:
    extensions = {"suite_root": "/suite"}


class _Context:
    config = _Config()


def test_rag_collection_info_never_exposes_storage_paths(monkeypatch):
    class FakeCollection:
        def __init__(self, name, dim, root):
            assert root == Path("/suite/data/father/rag/collections")
            self.name = name
            self.dim = dim

        def info(self):
            return {
                "name": self.name,
                "backend": "sqlite-vec",
                "vector_backend": True,
                "count": 12,
                "dim": self.dim,
                "persistence_path": "/private/tmp/secret/store.sqlite3",
                "metadata_path": "/private/tmp/secret/meta.jsonl",
            }

    monkeypatch.setattr(rag, "Collection", FakeCollection)
    payload = rag._collection_info(_Context(), rag.TEXT_COLLECTION, 4096)

    assert payload["count"] == 12
    assert "persistence_path" not in payload
    assert "metadata_path" not in payload
    assert "/private/tmp" not in str(payload)
