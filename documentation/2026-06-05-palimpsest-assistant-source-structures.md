# 2026-06-05 Palimpsest Assistant Source Structures

Purpose: operational handoff for agents working on Palimpsest AI chat usage. This is a local-source audit. It describes where assistant chat/session data actually lives on this Mac, what the files look like, how to index it by day/month/year, and what the Palimpsest UI should show.

Privacy rule: do not surface raw chat text in docs, git, or UI. Use paths, field names, counts, role/model/token metadata, hashes, and redacted examples.

## Four User-Facing Sources

The UI should expose exactly four assistant sources:

1. Codex local
2. Claude local
3. ChatGPT web export
4. Claude web export

Internal parser rows such as `codex_usage_event`, `codex_session_jsonl`, `claude_code_jsonl`, and `claude_desktop_app_support` are implementation details. They can be used inside code, but should not be the main language in the homepage UI.

## Source Roots On This Mac

### Claude local

Claude Code project sessions:

```text
/Users/p/.claude/projects/
```

Observed project folders:

```text
/Users/p/.claude/projects/-Users-p
/Users/p/.claude/projects/-Users-p-Desktop-agent-ops
/Users/p/.claude/projects/-Users-p-Desktop-dashboard
/Users/p/.claude/projects/-Users-p-Desktop-main-pratikreddy-com
/Users/p/.claude/projects/-Users-p-Desktop-work-emailagent-emailagent-pull-bundle-20260411-190808
/Users/p/.claude/projects/-Users-p-Desktop-work-mongodb-lambdalogger
/Users/p/.claude/projects/-Users-p-Users-p
/Users/p/.claude/projects/-private-tmp
```

Folder naming rule observed locally: Claude creates a folder for a project path by replacing `/` with `-`. Example:

```text
/Users/p/Desktop/agent-ops
-> /Users/p/.claude/projects/-Users-p-Desktop-agent-ops/
```

Individual chats/sessions are `.jsonl` files named by session id.

Claude prompt history index:

```text
/Users/p/.claude/history.jsonl
```

Claude app support/session inventory:

```text
/Users/p/Library/Application Support/Claude/
```

Relevant observed subroots:

```text
/Users/p/Library/Application Support/Claude/claude-code-sessions/
/Users/p/Library/Application Support/Claude/local-agent-mode-sessions/
```

### Codex local

Codex local sessions:

```text
/Users/p/.codex/sessions/YYYY/MM/DD/rollout-*.jsonl
```

Examples observed:

```text
/Users/p/.codex/sessions/2026/06/04/rollout-2026-06-04T20-09-01-019e9312-c5ec-7a52-ba05-bdc1302c2604.jsonl
/Users/p/.codex/sessions/2026/06/04/rollout-2026-06-04T20-31-24-019e9327-4294-75c2-ad07-73e8170223e9.jsonl
/Users/p/.codex/sessions/2026/06/05/rollout-2026-06-05T00-31-15-019e9402-da20-7543-af15-ecd1f6b0be42.jsonl
```

Codex app support directory exists:

```text
/Users/p/Library/Application Support/Codex
```

No JSONL files were observed under that app-support root during this audit. Current usable Codex local data is under `~/.codex/sessions`.

### ChatGPT web export

Downloaded export folder observed under Downloads:

```text
/Users/p/Downloads/95734ea58d0a934d861a4f9f0b6437b1af09c698099e1b2e81a19a8e326d6757-2026-05-27-05-19-43-4289aaca60014cb9baa82923bed36054/
```

Conversation files observed:

```text
conversations-000.json
conversations-001.json
...
conversations-027.json
```

Sidecar files exist and should not be treated as conversations unless their structure proves it:

```text
conversation_asset_file_names.json
shared_conversations.json
```

### Claude web export

Downloaded export folder observed under Downloads:

```text
/Users/p/Downloads/drive-download-20260528T161329Z-3-001/
```

Conversation file observed:

```text
conversations.json
```

## Live Sanitized File Shapes

### Claude local project JSONL row

Source:

```text
/Users/p/.claude/projects/-Users-p-Users-p/88bc06c1-5f42-488f-b8ef-861bc7da7014.jsonl
```

Sanitized assistant row shape:

```json
{
  "parentUuid": "05583a35-a2ef-4c69-8907-ce3425e5d66a",
  "isSidechain": false,
  "message": {
    "model": "claude-opus-4-8",
    "id": "msg_01WXpWpwjKHpUsdSiMCRQZAz",
    "type": "message",
    "role": "assistant",
    "content": "<redacted text>",
    "stop_reason": "tool_use",
    "usage": {
      "input_tokens": "int",
      "cache_creation_input_tokens": "int",
      "cache_read_input_tokens": "int",
      "output_tokens": "int",
      "server_tool_use": "dict",
      "service_tier": "str",
      "cache_creation": "dict",
      "iterations": "list"
    }
  },
  "type": "assistant",
  "uuid": "8f49b7f7-3a02-4ea6-87d6-3805d3fb8520",
  "timestamp": "2026-06-03T03:31:07.667Z",
  "cwd": "/Users/p/Users/p",
  "sessionId": "88bc06c1-5f42-488f-b8ef-861bc7da7014",
  "version": "2.1.160",
  "gitBranch": "HEAD"
}
```

Important: model and usage are nested at `message.model` and `message.usage`. A parser that reads only top-level `model` will falsely show `model not recorded in source`.

### Claude history index row

Source:

```text
/Users/p/.claude/history.jsonl
```

Sanitized row shape:

```json
{
  "display": "<redacted text>",
  "pastedContents": {
    "1": {
      "id": "int",
      "type": "str",
      "contentHash": "str"
    }
  },
  "timestamp": 1770386412589,
  "project": "/Users/p/Desktop/backendbackups/backend",
  "sessionId": "03b84a77-5e42-47f2-a3ea-53670ae6121b"
}
```

Use this as a global prompt/session index, not as the primary message transcript.

### Codex local session JSONL row

Source:

```text
/Users/p/.codex/sessions/2026/06/05/rollout-2026-06-05T00-31-15-019e9402-da20-7543-af15-ecd1f6b0be42.jsonl
```

Sanitized event row shape:

```json
{
  "timestamp": "2026-06-04T19:04:01.298Z",
  "type": "event_msg",
  "payload": {
    "type": "task_started",
    "turn_id": "019e9405-6194-7c50-8a5c-de86776cab80",
    "started_at": 1780599841,
    "model_context_window": 258400,
    "collaboration_mode_kind": "default"
  }
}
```

Codex local rows include different `type` values:

```text
event_msg      -> lifecycle/status/token accounting events
response_item  -> user/assistant message items
```

Token receipts are not prompts/chats. They are accounting rows emitted during a session.

### ChatGPT web export conversation item

Source:

```text
/Users/p/Downloads/95734ea58d0a934d861a4f9f0b6437b1af09c698099e1b2e81a19a8e326d6757-2026-05-27-05-19-43-4289aaca60014cb9baa82923bed36054/conversations-000.json
```

Sanitized item shape:

```json
{
  "conversation_id": "0043ee97-e771-49c0-8f7d-7c9f7c354995",
  "create_time": 1714415458.319603,
  "current_node": "367ea864-79b7-4037-bf26-4ee44f9834b5",
  "default_model_slug": "gpt-4",
  "id": "0043ee97-e771-49c0-8f7d-7c9f7c354995",
  "is_archived": false,
  "mapping": "<dict len=28>",
  "title": "<redacted text>",
  "update_time": 1714421780.928418
}
```

ChatGPT web export conversations are graph-shaped. Use `mapping` nodes to count messages and roles. `default_model_slug`, node metadata, and message metadata can hold model evidence.

### Claude web export conversation item

Source:

```text
/Users/p/Downloads/drive-download-20260528T161329Z-3-001/conversations.json
```

Sanitized item shape:

```json
{
  "uuid": "880fa03c-cdba-4633-b7a7-0c835e678c48",
  "name": "<redacted text>",
  "summary": "<redacted text>",
  "created_at": "2025-05-22T17:45:27.392447Z",
  "updated_at": "2025-07-30T01:40:16.025503Z",
  "account": {
    "uuid": "1e7f4fcc-01ce-45fb-8e4d-c16b69f9dd82"
  },
  "chat_messages": "<list len=0>"
}
```

Claude web export can have `chat_messages`; count roles/messages there when present. Some conversation shell records may have zero `chat_messages`.

## Current Palimpsest Normalized Store

Current local private normalized file:

```text
/Users/p/Desktop/suite/palimpsest/private/palimpsest-rag/timeline/assistant_ingestion_records.jsonl
```

Current normalized counts from this audit:

```text
claude_code_jsonl: 2063
claude_desktop_app_support: 21
codex_session_jsonl: 8569
codex_usage_event: 18117
chatgpt_web_export: 2779
claude_web_export: 257
```

June 4, 2026 normalized counts:

```text
claude_code_jsonl: 49
claude_desktop_app_support: 1
codex_session_jsonl: 380
codex_usage_event: 441
```

This is why a raw row count is misleading. It is not a prompt count. It mixes message rows, token accounting rows, app support/session rows, and web-export conversation rows.

## Parser Corrections From This Audit

1. Claude local project JSONL must read:

```text
row.message.model
row.message.usage.input_tokens
row.message.usage.output_tokens
row.message.usage.cache_creation_input_tokens
row.message.usage.cache_read_input_tokens
row.message.role
row.type
row.timestamp
row.cwd
row.sessionId
row.uuid
```

2. Claude local history must be treated as an index:

```text
history.project
history.sessionId
history.timestamp
history.display redacted
```

3. Codex local must split:

```text
response_item payload.role=user      -> input message
response_item payload.role=assistant -> output message
event_msg payload.type=token_count   -> token receipt, not a message
```

4. ChatGPT web export must parse `mapping` / message metadata, not just the top-level conversation row.

5. Claude web export must parse `chat_messages` when present and tolerate shell rows with no messages.

## Index Contract For Palimpsest

Build a private index under:

```text
/Users/p/Desktop/suite/palimpsest/private/palimpsest-rag/index/
```

Recommended files:

```text
index/by-day/YYYY-MM-DD.json
index/by-month/YYYY-MM.json
index/by-year/YYYY.json
index/sources.json
index/latest.json
```

Each period file should contain only metadata and counts:

```json
{
  "period": "2026-06-04",
  "sources": [
    {
      "source": "Codex local",
      "input_messages": 0,
      "output_messages": 0,
      "token_receipts": 441,
      "input_tokens": 59018854,
      "output_tokens": 191607,
      "provider_total": 116055136
    }
  ],
  "models": [
    {
      "source": "Claude local",
      "model": "claude-opus-4-8",
      "input_messages": 0,
      "output_messages": 1,
      "input_tokens": 738,
      "output_tokens": 4790,
      "provider_total": 311709
    }
  ],
  "source_files": [
    {
      "source": "Claude local",
      "path": "/Users/p/.claude/projects/-Users-p-Users-p/88bc06c1-5f42-488f-b8ef-861bc7da7014.jsonl",
      "records": 49
    }
  ]
}
```

Exact numbers above are example shape values. The implementation must compute live numbers from local files and the private normalized store.

## Function Contract

Add/keep a single query function with this shape:

```python
def assistant_usage_for_period(
    *,
    date: str | None = None,
    year: int | None = None,
    month: int | None = None,
    start: str | None = None,
    end: str | None = None,
) -> dict:
    ...
```

It should return:

```json
{
  "totals": {
    "input_messages": 0,
    "output_messages": 0,
    "input_tokens": 0,
    "output_tokens": 0,
    "provider_total": 0
  },
  "sources": [
    {
      "source": "Codex local",
      "input_messages": 0,
      "output_messages": 0,
      "token_receipts": 0
    },
    {
      "source": "Claude local",
      "input_messages": 0,
      "output_messages": 0,
      "token_receipts": 0
    },
    {
      "source": "ChatGPT web export",
      "input_messages": 0,
      "output_messages": 0,
      "token_receipts": 0
    },
    {
      "source": "Claude web export",
      "input_messages": 0,
      "output_messages": 0,
      "token_receipts": 0
    }
  ],
  "models": [
    {
      "source": "Codex local",
      "model": "gpt-5.5",
      "input_messages": 0,
      "output_messages": 0,
      "input_tokens": 0,
      "output_tokens": 0,
      "provider_total": 0
    }
  ]
}
```

UI rule:

- Outside the dropdown: show total input tokens and total output tokens for selected Wiki period.
- Inside the dropdown: show four sources even when zero, then per-source/per-model rows.
- Never headline raw normalized row count such as `559 rows`.
- Never display `unknown model` until raw source recovery has been attempted. If recovery fails, say `model not recorded in source`.

## Acceptance Checks

1. Claude local model recovery:

```text
Given /Users/p/.claude/projects/.../*.jsonl with message.model=claude-opus-4-8,
the selected-period usage table must show claude-opus-4-8.
```

2. Four visible sources:

```text
Codex local
Claude local
ChatGPT web export
Claude web export
```

3. Day/Month/Year/Custom:

The same assistant usage query must back all four Wiki view periods.

4. Privacy:

No raw `content`, `text`, `display`, `thinking`, or transcript-like payload should enter git docs or UI tables.

5. Row-count confusion:

The UI must not present normalized JSONL row count as prompts/chats/messages. Use input messages, output messages, token receipts, input tokens, output tokens, and model.

## Agent Execution Notes

If continuing this work:

1. Start from `palimpsest/tools/rag_retrieval_build.py`.
2. Keep raw text private; use metadata only.
3. Use `message.model` and `message.usage` for Claude local project rows.
4. Use `~/.claude/history.jsonl` for discovery/search, not as the transcript source.
5. Use `~/.codex/sessions/**/*.jsonl` for Codex local.
6. Use content-based discovery for web exports; do not rely only on folder names.
7. Store any generated index under `palimpsest/private/`, which is gitignored.
8. Update `agent-ops/research.md` through `runtime/services/suite_bootstrap.py agent-ops-write --key research_md --append`; do not hand-edit it.
