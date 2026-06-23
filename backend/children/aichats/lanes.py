"""AI chat child table lanes."""

from backend.children.shared import consumption_lane, source_lane

TABLE = "aichats"

SPEC = {
    "table": TABLE,
    "label": "AI chats",
    "parent_table": "palimpsest",
    "parent_kind": "agent_session",
    "child_id_column": "aichat_id",
    "default_row_type": "chat",
    "row_types": ("source", "sync_run", "artifact", "chat", "message", "token_receipt", "tool_call", "model_usage"),
    "locks": ("existing chat rows locked", "append/upsert only", "no full rebuild for local pull"),
    "source_lanes": [
        source_lane("codex_local", label="Codex local", mechanism="simple_adapter", provider="codex_session_jsonl", storage="session JSONL -> assistant usage v2 rows -> aichats", current_path="~/.codex/sessions", target_home="data/children/aichats/codex-local"),
        source_lane("claude_local", label="Claude local", mechanism="simple_adapter", provider="claude_code_jsonl", storage="project JSONL -> assistant usage v2 rows -> aichats", current_path="~/.claude/projects", target_home="data/children/aichats/claude-local"),
        source_lane("chatgpt_web", label="ChatGPT web export", mechanism="simple_adapter", provider="chatgpt_web_export", storage="web export files -> assistant usage v2 rows -> aichats", current_path="~/Downloads", target_home="data/children/aichats/chatgpt-web"),
        source_lane("claude_web", label="Claude web export", mechanism="simple_adapter", provider="claude_web_export", storage="web export files -> assistant usage v2 rows -> aichats", current_path="~/Downloads", target_home="data/children/aichats/claude-web"),
    ],
    "consumption_lanes": [
        consumption_lane("palimpsest_timeline", label="Timeline", consumer="palimpsest"),
        consumption_lane("chat_reader", label="Thread reader", consumer="tools_ui"),
        consumption_lane("usage_summary", label="Usage summary", consumer="tools_ui"),
    ],
}
