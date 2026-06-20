# AI Chat Dashboard Data Contract - 2026-06-20

Scope: future backend data-shape requirement for the AI Chat source mirror and dashboard-ready usage facts.

This is not a UI build request. This document records the backend contract needed so future dashboards can be built without rereading raw exports or guessing source identity.

## Core Rule

Palimpsest is the chronological parent/index surface. Every major item gets a `palimpsest_id`, timestamp, source identity, and kind. Heavy source details live in source-specific tables and join back to Palimpsest through stable IDs.

For AI Chat:

- `palimpsest`: timeline/index row per chat, session, or approved source event.
- `aichat_chats`: full chat/session mirror.
- `aichat_messages`: message/turn-level mirror.
- `aichat_token_receipts`: token, model, and cost facts.
- `aichat_sources` / artifacts: lane, export, file, and hash proof.

Do not dump all messages directly into Palimpsest. Palimpsest remains the spine; detailed message rows stay in AI Chat tables.

## Dashboard Outcomes To Support

The backend must preserve enough facts for later views such as:

- lifetime tokens
- peak tokens
- longest task/session
- current and longest streak
- daily, weekly, and cumulative token activity
- per-day token bars
- per-agent/source-lane token usage
- model usage
- tool/plugin usage
- session/thread counts
- API-equivalent cost where pricing data is known
- source freshness and last pull
- local vs web pull completeness
- source-lane degradation status

These views must work for every AI Chat source lane, not only one provider.

## Minimum AI Chat Source Lanes

| Source lane | Source family | Expected facts | Notes |
|---|---|---|---|
| `codex_local` | local Codex | sessions, events, history, cwd/project, model-per-turn when present, token receipts | Must not wait on web exports. |
| `claude_local` | local Claude | project/session files, model names when present, parent/subagent/thread links when present | Must preserve source-native IDs where available. |
| `chatgpt_web` | ChatGPT web export | conversation IDs, message IDs, parent IDs, timestamps, roles, model slug/name when present | Parse by structure, not filename only. |
| `claude_web` | Claude web export | conversation/message IDs, parent IDs, timestamps, roles when present | Parse by structure, not filename only. |

One slow or broken web lane must not block local lanes.

## Required Source Identity Fields

Every source artifact and derived row should preserve:

- `source_lane_id`
- `source_family`
- `source_provider`
- `source_artifact_id`
- `source_artifact_path`
- `source_artifact_sha256`
- `source_artifact_size_bytes`
- `source_artifact_mtime`
- `source_export_type`
- `source_export_generated_at` when available
- `pull_started_at`
- `pull_finished_at`
- `last_success_at`
- `last_failure_at`
- `pull_status`
- `parse_status`
- redacted `error_summary`

## Required Internal Identity Fields

The future mirror must have stable internal IDs for:

- `aichat_source_id`
- `aichat_sync_run_id`
- `aichat_source_artifact_id`
- `aichat_chat_id`
- `aichat_message_id`
- `aichat_token_receipt_id`
- `palimpsest_id` for chat/session registration

## Required Source-Native IDs

Where the source provides them, preserve:

- `source_chat_id`
- `source_conversation_id`
- `source_session_id`
- `source_thread_id`
- `source_message_id`
- `source_parent_message_id`
- `source_event_id`
- `source_turn_id`
- `source_row_number` or `event_index` fallback

Every row must have:

- stable internal ID
- source lane ID
- source/provider identity
- timestamp if source gives one
- deterministic fallback ID if source does not give one
- `content_hash` where content exists
- `privacy_level = private`
- `created_at`
- `updated_at`

## Palimpsest Snap-On Rule

Every chat/session gets one Palimpsest row unless a later approved design says otherwise.

Required Palimpsest shape:

- `kind = agent_session`
- `happened_at`: chat/session start or best source timestamp.
- `captured_at`: sync or pull timestamp.
- `source_system`: source lane/provider.
- `source_record_id`: source chat/session/conversation ID, or deterministic internal fallback.

`metadata_json` should include:

- `aichat_chat_id`
- `source_lane_id`
- `source_provider`
- `source_artifact_id`
- `message_count`
- `user_message_count`
- `assistant_message_count`
- `tool_message_count`
- token totals
- model summary
- `first_message_at`
- `last_message_at`
- `sync_run_id`
- `machine_accessible`
- source freshness

Do not create one Palimpsest row per message without explicit approval. Messages live in `aichat_messages` and join to Palimpsest through `aichat_chats.palimpsest_id`.

## Dashboard-Ready Metrics

The backend must be able to answer these without rereading raw files.

### Per Source Lane

- total chats
- total messages
- total turns
- total user messages
- total assistant messages
- total tool messages
- total token receipts
- total input tokens
- total output tokens
- total cached input tokens
- total reasoning tokens
- total tokens
- earliest timestamp
- latest timestamp
- last pull time
- last successful pull time
- last failed pull time
- freshness age seconds
- degraded/blocker reason

### Per Model

- `model_name`
- `model_provider`
- `model_family` if detectable
- `model_version` if detectable
- chat count
- message count
- input tokens
- output tokens
- cached tokens
- reasoning tokens
- total tokens
- `first_seen_at`
- `last_seen_at`

### Per Day

- date
- `source_lane_id`
- `model_name`
- chat count
- message count
- turn count
- input tokens
- output tokens
- cached tokens
- reasoning tokens
- total tokens
- `estimated_cost_usd` only when pricing is known
- `cost_source` / `pricing_version`
- `cost_confidence`

### Per Session Or Chat

- session duration
- message count
- model list
- total tokens
- peak single-message tokens
- `first_message_at`
- `last_message_at`
- title
- cwd/project path if local source provides it
- `agent_kind` if known
- `parent_thread_id` if known
- source branch/project if known

### Per Tool Or Plugin

- `tool_name`
- `tool_provider`
- `source_lane_id`
- run count
- `first_seen_at`
- `last_seen_at`
- linked chat/message IDs if available

Examples of tool/plugin names to preserve when the source gives them:

- `browser`
- `github`
- `computer-use`
- `chrome`
- `openai-docs`
- `web`
- `shell`
- `apply_patch`
- image/tool references when present

Do not invent tools if not present. Unknown is better than fake.

## Future Machine-Accessible Queries

Later dashboard/API work should be able to expose:

- `/api/aichat/usage-summary`
- `/api/aichat/activity?bucket=daily`
- `/api/aichat/activity?bucket=weekly`
- `/api/aichat/activity?bucket=cumulative`
- `/api/aichat/sources`
- `/api/aichat/source/:id/usage`
- `/api/aichat/models`
- `/api/aichat/tools`
- `/api/aichat/chats`
- `/api/aichat/messages?chat_id=...`
- `/api/aichat/token-receipts?chat_id=...`
- `/api/aichat/coverage`
- `/api/aichat/status`

Do not build all endpoints if they are too much for a pass. Store facts so these endpoints are possible later.

## Explicit Non-Goals

- Do not build dashboard UI now.
- Do not build chart HTML.
- Do not build Metabase dashboards.
- Do not add vector/RAG.
- Do not build mistake, insult, or annotation layers.
- Do not commit raw private chats.
- Do not fake model or cost values.
- Do not hardcode screenshots as data.
- Do not collapse all sources into one vague table.
- Do not let ChatGPT web slowness block Codex local.
- Do not create massive Palimpsest message rows without approval.

## Required Future Report Tables

After a future approved sync/materialization, report source lanes:

| Source lane | Chats | Messages | Token receipts | Models | Tools | Earliest | Latest | Last pull | Status |
|---|---:|---:|---:|---:|---:|---|---|---|---|

Report model usage:

| Model | Source lanes | Chats | Messages | Input tokens | Output tokens | Reasoning tokens | Total tokens | First seen | Last seen |
|---|---|---:|---:|---:|---:|---:|---:|---|---|

Report daily usage sample:

| Date | Source lane | Chats | Messages | Tokens | Peak message tokens | Models |
|---|---|---:|---:|---:|---:|---|

Report tools/plugins:

| Tool/plugin | Source lane | Runs | First seen | Last seen |
|---|---|---:|---|---|

Report Palimpsest snap-on:

| Check | Result |
|---|---|
| every chat has `aichat_chat_id` | |
| every chat has `palimpsest_id` | |
| every Palimpsest AI chat row links back to `aichat_chat_id` | |
| every message links to `aichat_chat_id` | |
| every token receipt links to chat/message where possible | |
| all source lanes have IDs | |
| all artifacts have hashes | |
| no raw private chats committed | |

## Current Build Boundary

This document is the deliverable for this pass. It records the future AI Chat dashboard/source-mirror contract only. It does not create schema, run materialization, write raw chat bodies, restart services, or change UI.
