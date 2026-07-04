"""Local tests for Palimpsest RAG bot/tool access."""
from __future__ import annotations

import contextlib
import sys
import tempfile
import types
from pathlib import Path
from typing import Iterator


ROOT = Path(__file__).resolve().parents[2]
RAG_ROOT = ROOT / "agent-ops" / "rag"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(RAG_ROOT) not in sys.path:
    sys.path.insert(0, str(RAG_ROOT))

from backend.children.communications.matrix_rag_bot import build_reply_for_event, extract_rag_query  # noqa: E402
from backend.father.palimpsest_mcp_server import call_tool  # noqa: E402
from backend.father.palimpsest_rag_access import get_palimpsest_packet, search_palimpsest  # noqa: E402
from store import Collection  # noqa: E402


TEST_DIM = 3


@contextlib.contextmanager
def _fake_embedding_common() -> Iterator[None]:
    previous = sys.modules.get("common")
    fake = types.ModuleType("common")
    fake.EMBED_MODEL = "unit-test-embedding"
    fake.TEXT_DIM = TEST_DIM
    fake.MEDIA_DIM = TEST_DIM
    fake.embed_texts = lambda texts, key: [[1.0, 0.0, 0.0] for _ in texts]
    fake.gemini_key = lambda: "unit-test-key"
    fake.gemini_key_source = lambda: "unit-test"
    sys.modules["common"] = fake
    try:
        yield
    finally:
        if previous is None:
            sys.modules.pop("common", None)
        else:
            sys.modules["common"] = previous


def _write_collection(root: Path) -> None:
    collection = Collection("palimpsest_text", TEST_DIM, root=root)
    rows = [
        {
            "doc_id": "pal_001",
            "palimpsest_id": "pal_001",
            "kind": "tweet",
            "title": "Matrix bot retrieval",
            "summary": "Local Palimpsest RAG packet for Matrix bot tests.",
            "text": "The Matrix bot should answer by retrieving a Palimpsest packet.",
            "timestamp": "2026-07-04T00:00:00Z",
            "source_system": "unit_test",
        },
        {
            "doc_id": "pal_002",
            "palimpsest_id": "pal_002",
            "kind": "tweet",
            "title": "Other packet",
            "summary": "Does not match the query.",
            "text": "Unrelated payload.",
        },
    ]
    collection.insert([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0]], rows)


def test_local_sqlite_vec_search_reads_palimpsest_collection() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_collection(root)
        with _fake_embedding_common():
            payload = search_palimpsest(
                "matrix bot",
                k=1,
                kind="tweet",
                offline=True,
                collection_root=root,
                collections=["palimpsest_text"],
            )
    assert payload["status"] == "ok"
    assert payload["access_method"] == "local_sqlite_vec"
    assert payload["vector_backend"] is True
    assert payload["keyword_fallback"] is False
    assert payload["results"][0]["palimpsest_id"] == "pal_001"


def test_get_packet_reads_local_collection() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_collection(root)
        payload = get_palimpsest_packet("pal_001", offline=True, collection_root=root, collections=["palimpsest_text"])
    assert payload["status"] == "ok"
    assert payload["packet"]["palimpsest_id"] == "pal_001"


def test_mcp_call_search_uses_offline_local_collection() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        _write_collection(root)
        with _fake_embedding_common():
            payload = call_tool(
                "search_palimpsest",
                {"query": "matrix bot", "k": 1, "kind": "tweet", "offline": True},
                collection_root=root,
            )
    assert payload["status"] == "ok"
    assert payload["access_method"] == "local_sqlite_vec"
    assert payload["vector_backend"] is True
    assert payload["results"][0]["packet_id"] == "pal_001"


def test_matrix_reply_rendering_uses_injected_searcher_without_sending() -> None:
    event = {
        "type": "m.room.message",
        "event_id": "$test",
        "room_id": "!room:test",
        "sender": "@user:test",
        "content": {"msgtype": "m.text", "body": "!whis matrix bot"},
    }

    def fake_search(query: str, k: int = 4, kind: str = "", offline: bool = False):
        assert query == "matrix bot"
        assert kind == "tweet"
        assert offline is True
        return {
            "status": "ok",
            "access_method": "unit_test",
            "results": [
                {
                    "packet_id": "pal_001",
                    "title": "Matrix bot retrieval",
                    "score": 3.2,
                    "snippet": "The Matrix bot should answer by retrieving a Palimpsest packet.",
                }
            ],
        }

    reply = build_reply_for_event(event, offline=True, search_func=fake_search)
    assert reply is not None
    assert reply["query"] == "matrix bot"
    assert reply["kind"] == "tweet"
    # 2026-07-05 contract: LLM answer body + provenance footer (model/provider/rag/sources).
    body = reply["reply_body"]
    assert "Whis · model:" in body
    assert "rag: sqlite-vec · 1 packet(s)" in body
    assert "Matrix bot retrieval" in body
    assert reply["reply_html"]
    assert reply["llm"]["provider"] in {"gemini", "openrouter", ""}


def test_extract_rag_query_defaults_to_trigger_or_address_keyword() -> None:
    assert extract_rag_query("hello matrix") == ""
    assert extract_rag_query("!whis father packets") == "father packets"
    assert extract_rag_query("!rag father packets") == "father packets"
    assert extract_rag_query("can whis check father packets") == "can whis check father packets"


def test_extract_rag_query_allows_plain_when_room_is_addressed() -> None:
    assert extract_rag_query("hello matrix", allow_plain=True) == "hello matrix"


def test_matrix_reply_rendering_allows_plain_when_room_is_addressed() -> None:
    event = {
        "type": "m.room.message",
        "event_id": "$test",
        "room_id": "!room:test",
        "sender": "@user:test",
        "content": {"msgtype": "m.text", "body": "hello from the phone"},
    }

    def fake_search(query: str, k: int = 4, kind: str = "", offline: bool = False):
        assert query == "hello from the phone"
        return {"status": "ok", "access_method": "unit_test", "results": []}

    assert build_reply_for_event(event, offline=True, allow_plain=False, search_func=fake_search) is None
    reply = build_reply_for_event(event, offline=True, allow_plain=True, search_func=fake_search)
    assert reply is not None
    assert reply["query"] == "hello from the phone"


def test_matrix_reply_ignores_own_notice_reply() -> None:
    event = {
        "type": "m.room.message",
        "event_id": "$test",
        "room_id": "!room:test",
        "sender": "@user:test",
        "content": {
            "msgtype": "m.notice",
            "body": "Whis here. I checked Palimpsest for: matrix bot",
            "suite.whis_rag_reply": True,
        },
    }

    assert build_reply_for_event(event, offline=True, allow_plain=True) is None
