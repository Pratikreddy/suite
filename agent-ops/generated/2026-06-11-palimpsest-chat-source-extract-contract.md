# Palimpsest Chat Source Extract Contract - 2026-06-11

Scope: current Palimpsest assistant/chat index as of 2026-06-11.

This document is for checking the extractor. It uses the same names across the chat sources.

## Suite v1 Feature Table Link

- `feature_root`: `palimpsest`
- `feature_key`: `ai_chat_ingest`
- `feature_label`: `Palimpsest AI Chat Ingest`
- Parent Suite v1 feature table: `/Users/p/Desktop/suite/suite-data-gate.json`
- Parent root item: `root_items.palimpsest`
- Parent lane: `root_items.palimpsest.lanes.ai_chat_ingest`

## Names

- `thread_id`: one conversation/session/project file thread id.
- `thread_count`: count of chat threads.
- `turn_count`: `human_turn_count + agent_turn_count`.
- `human_turn_count`: count of user/human messages.
- `agent_turn_count`: count of assistant messages.
- `model`: model name found in the source.
- `model_count`: count of distinct models found in the source.
- `token_usage_record_count`: count of records that carry token usage from the source.
- `provider`: the source system/parser family, for example Codex local, Claude local, ChatGPT web export, Claude web export.
- `provider_total_tokens`: total tokens reported by the source/provider.
- `token_types`: input, output, thinking, tool, and other token counts when present.

## Final Chat Summary Columns

`feature_root`, `feature_key`, `feature_label`, `source`, `provider`, `thread_count`, `turn_count`, `human_turn_count`, `agent_turn_count`, `model_count`, `token_usage_record_count`, `provider_total_tokens`, `input_tokens`, `output_tokens`, `thinking_tokens`, `tool_tokens`, `other_tokens`, `first_date`, `last_date`

## Timeline Loaded Right Now

- All chat sources combined: 2023-12-25 to 2026-06-11.
- Codex local: 2025-10-08 to 2026-06-11.
- Claude local: 2026-05-28 to 2026-06-08.
- ChatGPT web export: 2023-12-25 to 2026-05-27.
- Claude web export: 2024-05-21 to 2026-05-09.

## Source Roots

1. Codex local
   - Root: `/Users/p/.codex/sessions`
   - Files: `*.jsonl`
   - Current file count observed: 137 JSONL files.

2. Claude local
   - Root: `/Users/p/.claude/projects`
   - Files: `*.jsonl`
   - Current file count observed: 48 JSONL files.

3. ChatGPT web export
   - Root kept in Downloads:
     `/Users/p/Downloads/95734ea58d0a934d861a4f9f0b6437b1af09c698099e1b2e81a19a8e326d6757-2026-05-27-05-19-43-4289aaca60014cb9baa82923bed36054`
   - Files: `conversations-000.json` through `conversations-027.json`, plus sidecar JSON files.
   - Importer reads conversation-shaped JSON files under `/Users/p/Downloads`.

4. Claude web export
   - Root kept in Downloads:
     `/Users/p/Downloads/drive-download-20260528T161329Z-3-001`
   - Main file: `conversations.json`.
   - Sidecars observed: account/memory style JSON files.
   - Importer reads conversation-shaped JSON files under `/Users/p/Downloads`.

## Current Counts

| Source | thread_count | turn_count | human_turn_count | agent_turn_count | model_count | token_usage_record_count | provider_total_tokens |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Codex local | 124 | 10,203 | 2,452 | 7,751 | 9 | 19,970 | 2,167,899,354 |
| Claude local | 41 | 3,969 | 1,462 | 2,507 | 6 | 2,489 | 370,723,364 |
| ChatGPT web export | 2,779 | 61,357 | 22,497 | 38,860 | 104 | 0 | 0 |
| Claude web export | 257 | 4,631 | 2,362 | 2,269 | 0 | 0 | 0 |

## Extract Formats

### Codex local

Raw shape:

- JSONL rows under `/Users/p/.codex/sessions`.
- Message rows:
  - row type: `response_item`
  - payload type: `message`
  - role field: `payload.role`
  - accepted roles: `user`, `assistant`
- Token rows:
  - row type: `event_msg`
  - payload type: `token_count`
  - usage field: `payload.info.last_token_usage` or `payload.info.total_token_usage`
- Model evidence:
  - `turn_context.payload.model`
  - message payload model fields when present

Normalized Palimpsest shape:

- `source`: `Codex local`
- `provider`: `codex_session_jsonl` for messages, `codex_usage_event` for token receipts
- `thread_id`: source JSONL path
- `human_turn_count`: count of role `user`
- `agent_turn_count`: count of role `assistant`
- `token_types`: input, output, thinking, tool, other when the token row contains them

### Claude local

Raw shape:

- JSONL rows under `/Users/p/.claude/projects`.
- Message object: `row.message`
- Role field: `row.message.role`, or fallback `row.type` / `row.role`
- Accepted roles: `user`, `assistant`
- Model field: `row.message.model`, `row.message.model_slug`, `row.model`, or `row.model_slug`
- Token usage field: `row.message.usage`

Normalized Palimpsest shape:

- `source`: `Claude local`
- `provider`: `claude_code_jsonl`
- `thread_id`: source JSONL path
- `human_turn_count`: count of role `user`
- `agent_turn_count`: count of role `assistant`
- `token_types`: input, output, thinking, tool, other when usage fields contain them

### ChatGPT web export

Raw shape:

- JSON files under the ChatGPT export folder in Downloads.
- Conversation row has `mapping`.
- Each mapping node can contain `message`.
- Role field: `message.author.role`
- Roles observed structurally: `user`, `assistant`, `tool`, `system`
- Model fields observed structurally:
  - conversation `default_model_slug`
  - message metadata `model_slug`
- Token/usage keys found by structural scan: none.

Normalized Palimpsest shape:

- `source`: `ChatGPT web export`
- `provider`: `chatgpt_web_export`
- `thread_id`: `ChatGPT web export:<conversation_id>`
- `human_turn_count`: count of role `user`
- `agent_turn_count`: count of role `assistant`
- `model`: combined unique model slugs found in conversation/message metadata
- `token_usage_record_count`: 0
- `token_types`: all 0

### Claude web export

Raw shape:

- Main file: `conversations.json` under the Claude export folder in Downloads.
- Conversation row fields observed:
  - `uuid`
  - `name`
  - `summary`
  - `created_at`
  - `updated_at`
  - `account`
  - `chat_messages`
- Message fields observed:
  - `uuid`
  - `text`
  - `content`
  - `sender`
  - `created_at`
  - `updated_at`
  - `attachments`
  - `files`
  - `parent_message_uuid`
- Role field: `sender`
- Roles observed structurally: `human`, `assistant`
- Model keys found by structural scan: none.
- Token/usage keys found by structural scan: none.

Normalized Palimpsest shape:

- `source`: `Claude web export`
- `provider`: `claude_web_export`
- `thread_id`: `Claude web export:<uuid>`
- `human_turn_count`: count of sender `human`
- `agent_turn_count`: count of sender `assistant`
- `model`: empty
- `token_usage_record_count`: 0
- `token_types`: all 0

## What Is Missing

- ChatGPT web export is missing token usage records and token types in the downloaded JSON files currently used.
- Claude web export is missing model names, token usage records, and token types in the downloaded JSON files currently used.
- Claude web export is not missing roles: it has `sender: human` and `sender: assistant`.

## Backend Surfaces

- Fast UI: `http://127.0.0.1:8788`
- Source inventory API: `http://127.0.0.1:8790/api/palimpsest/assistant-source-inventory`
- Period usage API: `http://127.0.0.1:8790/api/palimpsest/ai-usage`
- Current normalized table: `/Users/p/Desktop/suite/runtime/suite-v1.sqlite3`, table `timeline_activities`
- Current assistant index: `/Users/p/Desktop/suite/palimpsest/private/palimpsest-rag/index/assistant-usage/v2/latest.json`
