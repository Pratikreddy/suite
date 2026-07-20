from backend.runtime import orchestrator
from backend.children._shared import llm_chat


def test_whis_runtime_uses_the_dedicated_sender_and_plain_chat_mode(monkeypatch):
    monkeypatch.setenv("MATRIX_WHIS_RAG_REPLY_MODE", "plain")
    args = orchestrator._whis_args()

    assert args.send is True
    assert args.update_state is True
    assert args.reply_mode == "plain"
    assert args.username == ""
    assert args.password == ""


def test_whis_sync_identity_uses_event_ids_not_message_text():
    first = orchestrator._whis_reply_event_ids(
        {"replies": [{"event_id": "$one", "reply_body": "private text"}]}
    )
    second = orchestrator._whis_reply_event_ids(
        {"replies": [{"event_id": "$one", "reply_body": "different private text"}]}
    )

    assert first == ("$one",)
    assert second == first


def test_disabled_whis_is_honestly_unconfigured(monkeypatch):
    monkeypatch.setenv("SUITE_MATRIX_WHIS_ENABLED", "0")
    updates = []

    class Heartbeat:
        def update(self, component, payload):
            updates.append((component, payload))

    class Stopped:
        @staticmethod
        def wait(_seconds=None):
            return True

    assert orchestrator._whis_loop(Stopped(), Heartbeat(), 1) == 0
    assert updates == [
        (
            "whis_responder",
            {"ready": True, "status": "unconfigured", "send_enabled": False},
        )
    ]


def test_whis_model_call_records_usage_without_storing_message(monkeypatch):
    monkeypatch.setattr(llm_chat, "openrouter_model", lambda: "maker/model")
    monkeypatch.setattr(
        llm_chat,
        "_openrouter",
        lambda *_args: (
            "reply",
            "request-1",
            {"input_tokens": 12, "output_tokens": 3, "total_tokens": 15, "cost_amount": "0.001"},
        ),
    )
    recorded = {}

    def record(**kwargs):
        recorded.update(kwargs)
        return "recorded"

    monkeypatch.setattr(llm_chat, "_record_receipt", record)
    result = llm_chat.chat_answer("private message", system="private system", prefer="openrouter")

    assert result["ok"] is True
    assert result["receipt_status"] == "recorded"
    assert result["usage"]["total_tokens"] == 15
    assert recorded["request_hash"]
    assert "private message" not in str(recorded)
