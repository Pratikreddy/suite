"""AI chat child table lanes."""

from backend.children.shared import consumption_lane, source_lane

TABLE = "aichats"

LOCAL_DATA_POINTS = (
    "thread_key / aichat_chat_id identifies the full conversation",
    "event_at + source_row_number preserve turn order",
    "role + content_text store user, assistant, system, and tool text",
    "model stores the model name when the source provides it",
    "input_tokens, output_tokens, reasoning_tokens, cached_input_tokens, tool_tokens, total_tokens store token accounting",
    "tool_name + tool_provider store tool calls and tool outputs",
    "source_artifact_path + source_artifact_sha256 point back to the local session file",
)

WEB_DATA_POINTS = (
    "thread_key / source_chat_id identifies the exported conversation",
    "event_at + source_row_number preserve turn order",
    "role + content_text store user and assistant turns",
    "model is stored when the export contains it",
    "token columns remain zero when the web export does not provide token accounting",
    "source_artifact_path + source_artifact_sha256 point back to the export file",
)

ENRICHMENT_DATA_POINTS = (
    "thread_key groups one Palimpsest enrichment run, such as transcription, OCR, extraction, or DeepSeek answer synthesis",
    "source_record_id links the usage row back to the source table row or retrieval packet",
    "model stores the specialist model used for the intermediate artifact",
    "token_receipt and model_usage rows store provider token totals for cost estimates",
    "estimated_cost_usd, cost_source, and cost_confidence store refreshable OpenRouter-catalog estimates when available",
    "metadata_json points back to the Palimpsest child table, row id, and generated artifact",
)

SPEC = {
    "table": TABLE,
    "label": "AI chats",
    "parent_table": "palimpsest",
    "parent_kind": "agent_session",
    "child_id_column": "aichat_id",
    "default_row_type": "chat",
    "row_types": ("source", "sync_run", "artifact", "chat", "message", "token_receipt", "tool_call", "model_usage"),
    "locks": ("existing chat rows locked", "append/upsert only", "no full rebuild for local pull"),
    "field_groups": [
        {
            "label": "Mother + father IDs",
            "columns": ("aichat_id", "palimpsest_id", "aichat_chat_id", "source_chat_id", "source_thread_id", "source_session_id"),
            "meaning": "Mother registers the child table, row types, lanes, and ID rules. Father owns palimpsest_id. AI chats owns aichat_id and aichat_chat_id.",
        },
        {
            "label": "Turn content",
            "columns": ("row_type", "role", "content_text", "conversation_text", "source_message_id", "source_parent_message_id", "source_turn_id"),
            "meaning": "These columns make the chat reader possible: ordered user, assistant, system, and tool rows.",
        },
        {
            "label": "Model + token accounting",
            "columns": ("model", "input_tokens", "output_tokens", "reasoning_tokens", "cached_input_tokens", "cache_creation_tokens", "cache_read_tokens", "tool_tokens", "total_tokens", "estimated_cost_usd", "cost_source", "cost_confidence"),
            "meaning": "Provider usage is stored here when the lane exposes it. Cost fields are refreshable estimates, separate from actual subscription/finance spend.",
        },
        {
            "label": "Source proof",
            "columns": ("source_lane_id", "source_provider", "source_artifact_path", "source_artifact_sha256", "content_hash", "metadata_json"),
            "meaning": "These columns say exactly which lane/file produced the row and keep the source proof locked to the row.",
        },
    ],
    "source_lanes": [
        source_lane("codex_local", label="Codex local", mechanism="simple_adapter", provider="codex_session_jsonl", storage="session JSONL -> assistant usage v2 rows -> aichats", current_path="~/.codex/sessions", target_home="data/children/aichats/codex-local", data_points=LOCAL_DATA_POINTS, tool_ids=("aichats_pull",)),
        source_lane("claude_local", label="Claude local", mechanism="simple_adapter", provider="claude_code_jsonl", storage="project JSONL -> assistant usage v2 rows -> aichats", current_path="~/.claude/projects", target_home="data/children/aichats/claude-local", data_points=LOCAL_DATA_POINTS, tool_ids=("aichats_pull",)),
        source_lane("chatgpt_web", label="ChatGPT web export", mechanism="simple_adapter", provider="chatgpt_web_export", storage="web export files -> assistant usage v2 rows -> aichats", current_path="~/Downloads", target_home="data/children/aichats/chatgpt-web", data_points=WEB_DATA_POINTS, tool_ids=("aichats_pull",)),
        source_lane("claude_web", label="Claude web export", mechanism="simple_adapter", provider="claude_web_export", storage="web export files -> assistant usage v2 rows -> aichats", current_path="~/Downloads", target_home="data/children/aichats/claude-web", data_points=WEB_DATA_POINTS, tool_ids=("aichats_pull",)),
        source_lane("llm_enrichment", label="LLM enrichment", mechanism="controlled_adapter", provider="openrouter_or_local_llm_usage", storage="transcription/OCR/extraction/RAG answer usage rows -> aichats", current_path="data/children/aichats/runtime/enrichment-events.jsonl", target_home="data/children/aichats/llm-enrichment", data_points=ENRICHMENT_DATA_POINTS, tool_ids=("aichats_pull",)),
    ],
    "consumption_lanes": [
        consumption_lane("palimpsest_timeline", label="Timeline", consumer="palimpsest"),
        consumption_lane("chat_reader", label="Thread reader", consumer="tools_ui"),
        consumption_lane("usage_summary", label="Usage summary", consumer="tools_ui"),
        consumption_lane("cost_meter", label="Cost meter", consumer="ops_reports"),
    ],
}
