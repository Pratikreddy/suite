from backend.aichats.recovery import (
    MAX_CONVERSATION_PROJECTION_BYTES,
    MAX_MESSAGE_PROJECTION_BYTES,
    build_conversation_projection,
)


def test_projection_is_bounded_without_changing_child_input() -> None:
    original = "start " + ("x" * (MAX_MESSAGE_PROJECTION_BYTES * 2)) + " finish"
    messages = [{"role": "user", "content_text": original}]
    body, stats = build_conversation_projection(messages)
    assert messages[0]["content_text"] == original
    assert len(body.encode("utf-8")) <= MAX_CONVERSATION_PROJECTION_BYTES
    assert stats["compressed_message_count"] == 1
    assert stats["source_text_bytes"] > stats["projected_text_bytes"]
    assert "full text remains in Child" in body


def test_projection_preserves_unicode_and_both_ends() -> None:
    original = "BEGIN-🙂-" + ("अ" * MAX_MESSAGE_PROJECTION_BYTES) + "-🙂-END"
    body, stats = build_conversation_projection([{"role": "assistant", "content_text": original}])
    body.encode("utf-8")
    assert "BEGIN-🙂" in body
    assert "🙂-END" in body
    assert stats["compressed_message_count"] == 1
