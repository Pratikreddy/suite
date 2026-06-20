# Column Inventory And Bloat Audit - 2026-06-20

Generated read-only from live Postgres after the all-child typed-readiness migration. No schema/data changes were made by this audit.

## Summary

| Check | Result |
| --- | --- |
| total public tables | 14 |
| total columns | 522 |
| widest table | aichats (60 columns) |
| most sparse common columns | x.source_artifact_path 100.00%; x.source_artifact_sha256 100.00%; x.source_artifact_size_bytes 100.00%; x.source_artifact_mtime 100.00%; x.error_summary 100.00%; meetings.source_artifact_sha256 100.00%; meetings.source_artifact_size_bytes 100.00%; meetings.source_artifact_mtime 100.00%; meetings.error_summary 100.00%; switchboard.source_artifact_sha256 100.00%; switchboard.source_artifact_size_bytes 100.00%; switchboard.source_artifact_mtime 100.00%; switchboard.error_summary 100.00%; agentops.s |
| row types inspected | 15 |
| examples generated | 44 |
| raw content printed? | no |
| obvious bloat? | mixed: structured bloat, not garbage bloat |
| safe to commit after review? | yes, with monitor/trim-later notes |

## Phase 1 - Table Summary

| table | column_count | row_count |
| --- | --- | --- |
| agentops | 33 | 70 |
| aichats | 60 | 269311 |
| articles | 33 | 44 |
| charts | 33 | 147 |
| communications | 43 | 2 |
| maps | 33 | 169 |
| media | 43 | 18 |
| meetings | 34 | 13 |
| notes | 42 | 0 |
| palimpsest | 40 | 6271 |
| suite_data_registry | 27 | 208 |
| switchboard | 33 | 101 |
| x | 35 | 1359 |
| youtube | 33 | 8 |

## Phase 1 - Full Column Inventory

| table | ordinal | column_name | data_type | nullable | default | indexed? | primary_key? | foreign_key? | category |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| agentops | 1 | agentops_id | text | NO |  | yes | yes | no | primary_id |
| agentops | 2 | palimpsest_id | text | NO |  | yes | no | yes | parent_link |
| agentops | 3 | kind | text | NO | ''::text | no | no | no | typed_row |
| agentops | 4 | title | text | NO |  | no | no | no | content |
| agentops | 5 | summary | text | NO | ''::text | no | no | no | content |
| agentops | 6 | source_system | text | NO | ''::text | no | no | no | source_identity |
| agentops | 7 | source_record_id | text | NO | ''::text | no | no | no | source_identity |
| agentops | 8 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| agentops | 9 | happened_at | text | NO | ''::text | yes | no | no | timing |
| agentops | 10 | captured_at | text | NO | ''::text | no | no | no | timing |
| agentops | 11 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| agentops | 12 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| agentops | 13 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| agentops | 14 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| agentops | 15 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| agentops | 16 | label | text | NO | ''::text | no | no | no | legacy |
| agentops | 17 | row_type | text | NO | ''::text | yes | no | no | registry |
| agentops | 18 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| agentops | 19 | source_family | text | NO | ''::text | no | no | no | registry |
| agentops | 20 | source_provider | text | NO | ''::text | no | no | no | registry |
| agentops | 21 | source_artifact_id | text | NO | ''::text | yes | no | no | source_artifact |
| agentops | 22 | source_artifact_path | text | NO | ''::text | no | no | no | source_artifact |
| agentops | 23 | source_artifact_sha256 | text | NO | ''::text | no | no | no | source_artifact |
| agentops | 24 | source_artifact_size_bytes | integer | NO | 0 | no | no | no | source_artifact |
| agentops | 25 | source_artifact_mtime | text | NO | ''::text | no | no | no | timing |
| agentops | 26 | source_event_id | text | NO | ''::text | yes | no | no | source_identity |
| agentops | 27 | event_at | text | NO | ''::text | yes | no | no | timing |
| agentops | 28 | content_hash | text | NO | ''::text | yes | no | no | content_hash |
| agentops | 29 | sync_status | text | NO | ''::text | no | no | no | status |
| agentops | 30 | parse_status | text | NO | ''::text | no | no | no | status |
| agentops | 31 | error_summary | text | NO | ''::text | no | no | no | status |
| agentops | 32 | consumption_lane_id | text | NO | ''::text | no | no | no | registry |
| agentops | 33 | machine_accessible | integer | NO | 1 | no | no | no | registry |
| aichats | 1 | aichat_id | text | NO |  | yes | yes | no | primary_id |
| aichats | 2 | palimpsest_id | text | NO |  | yes | no | yes | parent_link |
| aichats | 3 | kind | text | NO | ''::text | no | no | no | typed_row |
| aichats | 4 | title | text | NO |  | no | no | no | content |
| aichats | 5 | summary | text | NO | ''::text | no | no | no | content |
| aichats | 6 | source_system | text | NO | ''::text | no | no | no | source_identity |
| aichats | 7 | source_record_id | text | NO | ''::text | no | no | no | source_identity |
| aichats | 8 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| aichats | 9 | happened_at | text | NO | ''::text | yes | no | no | timing |
| aichats | 10 | captured_at | text | NO | ''::text | no | no | no | timing |
| aichats | 11 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| aichats | 12 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| aichats | 13 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| aichats | 14 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| aichats | 15 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| aichats | 16 | label | text | NO | ''::text | no | no | no | legacy |
| aichats | 17 | conversation_text | text | NO | ''::text | no | no | no | content |
| aichats | 18 | row_type | text | NO | 'chat'::text | yes | no | no | registry |
| aichats | 19 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| aichats | 20 | source_family | text | NO | ''::text | no | no | no | registry |
| aichats | 21 | source_provider | text | NO | ''::text | no | no | no | registry |
| aichats | 22 | source_artifact_id | text | NO | ''::text | yes | no | no | source_artifact |
| aichats | 23 | source_artifact_path | text | NO | ''::text | no | no | no | source_artifact |
| aichats | 24 | source_artifact_sha256 | text | NO | ''::text | no | no | no | source_artifact |
| aichats | 25 | source_artifact_size_bytes | integer | NO | 0 | no | no | no | source_artifact |
| aichats | 26 | source_artifact_mtime | text | NO | ''::text | no | no | no | timing |
| aichats | 27 | source_event_id | text | NO | ''::text | yes | no | no | source_identity |
| aichats | 28 | event_at | text | NO | ''::text | yes | no | no | timing |
| aichats | 29 | content_hash | text | NO | ''::text | yes | no | no | content_hash |
| aichats | 30 | sync_status | text | NO | ''::text | no | no | no | status |
| aichats | 31 | parse_status | text | NO | ''::text | no | no | no | status |
| aichats | 32 | error_summary | text | NO | ''::text | no | no | no | status |
| aichats | 33 | consumption_lane_id | text | NO | ''::text | no | no | no | registry |
| aichats | 34 | machine_accessible | integer | NO | 1 | no | no | no | registry |
| aichats | 35 | aichat_chat_id | text | NO | ''::text | yes | no | no | source_identity |
| aichats | 36 | source_chat_id | text | NO | ''::text | no | no | no | source_identity |
| aichats | 37 | source_conversation_id | text | NO | ''::text | no | no | no | source_identity |
| aichats | 38 | source_session_id | text | NO | ''::text | no | no | no | source_identity |
| aichats | 39 | source_thread_id | text | NO | ''::text | no | no | no | source_identity |
| aichats | 40 | source_message_id | text | NO | ''::text | yes | no | no | source_identity |
| aichats | 41 | source_parent_message_id | text | NO | ''::text | no | no | no | source_identity |
| aichats | 42 | source_turn_id | text | NO | ''::text | no | no | no | source_identity |
| aichats | 43 | source_row_number | integer | NO | 0 | no | no | no | source_identity |
| aichats | 44 | role | text | NO | ''::text | no | no | no | model_tool |
| aichats | 45 | model | text | NO | ''::text | yes | no | no | model_tool |
| aichats | 46 | content_text | text | NO | ''::text | no | no | no | content |
| aichats | 47 | content_json | text | NO | '{}'::text | no | no | no | metadata_json |
| aichats | 48 | tool_name | text | NO | ''::text | no | no | no | model_tool |
| aichats | 49 | tool_provider | text | NO | ''::text | no | no | no | model_tool |
| aichats | 50 | input_tokens | integer | NO | 0 | no | no | no | token_metric |
| aichats | 51 | output_tokens | integer | NO | 0 | no | no | no | token_metric |
| aichats | 52 | reasoning_tokens | integer | NO | 0 | no | no | no | token_metric |
| aichats | 53 | cached_input_tokens | integer | NO | 0 | no | no | no | token_metric |
| aichats | 54 | cache_creation_input_tokens | integer | NO | 0 | no | no | no | token_metric |
| aichats | 55 | cache_read_input_tokens | integer | NO | 0 | no | no | no | token_metric |
| aichats | 56 | tool_tokens | integer | NO | 0 | no | no | no | token_metric |
| aichats | 57 | total_tokens | integer | NO | 0 | no | no | no | token_metric |
| aichats | 58 | estimated_cost_usd | text | NO | ''::text | no | no | no | token_metric |
| aichats | 59 | cost_source | text | NO | ''::text | no | no | no | typed_row |
| aichats | 60 | cost_confidence | text | NO | ''::text | no | no | no | typed_row |
| articles | 1 | article_id | text | NO |  | yes | yes | no | primary_id |
| articles | 2 | palimpsest_id | text | NO |  | yes | no | yes | parent_link |
| articles | 3 | kind | text | NO | ''::text | no | no | no | typed_row |
| articles | 4 | title | text | NO |  | no | no | no | content |
| articles | 5 | summary | text | NO | ''::text | no | no | no | content |
| articles | 6 | source_system | text | NO | ''::text | no | no | no | source_identity |
| articles | 7 | source_record_id | text | NO | ''::text | no | no | no | source_identity |
| articles | 8 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| articles | 9 | happened_at | text | NO | ''::text | yes | no | no | timing |
| articles | 10 | captured_at | text | NO | ''::text | no | no | no | timing |
| articles | 11 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| articles | 12 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| articles | 13 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| articles | 14 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| articles | 15 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| articles | 16 | label | text | NO | ''::text | no | no | no | legacy |
| articles | 17 | row_type | text | NO | ''::text | yes | no | no | registry |
| articles | 18 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| articles | 19 | source_family | text | NO | ''::text | no | no | no | registry |
| articles | 20 | source_provider | text | NO | ''::text | no | no | no | registry |
| articles | 21 | source_artifact_id | text | NO | ''::text | yes | no | no | source_artifact |
| articles | 22 | source_artifact_path | text | NO | ''::text | no | no | no | source_artifact |
| articles | 23 | source_artifact_sha256 | text | NO | ''::text | no | no | no | source_artifact |
| articles | 24 | source_artifact_size_bytes | integer | NO | 0 | no | no | no | source_artifact |
| articles | 25 | source_artifact_mtime | text | NO | ''::text | no | no | no | timing |
| articles | 26 | source_event_id | text | NO | ''::text | yes | no | no | source_identity |
| articles | 27 | event_at | text | NO | ''::text | yes | no | no | timing |
| articles | 28 | content_hash | text | NO | ''::text | yes | no | no | content_hash |
| articles | 29 | sync_status | text | NO | ''::text | no | no | no | status |
| articles | 30 | parse_status | text | NO | ''::text | no | no | no | status |
| articles | 31 | error_summary | text | NO | ''::text | no | no | no | status |
| articles | 32 | consumption_lane_id | text | NO | ''::text | no | no | no | registry |
| articles | 33 | machine_accessible | integer | NO | 1 | no | no | no | registry |
| charts | 1 | chart_id | text | NO |  | yes | yes | no | primary_id |
| charts | 2 | palimpsest_id | text | NO |  | yes | no | yes | parent_link |
| charts | 3 | kind | text | NO | ''::text | no | no | no | typed_row |
| charts | 4 | title | text | NO |  | no | no | no | content |
| charts | 5 | summary | text | NO | ''::text | no | no | no | content |
| charts | 6 | source_system | text | NO | ''::text | no | no | no | source_identity |
| charts | 7 | source_record_id | text | NO | ''::text | no | no | no | source_identity |
| charts | 8 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| charts | 9 | happened_at | text | NO | ''::text | yes | no | no | timing |
| charts | 10 | captured_at | text | NO | ''::text | no | no | no | timing |
| charts | 11 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| charts | 12 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| charts | 13 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| charts | 14 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| charts | 15 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| charts | 16 | label | text | NO | ''::text | no | no | no | legacy |
| charts | 17 | row_type | text | NO | ''::text | yes | no | no | registry |
| charts | 18 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| charts | 19 | source_family | text | NO | ''::text | no | no | no | registry |
| charts | 20 | source_provider | text | NO | ''::text | no | no | no | registry |
| charts | 21 | source_artifact_id | text | NO | ''::text | yes | no | no | source_artifact |
| charts | 22 | source_artifact_path | text | NO | ''::text | no | no | no | source_artifact |
| charts | 23 | source_artifact_sha256 | text | NO | ''::text | no | no | no | source_artifact |
| charts | 24 | source_artifact_size_bytes | integer | NO | 0 | no | no | no | source_artifact |
| charts | 25 | source_artifact_mtime | text | NO | ''::text | no | no | no | timing |
| charts | 26 | source_event_id | text | NO | ''::text | yes | no | no | source_identity |
| charts | 27 | event_at | text | NO | ''::text | yes | no | no | timing |
| charts | 28 | content_hash | text | NO | ''::text | yes | no | no | content_hash |
| charts | 29 | sync_status | text | NO | ''::text | no | no | no | status |
| charts | 30 | parse_status | text | NO | ''::text | no | no | no | status |
| charts | 31 | error_summary | text | NO | ''::text | no | no | no | status |
| charts | 32 | consumption_lane_id | text | NO | ''::text | no | no | no | registry |
| charts | 33 | machine_accessible | integer | NO | 1 | no | no | no | registry |
| communications | 1 | communication_id | text | NO |  | yes | yes | no | primary_id |
| communications | 2 | palimpsest_id | text | NO |  | yes | no | yes | parent_link |
| communications | 3 | kind | text | NO | ''::text | no | no | no | typed_row |
| communications | 4 | title | text | NO |  | no | no | no | content |
| communications | 5 | summary | text | NO | ''::text | no | no | no | content |
| communications | 6 | source_system | text | NO | ''::text | no | no | no | source_identity |
| communications | 7 | source_record_id | text | NO | ''::text | no | no | no | source_identity |
| communications | 8 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| communications | 9 | happened_at | text | NO | ''::text | yes | no | no | timing |
| communications | 10 | captured_at | text | NO | ''::text | no | no | no | timing |
| communications | 11 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| communications | 12 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| communications | 13 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| communications | 14 | label | text | NO | ''::text | no | no | no | legacy |
| communications | 15 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| communications | 16 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| communications | 17 | conversation_id | text | NO | ''::text | no | no | no | source_identity |
| communications | 18 | room_id | text | NO | ''::text | no | no | no | source_identity |
| communications | 19 | event_id | text | NO | ''::text | no | no | no | source_identity |
| communications | 20 | sender | text | NO | ''::text | no | no | no | unclear |
| communications | 21 | message_type | text | NO | ''::text | no | no | no | unclear |
| communications | 22 | body_format | text | NO | ''::text | no | no | no | unclear |
| communications | 23 | media_count | integer | NO | 0 | no | no | no | unclear |
| communications | 24 | has_media | integer | NO | 0 | no | no | no | unclear |
| communications | 25 | transcription_status | text | NO | 'not_applicable'::text | no | no | no | status |
| communications | 26 | voice_note_status | text | NO | 'not_applicable'::text | no | no | no | status |
| communications | 27 | row_type | text | NO | ''::text | yes | no | no | registry |
| communications | 28 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| communications | 29 | source_family | text | NO | ''::text | no | no | no | registry |
| communications | 30 | source_provider | text | NO | ''::text | no | no | no | registry |
| communications | 31 | source_artifact_id | text | NO | ''::text | yes | no | no | source_artifact |
| communications | 32 | source_artifact_path | text | NO | ''::text | no | no | no | source_artifact |
| communications | 33 | source_artifact_sha256 | text | NO | ''::text | no | no | no | source_artifact |
| communications | 34 | source_artifact_size_bytes | integer | NO | 0 | no | no | no | source_artifact |
| communications | 35 | source_artifact_mtime | text | NO | ''::text | no | no | no | timing |
| communications | 36 | source_event_id | text | NO | ''::text | yes | no | no | source_identity |
| communications | 37 | event_at | text | NO | ''::text | yes | no | no | timing |
| communications | 38 | content_hash | text | NO | ''::text | yes | no | no | content_hash |
| communications | 39 | sync_status | text | NO | ''::text | no | no | no | status |
| communications | 40 | parse_status | text | NO | ''::text | no | no | no | status |
| communications | 41 | error_summary | text | NO | ''::text | no | no | no | status |
| communications | 42 | consumption_lane_id | text | NO | ''::text | no | no | no | registry |
| communications | 43 | machine_accessible | integer | NO | 1 | no | no | no | registry |
| maps | 1 | map_id | text | NO |  | yes | yes | no | primary_id |
| maps | 2 | palimpsest_id | text | NO |  | yes | no | yes | parent_link |
| maps | 3 | kind | text | NO | ''::text | no | no | no | typed_row |
| maps | 4 | title | text | NO |  | no | no | no | content |
| maps | 5 | summary | text | NO | ''::text | no | no | no | content |
| maps | 6 | source_system | text | NO | ''::text | no | no | no | source_identity |
| maps | 7 | source_record_id | text | NO | ''::text | no | no | no | source_identity |
| maps | 8 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| maps | 9 | happened_at | text | NO | ''::text | yes | no | no | timing |
| maps | 10 | captured_at | text | NO | ''::text | no | no | no | timing |
| maps | 11 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| maps | 12 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| maps | 13 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| maps | 14 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| maps | 15 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| maps | 16 | label | text | NO | ''::text | no | no | no | legacy |
| maps | 17 | row_type | text | NO | ''::text | yes | no | no | registry |
| maps | 18 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| maps | 19 | source_family | text | NO | ''::text | no | no | no | registry |
| maps | 20 | source_provider | text | NO | ''::text | no | no | no | registry |
| maps | 21 | source_artifact_id | text | NO | ''::text | yes | no | no | source_artifact |
| maps | 22 | source_artifact_path | text | NO | ''::text | no | no | no | source_artifact |
| maps | 23 | source_artifact_sha256 | text | NO | ''::text | no | no | no | source_artifact |
| maps | 24 | source_artifact_size_bytes | integer | NO | 0 | no | no | no | source_artifact |
| maps | 25 | source_artifact_mtime | text | NO | ''::text | no | no | no | timing |
| maps | 26 | source_event_id | text | NO | ''::text | yes | no | no | source_identity |
| maps | 27 | event_at | text | NO | ''::text | yes | no | no | timing |
| maps | 28 | content_hash | text | NO | ''::text | yes | no | no | content_hash |
| maps | 29 | sync_status | text | NO | ''::text | no | no | no | status |
| maps | 30 | parse_status | text | NO | ''::text | no | no | no | status |
| maps | 31 | error_summary | text | NO | ''::text | no | no | no | status |
| maps | 32 | consumption_lane_id | text | NO | ''::text | no | no | no | registry |
| maps | 33 | machine_accessible | integer | NO | 1 | no | no | no | registry |
| media | 1 | media_id | text | NO |  | yes | yes | no | primary_id |
| media | 2 | palimpsest_id | text | NO |  | yes | no | yes | parent_link |
| media | 3 | kind | text | NO | ''::text | no | no | no | typed_row |
| media | 4 | title | text | NO |  | no | no | no | content |
| media | 5 | summary | text | NO | ''::text | no | no | no | content |
| media | 6 | source_system | text | NO | ''::text | no | no | no | source_identity |
| media | 7 | source_record_id | text | NO | ''::text | no | no | no | source_identity |
| media | 8 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| media | 9 | happened_at | text | NO | ''::text | yes | no | no | timing |
| media | 10 | captured_at | text | NO | ''::text | no | no | no | timing |
| media | 11 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| media | 12 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| media | 13 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| media | 14 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| media | 15 | original_path | text | NO | ''::text | no | no | no | unclear |
| media | 16 | stored_path | text | NO | ''::text | no | no | no | unclear |
| media | 17 | media_type | text | NO | ''::text | no | no | no | unclear |
| media | 18 | mime_type | text | NO | ''::text | no | no | no | unclear |
| media | 19 | image_sha256 | text | NO | ''::text | no | no | no | content_hash |
| media | 20 | image_width | integer | NO | 0 | no | no | no | unclear |
| media | 21 | image_height | integer | NO | 0 | no | no | no | unclear |
| media | 22 | original_size_bytes | integer | NO | 0 | no | no | no | unclear |
| media | 23 | stored_size_bytes | integer | NO | 0 | no | no | no | unclear |
| media | 24 | compressed | integer | NO | 0 | no | no | no | unclear |
| media | 25 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| media | 26 | label | text | NO | ''::text | no | no | no | legacy |
| media | 27 | row_type | text | NO | ''::text | yes | no | no | registry |
| media | 28 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| media | 29 | source_family | text | NO | ''::text | no | no | no | registry |
| media | 30 | source_provider | text | NO | ''::text | no | no | no | registry |
| media | 31 | source_artifact_id | text | NO | ''::text | yes | no | no | source_artifact |
| media | 32 | source_artifact_path | text | NO | ''::text | no | no | no | source_artifact |
| media | 33 | source_artifact_sha256 | text | NO | ''::text | no | no | no | source_artifact |
| media | 34 | source_artifact_size_bytes | integer | NO | 0 | no | no | no | source_artifact |
| media | 35 | source_artifact_mtime | text | NO | ''::text | no | no | no | timing |
| media | 36 | source_event_id | text | NO | ''::text | yes | no | no | source_identity |
| media | 37 | event_at | text | NO | ''::text | yes | no | no | timing |
| media | 38 | content_hash | text | NO | ''::text | yes | no | no | content_hash |
| media | 39 | sync_status | text | NO | ''::text | no | no | no | status |
| media | 40 | parse_status | text | NO | ''::text | no | no | no | status |
| media | 41 | error_summary | text | NO | ''::text | no | no | no | status |
| media | 42 | consumption_lane_id | text | NO | ''::text | no | no | no | registry |
| media | 43 | machine_accessible | integer | NO | 1 | no | no | no | registry |
| meetings | 1 | meeting_id | text | NO |  | yes | yes | no | primary_id |
| meetings | 2 | palimpsest_id | text | NO |  | yes | no | yes | parent_link |
| meetings | 3 | kind | text | NO | ''::text | no | no | no | typed_row |
| meetings | 4 | title | text | NO |  | no | no | no | content |
| meetings | 5 | summary | text | NO | ''::text | no | no | no | content |
| meetings | 6 | source_system | text | NO | ''::text | no | no | no | source_identity |
| meetings | 7 | source_record_id | text | NO | ''::text | no | no | no | source_identity |
| meetings | 8 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| meetings | 9 | happened_at | text | NO | ''::text | yes | no | no | timing |
| meetings | 10 | captured_at | text | NO | ''::text | no | no | no | timing |
| meetings | 11 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| meetings | 12 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| meetings | 13 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| meetings | 14 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| meetings | 15 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| meetings | 16 | label | text | NO | ''::text | no | no | no | legacy |
| meetings | 17 | transcript_text | text | NO | ''::text | no | no | no | content |
| meetings | 18 | row_type | text | NO | ''::text | yes | no | no | registry |
| meetings | 19 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| meetings | 20 | source_family | text | NO | ''::text | no | no | no | registry |
| meetings | 21 | source_provider | text | NO | ''::text | no | no | no | registry |
| meetings | 22 | source_artifact_id | text | NO | ''::text | yes | no | no | source_artifact |
| meetings | 23 | source_artifact_path | text | NO | ''::text | no | no | no | source_artifact |
| meetings | 24 | source_artifact_sha256 | text | NO | ''::text | no | no | no | source_artifact |
| meetings | 25 | source_artifact_size_bytes | integer | NO | 0 | no | no | no | source_artifact |
| meetings | 26 | source_artifact_mtime | text | NO | ''::text | no | no | no | timing |
| meetings | 27 | source_event_id | text | NO | ''::text | yes | no | no | source_identity |
| meetings | 28 | event_at | text | NO | ''::text | yes | no | no | timing |
| meetings | 29 | content_hash | text | NO | ''::text | yes | no | no | content_hash |
| meetings | 30 | sync_status | text | NO | ''::text | no | no | no | status |
| meetings | 31 | parse_status | text | NO | ''::text | no | no | no | status |
| meetings | 32 | error_summary | text | NO | ''::text | no | no | no | status |
| meetings | 33 | consumption_lane_id | text | NO | ''::text | no | no | no | registry |
| meetings | 34 | machine_accessible | integer | NO | 1 | no | no | no | registry |
| notes | 1 | note_id | text | NO |  | yes | yes | no | primary_id |
| notes | 2 | palimpsest_id | text | NO |  | yes | no | yes | parent_link |
| notes | 3 | kind | text | NO | ''::text | no | no | no | typed_row |
| notes | 4 | title | text | NO |  | no | no | no | content |
| notes | 5 | summary | text | NO | ''::text | no | no | no | content |
| notes | 6 | source_system | text | NO | ''::text | no | no | no | source_identity |
| notes | 7 | source_record_id | text | NO | ''::text | no | no | no | source_identity |
| notes | 8 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| notes | 9 | happened_at | text | NO | ''::text | yes | no | no | timing |
| notes | 10 | captured_at | text | NO | ''::text | no | no | no | timing |
| notes | 11 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| notes | 12 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| notes | 13 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| notes | 14 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| notes | 15 | image_path | text | NO | ''::text | no | no | no | unclear |
| notes | 16 | image_sha256 | text | NO | ''::text | no | no | no | content_hash |
| notes | 17 | ocr_text | text | NO | ''::text | no | no | no | content |
| notes | 18 | ocr_engine | text | NO | ''::text | no | no | no | unclear |
| notes | 19 | ocr_status | text | NO | 'pending'::text | no | no | no | status |
| notes | 20 | ocr_char_count | integer | NO | 0 | no | no | no | unclear |
| notes | 21 | image_width | integer | NO | 0 | no | no | no | unclear |
| notes | 22 | image_height | integer | NO | 0 | no | no | no | unclear |
| notes | 23 | image_size_bytes | integer | NO | 0 | no | no | no | unclear |
| notes | 24 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| notes | 25 | label | text | NO | ''::text | no | no | no | legacy |
| notes | 26 | row_type | text | NO | ''::text | yes | no | no | registry |
| notes | 27 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| notes | 28 | source_family | text | NO | ''::text | no | no | no | registry |
| notes | 29 | source_provider | text | NO | ''::text | no | no | no | registry |
| notes | 30 | source_artifact_id | text | NO | ''::text | yes | no | no | source_artifact |
| notes | 31 | source_artifact_path | text | NO | ''::text | no | no | no | source_artifact |
| notes | 32 | source_artifact_sha256 | text | NO | ''::text | no | no | no | source_artifact |
| notes | 33 | source_artifact_size_bytes | integer | NO | 0 | no | no | no | source_artifact |
| notes | 34 | source_artifact_mtime | text | NO | ''::text | no | no | no | timing |
| notes | 35 | source_event_id | text | NO | ''::text | yes | no | no | source_identity |
| notes | 36 | event_at | text | NO | ''::text | yes | no | no | timing |
| notes | 37 | content_hash | text | NO | ''::text | yes | no | no | content_hash |
| notes | 38 | sync_status | text | NO | ''::text | no | no | no | status |
| notes | 39 | parse_status | text | NO | ''::text | no | no | no | status |
| notes | 40 | error_summary | text | NO | ''::text | no | no | no | status |
| notes | 41 | consumption_lane_id | text | NO | ''::text | no | no | no | registry |
| notes | 42 | machine_accessible | integer | NO | 1 | no | no | no | registry |
| palimpsest | 1 | palimpsest_id | text | NO |  | yes | yes | no | primary_id |
| palimpsest | 2 | kind | text | NO |  | yes | no | no | typed_row |
| palimpsest | 3 | category | text | NO | ''::text | yes | no | no | typed_row |
| palimpsest | 4 | subcategory | text | NO | ''::text | yes | no | no | typed_row |
| palimpsest | 5 | feature_key | text | NO | ''::text | yes | no | no | typed_row |
| palimpsest | 6 | tool_key | text | NO | ''::text | yes | no | no | typed_row |
| palimpsest | 7 | title | text | NO |  | no | no | no | content |
| palimpsest | 8 | summary | text | NO | ''::text | no | no | no | content |
| palimpsest | 9 | status | text | NO | 'active'::text | yes | no | no | registry |
| palimpsest | 10 | source_system | text | NO |  | yes | no | no | source_identity |
| palimpsest | 11 | source_table | text | NO | ''::text | yes | no | no | source_identity |
| palimpsest | 12 | source_record_id | text | NO | ''::text | yes | no | no | source_identity |
| palimpsest | 13 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| palimpsest | 14 | happened_at | text | NO | ''::text | yes | no | no | timing |
| palimpsest | 15 | captured_at | text | NO | ''::text | no | no | no | timing |
| palimpsest | 16 | privacy_level | text | NO | 'private'::text | yes | no | no | registry |
| palimpsest | 17 | node_id | text | NO | 'suite-v1.5-local-manager'::text | no | no | no | legacy |
| palimpsest | 18 | content_hash | text | NO | ''::text | no | no | no | content_hash |
| palimpsest | 19 | body_text | text | NO | ''::text | no | no | no | content |
| palimpsest | 20 | body_preview | text | NO | ''::text | no | no | no | content |
| palimpsest | 21 | search_text | text | NO | ''::text | no | no | no | content |
| palimpsest | 22 | text_policy | text | NO | 'private_summary'::text | no | no | no | status |
| palimpsest | 23 | language | text | NO | 'en'::text | no | no | no | legacy |
| palimpsest | 24 | word_count | integer | NO | 0 | no | no | no | content |
| palimpsest | 25 | links_json | text | NO | '[]'::text | no | no | no | metadata_json |
| palimpsest | 26 | tags_json | text | NO | '[]'::text | no | no | no | metadata_json |
| palimpsest | 27 | connections_json | text | NO | '[]'::text | no | no | no | metadata_json |
| palimpsest | 28 | events_json | text | NO | '[]'::text | no | no | no | metadata_json |
| palimpsest | 29 | exports_json | text | NO | '[]'::text | no | no | no | metadata_json |
| palimpsest | 30 | checks_json | text | NO | '[]'::text | no | no | no | metadata_json |
| palimpsest | 31 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| palimpsest | 32 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| palimpsest | 33 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| palimpsest | 34 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| palimpsest | 35 | label | text | NO | ''::text | no | no | no | legacy |
| palimpsest | 36 | full_text | text | NO | ''::text | no | no | no | content |
| palimpsest | 37 | thread_text | text | NO | ''::text | no | no | no | content |
| palimpsest | 38 | full_text_source | text | NO | ''::text | no | no | no | unclear |
| palimpsest | 39 | full_text_chars | integer | NO | 0 | no | no | no | content |
| palimpsest | 40 | full_text_hash | text | NO | ''::text | no | no | no | content_hash |
| pg_stat_statements | 1 | userid | oid | YES |  | no | no | no | unclear |
| pg_stat_statements | 2 | dbid | oid | YES |  | no | no | no | unclear |
| pg_stat_statements | 3 | toplevel | boolean | YES |  | no | no | no | unclear |
| pg_stat_statements | 4 | queryid | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 5 | query | text | YES |  | no | no | no | unclear |
| pg_stat_statements | 6 | plans | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 7 | total_plan_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 8 | min_plan_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 9 | max_plan_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 10 | mean_plan_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 11 | stddev_plan_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 12 | calls | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 13 | total_exec_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 14 | min_exec_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 15 | max_exec_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 16 | mean_exec_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 17 | stddev_exec_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 18 | rows | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 19 | shared_blks_hit | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 20 | shared_blks_read | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 21 | shared_blks_dirtied | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 22 | shared_blks_written | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 23 | local_blks_hit | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 24 | local_blks_read | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 25 | local_blks_dirtied | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 26 | local_blks_written | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 27 | temp_blks_read | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 28 | temp_blks_written | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 29 | blk_read_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 30 | blk_write_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 31 | temp_blk_read_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 32 | temp_blk_write_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 33 | wal_records | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 34 | wal_fpi | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 35 | wal_bytes | numeric | YES |  | no | no | no | unclear |
| pg_stat_statements | 36 | jit_functions | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 37 | jit_generation_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 38 | jit_inlining_count | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 39 | jit_inlining_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 40 | jit_optimization_count | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 41 | jit_optimization_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements | 42 | jit_emission_count | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements | 43 | jit_emission_time | double precision | YES |  | no | no | no | timing |
| pg_stat_statements_info | 1 | dealloc | bigint | YES |  | no | no | no | unclear |
| pg_stat_statements_info | 2 | stats_reset | timestamp with time zone | YES |  | no | no | no | unclear |
| suite_data_registry | 1 | registry_id | text | NO |  | yes | yes | no | primary_id |
| suite_data_registry | 2 | registry_level | text | NO |  | yes | no | no | registry |
| suite_data_registry | 3 | parent_table | text | NO | 'palimpsest'::text | no | no | no | registry |
| suite_data_registry | 4 | child_table | text | NO | ''::text | yes | no | no | registry |
| suite_data_registry | 5 | row_type | text | NO | ''::text | yes | no | no | registry |
| suite_data_registry | 6 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| suite_data_registry | 7 | source_family | text | NO | ''::text | no | no | no | registry |
| suite_data_registry | 8 | source_provider | text | NO | ''::text | yes | no | no | registry |
| suite_data_registry | 9 | consumption_lane_id | text | NO | ''::text | yes | no | no | registry |
| suite_data_registry | 10 | consumption_family | text | NO | ''::text | no | no | no | registry |
| suite_data_registry | 11 | id_field_name | text | NO | ''::text | yes | no | no | registry |
| suite_data_registry | 12 | id_prefix | text | NO | ''::text | no | no | no | registry |
| suite_data_registry | 13 | id_level | text | NO | ''::text | yes | no | no | registry |
| suite_data_registry | 14 | required_fields_json | text | NO | '[]'::text | no | no | no | registry |
| suite_data_registry | 15 | indexed_fields_json | text | NO | '[]'::text | no | no | no | registry |
| suite_data_registry | 16 | allowed_child_table | text | NO | ''::text | no | no | no | registry |
| suite_data_registry | 17 | palimpsest_required | integer | NO | 0 | no | no | no | registry |
| suite_data_registry | 18 | machine_accessible | integer | NO | 1 | no | no | no | registry |
| suite_data_registry | 19 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| suite_data_registry | 20 | status | text | NO | 'active'::text | yes | no | no | registry |
| suite_data_registry | 21 | cardinality | text | NO | ''::text | yes | no | no | registry |
| suite_data_registry | 22 | parent_link_rule | text | NO | ''::text | yes | no | no | registry |
| suite_data_registry | 23 | row_scope | text | NO | ''::text | no | no | no | registry |
| suite_data_registry | 24 | description | text | NO | ''::text | no | no | no | registry |
| suite_data_registry | 25 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| suite_data_registry | 26 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| suite_data_registry | 27 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| switchboard | 1 | switchboard_id | text | NO |  | yes | yes | no | primary_id |
| switchboard | 2 | palimpsest_id | text | NO |  | yes | no | yes | parent_link |
| switchboard | 3 | kind | text | NO | ''::text | no | no | no | typed_row |
| switchboard | 4 | title | text | NO |  | no | no | no | content |
| switchboard | 5 | summary | text | NO | ''::text | no | no | no | content |
| switchboard | 6 | source_system | text | NO | ''::text | no | no | no | source_identity |
| switchboard | 7 | source_record_id | text | NO | ''::text | no | no | no | source_identity |
| switchboard | 8 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| switchboard | 9 | happened_at | text | NO | ''::text | yes | no | no | timing |
| switchboard | 10 | captured_at | text | NO | ''::text | no | no | no | timing |
| switchboard | 11 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| switchboard | 12 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| switchboard | 13 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| switchboard | 14 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| switchboard | 15 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| switchboard | 16 | label | text | NO | ''::text | no | no | no | legacy |
| switchboard | 17 | row_type | text | NO | ''::text | yes | no | no | registry |
| switchboard | 18 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| switchboard | 19 | source_family | text | NO | ''::text | no | no | no | registry |
| switchboard | 20 | source_provider | text | NO | ''::text | no | no | no | registry |
| switchboard | 21 | source_artifact_id | text | NO | ''::text | yes | no | no | source_artifact |
| switchboard | 22 | source_artifact_path | text | NO | ''::text | no | no | no | source_artifact |
| switchboard | 23 | source_artifact_sha256 | text | NO | ''::text | no | no | no | source_artifact |
| switchboard | 24 | source_artifact_size_bytes | integer | NO | 0 | no | no | no | source_artifact |
| switchboard | 25 | source_artifact_mtime | text | NO | ''::text | no | no | no | timing |
| switchboard | 26 | source_event_id | text | NO | ''::text | yes | no | no | source_identity |
| switchboard | 27 | event_at | text | NO | ''::text | yes | no | no | timing |
| switchboard | 28 | content_hash | text | NO | ''::text | yes | no | no | content_hash |
| switchboard | 29 | sync_status | text | NO | ''::text | no | no | no | status |
| switchboard | 30 | parse_status | text | NO | ''::text | no | no | no | status |
| switchboard | 31 | error_summary | text | NO | ''::text | no | no | no | status |
| switchboard | 32 | consumption_lane_id | text | NO | ''::text | no | no | no | registry |
| switchboard | 33 | machine_accessible | integer | NO | 1 | no | no | no | registry |
| x | 1 | x_id | text | NO |  | yes | yes | no | primary_id |
| x | 2 | palimpsest_id | text | NO |  | yes | no | yes | parent_link |
| x | 3 | kind | text | NO | ''::text | no | no | no | typed_row |
| x | 4 | title | text | NO |  | no | no | no | content |
| x | 5 | summary | text | NO | ''::text | no | no | no | content |
| x | 6 | source_system | text | NO | ''::text | no | no | no | source_identity |
| x | 7 | source_record_id | text | NO | ''::text | no | no | no | source_identity |
| x | 8 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| x | 9 | happened_at | text | NO | ''::text | yes | no | no | timing |
| x | 10 | captured_at | text | NO | ''::text | no | no | no | timing |
| x | 11 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| x | 12 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| x | 13 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| x | 14 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| x | 15 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| x | 16 | label | text | NO | ''::text | no | no | no | legacy |
| x | 17 | post_text | text | NO | ''::text | no | no | no | content |
| x | 18 | comments_text | text | NO | ''::text | no | no | no | content |
| x | 19 | row_type | text | NO | ''::text | yes | no | no | registry |
| x | 20 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| x | 21 | source_family | text | NO | ''::text | no | no | no | registry |
| x | 22 | source_provider | text | NO | ''::text | no | no | no | registry |
| x | 23 | source_artifact_id | text | NO | ''::text | yes | no | no | source_artifact |
| x | 24 | source_artifact_path | text | NO | ''::text | no | no | no | source_artifact |
| x | 25 | source_artifact_sha256 | text | NO | ''::text | no | no | no | source_artifact |
| x | 26 | source_artifact_size_bytes | integer | NO | 0 | no | no | no | source_artifact |
| x | 27 | source_artifact_mtime | text | NO | ''::text | no | no | no | timing |
| x | 28 | source_event_id | text | NO | ''::text | yes | no | no | source_identity |
| x | 29 | event_at | text | NO | ''::text | yes | no | no | timing |
| x | 30 | content_hash | text | NO | ''::text | yes | no | no | content_hash |
| x | 31 | sync_status | text | NO | ''::text | no | no | no | status |
| x | 32 | parse_status | text | NO | ''::text | no | no | no | status |
| x | 33 | error_summary | text | NO | ''::text | no | no | no | status |
| x | 34 | consumption_lane_id | text | NO | ''::text | no | no | no | registry |
| x | 35 | machine_accessible | integer | NO | 1 | no | no | no | registry |
| youtube | 1 | youtube_id | text | NO |  | yes | yes | no | primary_id |
| youtube | 2 | palimpsest_id | text | NO |  | yes | no | yes | parent_link |
| youtube | 3 | kind | text | NO | ''::text | no | no | no | typed_row |
| youtube | 4 | title | text | NO |  | no | no | no | content |
| youtube | 5 | summary | text | NO | ''::text | no | no | no | content |
| youtube | 6 | source_system | text | NO | ''::text | no | no | no | source_identity |
| youtube | 7 | source_record_id | text | NO | ''::text | no | no | no | source_identity |
| youtube | 8 | source_path | text | NO | ''::text | no | no | no | source_artifact |
| youtube | 9 | happened_at | text | NO | ''::text | yes | no | no | timing |
| youtube | 10 | captured_at | text | NO | ''::text | no | no | no | timing |
| youtube | 11 | privacy_level | text | NO | 'private'::text | no | no | no | registry |
| youtube | 12 | metadata_json | text | NO | '{}'::text | no | no | no | registry |
| youtube | 13 | created_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| youtube | 14 | updated_at | text | NO | to_char((now() AT TIME ZONE 'UTC'::text), 'YYYY-MM-DD"T"HH24:MI:SS'::text) | no | no | no | registry |
| youtube | 15 | annotation_json | text | NO | '{}'::text | no | no | no | metadata_json |
| youtube | 16 | label | text | NO | ''::text | no | no | no | legacy |
| youtube | 17 | row_type | text | NO | ''::text | yes | no | no | registry |
| youtube | 18 | source_lane_id | text | NO | ''::text | yes | no | no | registry |
| youtube | 19 | source_family | text | NO | ''::text | no | no | no | registry |
| youtube | 20 | source_provider | text | NO | ''::text | no | no | no | registry |
| youtube | 21 | source_artifact_id | text | NO | ''::text | yes | no | no | source_artifact |
| youtube | 22 | source_artifact_path | text | NO | ''::text | no | no | no | source_artifact |
| youtube | 23 | source_artifact_sha256 | text | NO | ''::text | no | no | no | source_artifact |
| youtube | 24 | source_artifact_size_bytes | integer | NO | 0 | no | no | no | source_artifact |
| youtube | 25 | source_artifact_mtime | text | NO | ''::text | no | no | no | timing |
| youtube | 26 | source_event_id | text | NO | ''::text | yes | no | no | source_identity |
| youtube | 27 | event_at | text | NO | ''::text | yes | no | no | timing |
| youtube | 28 | content_hash | text | NO | ''::text | yes | no | no | content_hash |
| youtube | 29 | sync_status | text | NO | ''::text | no | no | no | status |
| youtube | 30 | parse_status | text | NO | ''::text | no | no | no | status |
| youtube | 31 | error_summary | text | NO | ''::text | no | no | no | status |
| youtube | 32 | consumption_lane_id | text | NO | ''::text | no | no | no | registry |
| youtube | 33 | machine_accessible | integer | NO | 1 | no | no | no | registry |

## Phase 2 - Typed Column Sparsity Audit

| table | column | rows | non_empty_rows | empty_pct | category | keep/drop_later/needs_review |
| --- | --- | --- | --- | --- | --- | --- |
| x | row_type | 1359 | 1359 | 0.00 | registry | keep |
| x | source_lane_id | 1359 | 1359 | 0.00 | registry | keep |
| x | source_family | 1359 | 1359 | 0.00 | registry | keep |
| x | source_provider | 1359 | 1359 | 0.00 | registry | keep |
| x | source_artifact_id | 1359 | 1359 | 0.00 | source_artifact | keep |
| x | source_artifact_path | 1359 | 0 | 100.00 | source_artifact | keep |
| x | source_artifact_sha256 | 1359 | 0 | 100.00 | source_artifact | needs_review |
| x | source_artifact_size_bytes | 1359 | 0 | 100.00 | source_artifact | needs_review |
| x | source_artifact_mtime | 1359 | 0 | 100.00 | timing | needs_review |
| x | source_event_id | 1359 | 1359 | 0.00 | source_identity | monitor |
| x | event_at | 1359 | 1359 | 0.00 | timing | keep |
| x | content_hash | 1359 | 1359 | 0.00 | content_hash | keep |
| x | sync_status | 1359 | 1359 | 0.00 | status | keep |
| x | parse_status | 1359 | 1359 | 0.00 | status | keep |
| x | error_summary | 1359 | 0 | 100.00 | status | needs_review |
| x | consumption_lane_id | 1359 | 1359 | 0.00 | registry | monitor |
| x | machine_accessible | 1359 | 1359 | 0.00 | registry | keep |
| meetings | row_type | 13 | 13 | 0.00 | registry | keep |
| meetings | source_lane_id | 13 | 13 | 0.00 | registry | keep |
| meetings | source_family | 13 | 13 | 0.00 | registry | keep |
| meetings | source_provider | 13 | 13 | 0.00 | registry | keep |
| meetings | source_artifact_id | 13 | 13 | 0.00 | source_artifact | keep |
| meetings | source_artifact_path | 13 | 6 | 53.85 | source_artifact | keep |
| meetings | source_artifact_sha256 | 13 | 0 | 100.00 | source_artifact | needs_review |
| meetings | source_artifact_size_bytes | 13 | 0 | 100.00 | source_artifact | needs_review |
| meetings | source_artifact_mtime | 13 | 0 | 100.00 | timing | needs_review |
| meetings | source_event_id | 13 | 13 | 0.00 | source_identity | monitor |
| meetings | event_at | 13 | 13 | 0.00 | timing | keep |
| meetings | content_hash | 13 | 13 | 0.00 | content_hash | keep |
| meetings | sync_status | 13 | 13 | 0.00 | status | keep |
| meetings | parse_status | 13 | 13 | 0.00 | status | keep |
| meetings | error_summary | 13 | 0 | 100.00 | status | needs_review |
| meetings | consumption_lane_id | 13 | 13 | 0.00 | registry | monitor |
| meetings | machine_accessible | 13 | 13 | 0.00 | registry | keep |
| switchboard | row_type | 101 | 101 | 0.00 | registry | keep |
| switchboard | source_lane_id | 101 | 101 | 0.00 | registry | keep |
| switchboard | source_family | 101 | 101 | 0.00 | registry | keep |
| switchboard | source_provider | 101 | 101 | 0.00 | registry | keep |
| switchboard | source_artifact_id | 101 | 101 | 0.00 | source_artifact | keep |
| switchboard | source_artifact_path | 101 | 101 | 0.00 | source_artifact | keep |
| switchboard | source_artifact_sha256 | 101 | 0 | 100.00 | source_artifact | needs_review |
| switchboard | source_artifact_size_bytes | 101 | 0 | 100.00 | source_artifact | needs_review |
| switchboard | source_artifact_mtime | 101 | 0 | 100.00 | timing | needs_review |
| switchboard | source_event_id | 101 | 101 | 0.00 | source_identity | monitor |
| switchboard | event_at | 101 | 97 | 3.96 | timing | keep |
| switchboard | content_hash | 101 | 101 | 0.00 | content_hash | keep |
| switchboard | sync_status | 101 | 101 | 0.00 | status | keep |
| switchboard | parse_status | 101 | 101 | 0.00 | status | keep |
| switchboard | error_summary | 101 | 0 | 100.00 | status | needs_review |
| switchboard | consumption_lane_id | 101 | 101 | 0.00 | registry | monitor |
| switchboard | machine_accessible | 101 | 101 | 0.00 | registry | keep |
| agentops | row_type | 70 | 70 | 0.00 | registry | keep |
| agentops | source_lane_id | 70 | 70 | 0.00 | registry | keep |
| agentops | source_family | 70 | 70 | 0.00 | registry | keep |
| agentops | source_provider | 70 | 70 | 0.00 | registry | keep |
| agentops | source_artifact_id | 70 | 70 | 0.00 | source_artifact | keep |
| agentops | source_artifact_path | 70 | 70 | 0.00 | source_artifact | keep |
| agentops | source_artifact_sha256 | 70 | 0 | 100.00 | source_artifact | needs_review |
| agentops | source_artifact_size_bytes | 70 | 0 | 100.00 | source_artifact | needs_review |
| agentops | source_artifact_mtime | 70 | 0 | 100.00 | timing | needs_review |
| agentops | source_event_id | 70 | 70 | 0.00 | source_identity | monitor |
| agentops | event_at | 70 | 66 | 5.71 | timing | keep |
| agentops | content_hash | 70 | 70 | 0.00 | content_hash | keep |
| agentops | sync_status | 70 | 70 | 0.00 | status | keep |
| agentops | parse_status | 70 | 70 | 0.00 | status | keep |
| agentops | error_summary | 70 | 0 | 100.00 | status | needs_review |
| agentops | consumption_lane_id | 70 | 70 | 0.00 | registry | monitor |
| agentops | machine_accessible | 70 | 70 | 0.00 | registry | keep |
| maps | row_type | 169 | 169 | 0.00 | registry | keep |
| maps | source_lane_id | 169 | 169 | 0.00 | registry | keep |
| maps | source_family | 169 | 169 | 0.00 | registry | keep |
| maps | source_provider | 169 | 169 | 0.00 | registry | keep |
| maps | source_artifact_id | 169 | 169 | 0.00 | source_artifact | keep |
| maps | source_artifact_path | 169 | 169 | 0.00 | source_artifact | keep |
| maps | source_artifact_sha256 | 169 | 0 | 100.00 | source_artifact | needs_review |
| maps | source_artifact_size_bytes | 169 | 0 | 100.00 | source_artifact | needs_review |
| maps | source_artifact_mtime | 169 | 0 | 100.00 | timing | needs_review |
| maps | source_event_id | 169 | 169 | 0.00 | source_identity | monitor |
| maps | event_at | 169 | 81 | 52.07 | timing | keep |
| maps | content_hash | 169 | 169 | 0.00 | content_hash | keep |
| maps | sync_status | 169 | 169 | 0.00 | status | keep |
| maps | parse_status | 169 | 169 | 0.00 | status | keep |
| maps | error_summary | 169 | 0 | 100.00 | status | needs_review |
| maps | consumption_lane_id | 169 | 169 | 0.00 | registry | monitor |
| maps | machine_accessible | 169 | 169 | 0.00 | registry | keep |
| charts | row_type | 147 | 147 | 0.00 | registry | keep |
| charts | source_lane_id | 147 | 147 | 0.00 | registry | keep |
| charts | source_family | 147 | 147 | 0.00 | registry | keep |
| charts | source_provider | 147 | 147 | 0.00 | registry | keep |
| charts | source_artifact_id | 147 | 147 | 0.00 | source_artifact | keep |
| charts | source_artifact_path | 147 | 147 | 0.00 | source_artifact | keep |
| charts | source_artifact_sha256 | 147 | 0 | 100.00 | source_artifact | needs_review |
| charts | source_artifact_size_bytes | 147 | 0 | 100.00 | source_artifact | needs_review |
| charts | source_artifact_mtime | 147 | 0 | 100.00 | timing | needs_review |
| charts | source_event_id | 147 | 147 | 0.00 | source_identity | monitor |
| charts | event_at | 147 | 147 | 0.00 | timing | keep |
| charts | content_hash | 147 | 147 | 0.00 | content_hash | keep |
| charts | sync_status | 147 | 147 | 0.00 | status | keep |
| charts | parse_status | 147 | 147 | 0.00 | status | keep |
| charts | error_summary | 147 | 0 | 100.00 | status | needs_review |
| charts | consumption_lane_id | 147 | 147 | 0.00 | registry | monitor |
| charts | machine_accessible | 147 | 147 | 0.00 | registry | keep |
| aichats | row_type | 269311 | 269311 | 0.00 | registry | keep |
| aichats | source_lane_id | 269311 | 269311 | 0.00 | registry | keep |
| aichats | source_family | 269311 | 269311 | 0.00 | registry | keep |
| aichats | source_provider | 269311 | 269311 | 0.00 | registry | keep |
| aichats | source_artifact_id | 269311 | 269311 | 0.00 | source_artifact | keep |
| aichats | source_artifact_path | 269311 | 269311 | 0.00 | source_artifact | keep |
| aichats | source_artifact_sha256 | 269311 | 269311 | 0.00 | source_artifact | monitor |
| aichats | source_artifact_size_bytes | 269311 | 269107 | 0.08 | source_artifact | monitor |
| aichats | source_artifact_mtime | 269311 | 269107 | 0.08 | timing | monitor |
| aichats | source_event_id | 269311 | 269311 | 0.00 | source_identity | monitor |
| aichats | event_at | 269311 | 269311 | 0.00 | timing | keep |
| aichats | content_hash | 269311 | 269311 | 0.00 | content_hash | keep |
| aichats | sync_status | 269311 | 269311 | 0.00 | status | keep |
| aichats | parse_status | 269311 | 269311 | 0.00 | status | keep |
| aichats | error_summary | 269311 | 0 | 100.00 | status | needs_review |
| aichats | consumption_lane_id | 269311 | 269311 | 0.00 | registry | monitor |
| aichats | machine_accessible | 269311 | 269311 | 0.00 | registry | keep |
| aichats | aichat_chat_id | 269311 | 269311 | 0.00 | source_identity | keep |
| aichats | source_chat_id | 269311 | 269311 | 0.00 | source_identity | keep |
| aichats | source_conversation_id | 269311 | 3036 | 98.87 | source_identity | keep |
| aichats | source_session_id | 269311 | 216 | 99.92 | source_identity | keep |
| aichats | source_thread_id | 269311 | 0 | 100.00 | source_identity | needs_review |
| aichats | source_message_id | 269311 | 150553 | 44.10 | source_identity | keep |
| aichats | source_parent_message_id | 269311 | 106512 | 60.45 | source_identity | keep |
| aichats | source_turn_id | 269311 | 0 | 100.00 | source_identity | needs_review |
| aichats | source_row_number | 269311 | 259419 | 3.67 | source_identity | keep |
| aichats | role | 269311 | 139268 | 48.29 | model_tool | keep |
| aichats | model | 269311 | 163633 | 39.24 | model_tool | keep |
| aichats | content_text | 269311 | 177281 | 34.17 | content | keep |
| aichats | content_json | 269311 | 269311 | 0.00 | metadata_json | keep |
| aichats | tool_name | 269311 | 87402 | 67.55 | model_tool | keep |
| aichats | tool_provider | 269311 | 87402 | 67.55 | model_tool | keep |
| aichats | input_tokens | 269311 | 35620 | 86.77 | token_metric | keep |
| aichats | output_tokens | 269311 | 35659 | 86.76 | token_metric | keep |
| aichats | reasoning_tokens | 269311 | 18278 | 93.21 | token_metric | keep |
| aichats | cached_input_tokens | 269311 | 24034 | 91.08 | token_metric | keep |
| aichats | cache_creation_input_tokens | 269311 | 11250 | 95.82 | token_metric | keep |
| aichats | cache_read_input_tokens | 269311 | 11118 | 95.87 | token_metric | keep |
| aichats | tool_tokens | 269311 | 0 | 100.00 | token_metric | needs_review |
| aichats | total_tokens | 269311 | 36078 | 86.60 | token_metric | keep |
| aichats | estimated_cost_usd | 269311 | 0 | 100.00 | token_metric | needs_review |
| aichats | cost_source | 269311 | 0 | 100.00 | typed_row | needs_review |
| aichats | cost_confidence | 269311 | 0 | 100.00 | typed_row | needs_review |
| communications | row_type | 2 | 2 | 0.00 | registry | keep |
| communications | source_lane_id | 2 | 2 | 0.00 | registry | keep |
| communications | source_family | 2 | 2 | 0.00 | registry | keep |
| communications | source_provider | 2 | 2 | 0.00 | registry | keep |
| communications | source_artifact_id | 2 | 2 | 0.00 | source_artifact | keep |
| communications | source_artifact_path | 2 | 2 | 0.00 | source_artifact | keep |
| communications | source_artifact_sha256 | 2 | 0 | 100.00 | source_artifact | needs_review |
| communications | source_artifact_size_bytes | 2 | 0 | 100.00 | source_artifact | needs_review |
| communications | source_artifact_mtime | 2 | 0 | 100.00 | timing | needs_review |
| communications | source_event_id | 2 | 2 | 0.00 | source_identity | monitor |
| communications | event_at | 2 | 2 | 0.00 | timing | keep |
| communications | content_hash | 2 | 2 | 0.00 | content_hash | keep |
| communications | sync_status | 2 | 2 | 0.00 | status | keep |
| communications | parse_status | 2 | 2 | 0.00 | status | keep |
| communications | error_summary | 2 | 0 | 100.00 | status | needs_review |
| communications | consumption_lane_id | 2 | 2 | 0.00 | registry | monitor |
| communications | machine_accessible | 2 | 2 | 0.00 | registry | keep |
| articles | row_type | 44 | 44 | 0.00 | registry | keep |
| articles | source_lane_id | 44 | 44 | 0.00 | registry | keep |
| articles | source_family | 44 | 44 | 0.00 | registry | keep |
| articles | source_provider | 44 | 44 | 0.00 | registry | keep |
| articles | source_artifact_id | 44 | 44 | 0.00 | source_artifact | keep |
| articles | source_artifact_path | 44 | 44 | 0.00 | source_artifact | keep |
| articles | source_artifact_sha256 | 44 | 0 | 100.00 | source_artifact | needs_review |
| articles | source_artifact_size_bytes | 44 | 0 | 100.00 | source_artifact | needs_review |
| articles | source_artifact_mtime | 44 | 0 | 100.00 | timing | needs_review |
| articles | source_event_id | 44 | 44 | 0.00 | source_identity | monitor |
| articles | event_at | 44 | 31 | 29.55 | timing | keep |
| articles | content_hash | 44 | 44 | 0.00 | content_hash | keep |
| articles | sync_status | 44 | 44 | 0.00 | status | keep |
| articles | parse_status | 44 | 44 | 0.00 | status | keep |
| articles | error_summary | 44 | 0 | 100.00 | status | needs_review |
| articles | consumption_lane_id | 44 | 44 | 0.00 | registry | monitor |
| articles | machine_accessible | 44 | 44 | 0.00 | registry | keep |
| youtube | row_type | 8 | 8 | 0.00 | registry | keep |
| youtube | source_lane_id | 8 | 8 | 0.00 | registry | keep |
| youtube | source_family | 8 | 8 | 0.00 | registry | keep |
| youtube | source_provider | 8 | 8 | 0.00 | registry | keep |
| youtube | source_artifact_id | 8 | 8 | 0.00 | source_artifact | keep |
| youtube | source_artifact_path | 8 | 8 | 0.00 | source_artifact | keep |
| youtube | source_artifact_sha256 | 8 | 0 | 100.00 | source_artifact | needs_review |
| youtube | source_artifact_size_bytes | 8 | 0 | 100.00 | source_artifact | needs_review |
| youtube | source_artifact_mtime | 8 | 0 | 100.00 | timing | needs_review |
| youtube | source_event_id | 8 | 8 | 0.00 | source_identity | monitor |
| youtube | event_at | 8 | 8 | 0.00 | timing | keep |
| youtube | content_hash | 8 | 8 | 0.00 | content_hash | keep |
| youtube | sync_status | 8 | 8 | 0.00 | status | keep |
| youtube | parse_status | 8 | 8 | 0.00 | status | keep |
| youtube | error_summary | 8 | 0 | 100.00 | status | needs_review |
| youtube | consumption_lane_id | 8 | 8 | 0.00 | registry | monitor |
| youtube | machine_accessible | 8 | 8 | 0.00 | registry | keep |
| notes | row_type | 0 | 0 | 0.00 | registry | keep |
| notes | source_lane_id | 0 | 0 | 0.00 | registry | keep |
| notes | source_family | 0 | 0 | 0.00 | registry | keep |
| notes | source_provider | 0 | 0 | 0.00 | registry | keep |
| notes | source_artifact_id | 0 | 0 | 0.00 | source_artifact | keep |
| notes | source_artifact_path | 0 | 0 | 0.00 | source_artifact | keep |
| notes | source_artifact_sha256 | 0 | 0 | 0.00 | source_artifact | needs_review |
| notes | source_artifact_size_bytes | 0 | 0 | 0.00 | source_artifact | needs_review |
| notes | source_artifact_mtime | 0 | 0 | 0.00 | timing | needs_review |
| notes | source_event_id | 0 | 0 | 0.00 | source_identity | needs_review |
| notes | event_at | 0 | 0 | 0.00 | timing | keep |
| notes | content_hash | 0 | 0 | 0.00 | content_hash | keep |
| notes | sync_status | 0 | 0 | 0.00 | status | keep |
| notes | parse_status | 0 | 0 | 0.00 | status | keep |
| notes | error_summary | 0 | 0 | 0.00 | status | needs_review |
| notes | consumption_lane_id | 0 | 0 | 0.00 | registry | needs_review |
| notes | machine_accessible | 0 | 0 | 0.00 | registry | keep |
| media | row_type | 18 | 18 | 0.00 | registry | keep |
| media | source_lane_id | 18 | 18 | 0.00 | registry | keep |
| media | source_family | 18 | 18 | 0.00 | registry | keep |
| media | source_provider | 18 | 18 | 0.00 | registry | keep |
| media | source_artifact_id | 18 | 18 | 0.00 | source_artifact | keep |
| media | source_artifact_path | 18 | 18 | 0.00 | source_artifact | keep |
| media | source_artifact_sha256 | 18 | 0 | 100.00 | source_artifact | needs_review |
| media | source_artifact_size_bytes | 18 | 0 | 100.00 | source_artifact | needs_review |
| media | source_artifact_mtime | 18 | 0 | 100.00 | timing | needs_review |
| media | source_event_id | 18 | 18 | 0.00 | source_identity | monitor |
| media | event_at | 18 | 18 | 0.00 | timing | keep |
| media | content_hash | 18 | 18 | 0.00 | content_hash | keep |
| media | sync_status | 18 | 18 | 0.00 | status | keep |
| media | parse_status | 18 | 18 | 0.00 | status | keep |
| media | error_summary | 18 | 0 | 100.00 | status | needs_review |
| media | consumption_lane_id | 18 | 18 | 0.00 | registry | monitor |
| media | machine_accessible | 18 | 18 | 0.00 | registry | keep |

## Phase 3 - Row Type Examples

Examples intentionally omit private/raw bodies. `content_text_chars` is a length only; `metadata_keys` lists keys only.

| table | row_type | example_no | primary_id | palimpsest_id | source_lane_id | consumption_lane_id | source_record_id | source_artifact_id | source_event_id | source_message_id | model | tool_name | event_at | content_hash | content_text_chars | metadata_keys |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| x | post | 1 | item:3cd65031e0025070ac72572511d2c4cf | item:f0e52823d10b51eebf100870112d8eaf | x_scraper | timeline | 2067535441050624300 | x_artifact_a4f4d8cd7c145469a7f448695103106a | 2067535441050624300 |  |  |  | 2026-06-18T09:10:36+00:00 | 14be93946f3521a8535e1d1f0f55cdd7 | 0 | agent_kind,agent_nickname,collected_at,held_fields,kind,lane_key,media_refs,message_count,model,parent_thread_id,record_kind,root_key,source_modalities,source_type,stream,text_quality,thread_key,token_count |
| x | post | 2 | item:61f670d1608358afaad937190085afc0 | item:a312e44976875d5986a261d3b7b707c0 | x_scraper | timeline | 2067470615682888153 | x_artifact_af09deb2655d081ea53cc59cdd647cf9 | 2067470615682888153 |  |  |  | 2026-06-18T04:53:01+00:00 | 980dc59bee6958f8fefe24d97793f74c | 0 | agent_kind,agent_nickname,collected_at,held_fields,kind,lane_key,media_refs,message_count,model,parent_thread_id,record_kind,root_key,source_modalities,source_type,stream,text_quality,thread_key,token_count |
| x | post | 3 | item:dfda24a8ed685b4382d65d96821afbad | item:ca294c0421e55a32be2217544ceaa96a | x_scraper | timeline | 2067425700462899658 | x_artifact_f8b8487a1f3dbf9bb4c640be60b58a4a | 2067425700462899658 |  |  |  | 2026-06-18T01:54:32+00:00 | 7f727758745f9a21a7395f15818fa620 | 0 | agent_kind,agent_nickname,collected_at,held_fields,kind,lane_key,media_refs,message_count,model,parent_thread_id,record_kind,root_key,source_modalities,source_type,stream,text_quality,thread_key,token_count |
| meetings | meeting | 1 | item:ee29ea922ba5529181f9198296f954e2 | item:bb3c52b1da9751a780d971881ebaa18a | meeting_bric | meeting_library | 2026-06-16_screen-recording-2026-06-16-at-10-55-34-am | meetings_artifact_61be2a8ce160264d34c0a32bf37093f2 | 2026-06-16_screen-recording-2026-06-16-at-10-55-34-am |  |  |  | 2026-06-16T00:00:00+00:00 | 16ef85cdc210c73882bdc7350584f38c | 0 | agent_kind,agent_nickname,collected_at,held_fields,kind,lane_key,media_refs,message_count,model,parent_thread_id,record_kind,root_key,source_modalities,source_text_column,source_type,speaker,speaker_artifacts,stream,thread_key,token_count |
| meetings | meeting | 2 | item:7576e2fa4f1450a8a5f51b5f0d1b19c6 | item:f8084b10c27855e593fa51e51de5fcbd | meeting_bric | meeting_library | 2026-06-15_screen-recording-2026-06-15-at-2-17-36-pm | meetings_artifact_2a20700c11196852a05cfdb47452e977 | 2026-06-15_screen-recording-2026-06-15-at-2-17-36-pm |  |  |  | 2026-06-15T00:00:00+00:00 | 0f6a411c4621602847664bdc3f0a59f7 | 0 | agent_kind,agent_nickname,collected_at,held_fields,kind,lane_key,media_refs,message_count,model,parent_thread_id,record_kind,root_key,source_modalities,source_text_column,source_type,speaker,speaker_artifacts,stream,thread_key,token_count |
| meetings | meeting | 3 | item:1366f62ac009555e94b8122bf162de6e | item:0849ec57a4ce5be0a8070877cacce4ff | meeting_bric | meeting_library | 2026-06-10_screen-recording-2026-06-10-at-10-55-58-am | meetings_artifact_7a66029a9b46c21856b23811dc814b60 | 2026-06-10_screen-recording-2026-06-10-at-10-55-58-am |  |  |  | 2026-06-10T00:00:00+00:00 | 0452dcb45269a4ea64c8f46a1fae4439 | 0 | agent_kind,agent_nickname,collected_at,held_fields,kind,lane_key,media_refs,message_count,model,parent_thread_id,record_kind,root_key,source_modalities,source_text_column,source_type,speaker,speaker_artifacts,stream,thread_key,token_count |
| switchboard | task | 1 | item:645d57d155cc59f7895bfa36d312673e | item:b81d6c3b270c558db03388ced41108c6 | switchboard_task_ledger | task_ledger | tasks-completed:3493e37c88ae5bb7b456906fb29eeda8 | switchboard_artifact_2db062db36aa565be24308fb83eb388d | tasks-completed:3493e37c88ae5bb7b456906fb29eeda8 |  |  |  | 2026-06-08T03:56:00+00:00 | c84bb692071829a75484ab8555133184 | 0 | body,source_id,summary,tags,timestamp,title |
| switchboard | task | 2 | item:8bc3abcc7e475034b5fcb6ba92af7632 | item:befc9f1190985665bb8ab7a3247fe251 | switchboard_task_ledger | task_ledger | tasks-completed:9daa845791475012b76d8c0e0f47e408 | switchboard_artifact_2db062db36aa565be24308fb83eb388d | tasks-completed:9daa845791475012b76d8c0e0f47e408 |  |  |  | 2026-06-08T03:56:00+00:00 | 316be2c1939daea05b26cb79aa408aaf | 0 | body,source_id,summary,tags,timestamp,title |
| switchboard | task | 3 | item:d96fc59f62f659cba4005a6345cb843e | item:ed56fe6d65d5562ca546f26b73811170 | switchboard_task_ledger | task_ledger | tasks-completed:b0b1374720805409810b00d95d328659 | switchboard_artifact_2db062db36aa565be24308fb83eb388d | tasks-completed:b0b1374720805409810b00d95d328659 |  |  |  | 2026-06-08T03:56:00+00:00 | 6b8edeeef54b140a701ed1145040454b | 0 | body,source_id,summary,tags,timestamp,title |
| agentops | note | 1 | item:8dcf8c39849d5245b2e35479c2755be8 | item:08f323a730205e5cbdf26000fb9a9a74 | canonical_editor | manager | suite-insultbench-aichat-analysis-lane-contract-20260620 | agentops_artifact_233b108d9f9d97ad72dbd7b8126216d2 | suite-insultbench-aichat-analysis-lane-contract-20260620 |  |  |  | 2026-06-20T09:43:48+00:00 | 454abf15fce4c49abd98a4b4737eda32 | 0 | approval_agent,approval_ref,approval_status,held_fields,kind,lane_key,media_refs,owner,root_key,stream,targets,timestamp |
| agentops | note | 2 | item:776a877738675b6c8e8b9ba470f4e0e0 | item:0fb159cd9e2e591aad5df8828d1255a8 | canonical_editor | manager | suite-gpt-pro-source-rationale-feedback-contract-20260620 | agentops_artifact_233b108d9f9d97ad72dbd7b8126216d2 | suite-gpt-pro-source-rationale-feedback-contract-20260620 |  |  |  | 2026-06-20T09:36:48+00:00 | 70059adcee6a53d904614f99de109380 | 0 | approval_agent,approval_ref,approval_status,held_fields,kind,lane_key,media_refs,owner,root_key,stream,targets,timestamp |
| agentops | note | 3 | item:be0007beb14151d781aa7fe128c24855 | item:f75daedf43aa51ec9d368eae50ced795 | canonical_editor | manager | suite-gpt-pro-frustration-evidence-packet-and-branch-rule-20260620 | agentops_artifact_233b108d9f9d97ad72dbd7b8126216d2 | suite-gpt-pro-frustration-evidence-packet-and-branch-rule-20260620 |  |  |  | 2026-06-20T09:33:20+00:00 | 7da85848cf5b03bd7fd7e68eff183bcb | 0 | approval_agent,approval_ref,approval_status,held_fields,kind,lane_key,media_refs,owner,root_key,stream,targets,timestamp |
| maps | map | 1 | item:12baf6bee0785659a4641df014ff1e89 | item:6996cc3d941c51d3a4ea96958f152a74 | pratikr_public_data | map_browser | map-070 | maps_artifact_db47042908774410c42074552f580b87 | map-070 |  |  |  | 2024-11-28T00:00:00+00:00 | d6f6fd7dbfc1f545c0cd9164ff3fcb3c | 0 | annotationConfidence,collectionTags,dataType,filename,id,inferredPlace,mapForm,notes,publicSrc,safety,subject,tags,title,visibleText,visualFeatures |
| maps | map | 2 | item:333f9bdbdb885ecca7befb736ed9cd42 | item:d973474752265d8d8b96b7f184ba79e8 | pratikr_public_data | map_browser | map-069 | maps_artifact_db47042908774410c42074552f580b87 | map-069 |  |  |  | 2024-11-19T00:00:00+00:00 | 86f1a97173898cf711fcee1413728bec | 0 | annotationConfidence,collectionTags,dataType,filename,id,inferredPlace,mapForm,notes,publicSrc,safety,subject,tags,title,visibleText,visualFeatures |
| maps | map | 3 | item:1093bdaf93555683a08237eda304e851 | item:0a59cbaa9081596ba0cbe89f7f8ca738 | pratikr_public_data | map_browser | map-068 | maps_artifact_db47042908774410c42074552f580b87 | map-068 |  |  |  | 2024-10-28T00:00:00+00:00 | 51aa419315de6d0dfb6258693f257c64 | 0 | annotationConfidence,collectionTags,dataType,filename,id,inferredPlace,mapForm,notes,publicSrc,safety,subject,tags,title,visibleText,visualFeatures |
| charts | chart | 1 | item:a3e9c6a6313b513797f7353a580893da | item:1c63e39a4df65a438d1e3168efd24306 | pratikr_public_data | chart_browser | energy-mix-united-states | charts_artifact_806302f55d29834a2d715a0daff94bdf | energy-mix-united-states |  |  |  | 2026-06-03T02:03:16+00:00 | 2534a427287e0bc2deef7f1a03fb0334 | 0 | capturedAt,chartType,confidence,domain,extension,fileName,id,mediaType,safety,safetyFlags,signalType,sourcePath,summary,tags,title |
| charts | chart | 2 | item:1ad24c934d4450dc913dc4e357e18b09 | item:eab8fb2520eb538691c3743a51ab3692 | pratikr_public_data | chart_browser | img-6984 | charts_artifact_806302f55d29834a2d715a0daff94bdf | img-6984 |  |  |  | 2026-06-03T02:03:14+00:00 | 2b237865101a0dd655dfaf4be5b905e1 | 0 | capturedAt,chartType,confidence,domain,extension,fileName,id,mediaType,publicSrc,safety,safetyFlags,signalType,sourcePath,summary,tags,title |
| charts | chart | 3 | item:1be9c7cf447651609dd71f9dd2032a8d | item:71cecab4ae915cedb86ae536686c0fa7 | pratikr_public_data | chart_browser | img-2735 | charts_artifact_806302f55d29834a2d715a0daff94bdf | img-2735 |  |  |  | 2026-06-03T02:03:14+00:00 | ce6a1c3065a68c01d0fe41e602bc8516 | 0 | capturedAt,chartType,confidence,domain,extension,fileName,id,mediaType,publicSrc,safety,safetyFlags,signalType,sourcePath,summary,tags,title |
| aichats | chat | 1 | aichat_chat_d4ff8387517ee656f7e5d43f31df2a2c | item:fcb37307678c54a9abcd30aa6eacc8b5 | codex_local | usage_summary | rollout-2026-06-20T15-44-20-019ee486-334f-7d41-8aa7-94ad8c89ee0d | aichat_art_c5e634b4b1ca1181e1a8627be36ef85d | rollout-2026-06-20T15-44-20-019ee486-334f-7d41-8aa7-94ad8c89ee0d |  |  |  | 2026-06-20T10:15:11.106000Z | a3ead95b2b9cdf6b5d3e73dd177723f89f057487d1002f104dc62d75c4f748af | 0 | source_lane_id,source_path |
| aichats | chat | 2 | aichat_chat_de47012049987d7ede667b06c3db1fe3 | item:62c994549eb5566dbc16d35337009d0c | codex_local | usage_summary | rollout-2026-06-19T12-01-23-019ede93-b9ce-7fe3-b87e-7e72afda6b91 | aichat_art_71ac8e75ec27d293dd33b9e2b8451934 | rollout-2026-06-19T12-01-23-019ede93-b9ce-7fe3-b87e-7e72afda6b91 |  |  |  | 2026-06-19T06:31:29.277000Z | d09876e52c69db532e6a8e7629f9d54ab0319be9e2aca2e0bb57efc2e2622d8a | 0 | source_lane_id,source_path |
| aichats | chat | 3 | aichat_chat_5db9536494650264a4ae766fcd66f663 | item:38b34a5021a750d9b41ffa2fa4f7cb8a | claude_local | usage_summary | 452ca17b-1c0b-420f-8842-ee40061b87cf | aichat_art_fd0795224b8d5e44df6b73dfafd566e7 | 452ca17b-1c0b-420f-8842-ee40061b87cf |  |  |  | 2026-06-19T06:24:58.909000Z | 1f14dbc266300a7c568226e1d01bdccb62abcdd558594c1b0c2fcde0a8a7520c | 0 | source_lane_id,source_path |
| aichats | message | 1 | aichat_msg_63a2b2a14d68455fe3e28a6edfd92dca | item:fcb37307678c54a9abcd30aa6eacc8b5 | codex_local | usage_summary | msg_0ec69c284d7084a1016a36c3ceb4a48191884dbd658d07c8be | aichat_art_c5e634b4b1ca1181e1a8627be36ef85d | msg_0ec69c284d7084a1016a36c3ceb4a48191884dbd658d07c8be | msg_0ec69c284d7084a1016a36c3ceb4a48191884dbd658d07c8be | gpt-5.5 |  | 2026-06-20T16:46:07.441000Z | f418c97e0d8348c06ad82cc70f6be2efb59c725d3d6f49f6ddddec92d182978d | 137 | message_type |
| aichats | message | 2 | aichat_msg_c9436d85da1ad200d7515fb95c6ead6f | item:fcb37307678c54a9abcd30aa6eacc8b5 | codex_local | usage_summary | rs_0ec69c284d7084a1016a36c3ce8248819186ee97a1f5ce4439 | aichat_art_c5e634b4b1ca1181e1a8627be36ef85d | rs_0ec69c284d7084a1016a36c3ce8248819186ee97a1f5ce4439 | rs_0ec69c284d7084a1016a36c3ce8248819186ee97a1f5ce4439 | gpt-5.5 |  | 2026-06-20T16:46:06.498000Z | e37ad981ddde89dd597fc10ec57fa430153ed0e9d814f4f0248303454bae59e2 | 0 | message_type |
| aichats | message | 3 | aichat_msg_b67907731c62d0eaa47f4b6fa0f33704 | item:fcb37307678c54a9abcd30aa6eacc8b5 | codex_local | usage_summary | msg_0ec69c284d7084a1016a36c3c6561c8191a3db281fbdce0003 | aichat_art_c5e634b4b1ca1181e1a8627be36ef85d | msg_0ec69c284d7084a1016a36c3c6561c8191a3db281fbdce0003 | msg_0ec69c284d7084a1016a36c3c6561c8191a3db281fbdce0003 | gpt-5.5 |  | 2026-06-20T16:46:04.068000Z | 8d99e395b9e2cefe521d7ca0fbc07337b8179116152433437d515feb8087d40a | 136 | message_type |
| aichats | model_usage | 1 | aichat_model_4d7f9b3ca572161c2c3d17b3e372208b | item:fcb37307678c54a9abcd30aa6eacc8b5 | codex_local | usage_summary | rollout-2026-06-20T15-44-20-019ee486-334f-7d41-8aa7-94ad8c89ee0d:model_usage | aichat_art_c5e634b4b1ca1181e1a8627be36ef85d | rollout-2026-06-20T15-44-20-019ee486-334f-7d41-8aa7-94ad8c89ee0d:model_usage |  | gpt-5.5 |  | 2026-06-20T10:15:11.106000Z | 44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a | 0 | models |
| aichats | model_usage | 2 | aichat_model_de7cc7c4793ee0da7e28c58f4f88824f | item:62c994549eb5566dbc16d35337009d0c | codex_local | usage_summary | rollout-2026-06-19T12-01-23-019ede93-b9ce-7fe3-b87e-7e72afda6b91:model_usage | aichat_art_71ac8e75ec27d293dd33b9e2b8451934 | rollout-2026-06-19T12-01-23-019ede93-b9ce-7fe3-b87e-7e72afda6b91:model_usage |  | gpt-5.5 |  | 2026-06-19T06:31:29.277000Z | 44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a | 0 | models |
| aichats | model_usage | 3 | aichat_model_6136237f634dd5bd9d2340a4ef9850e3 | item:38b34a5021a750d9b41ffa2fa4f7cb8a | claude_local | usage_summary | 452ca17b-1c0b-420f-8842-ee40061b87cf:model_usage | aichat_art_fd0795224b8d5e44df6b73dfafd566e7 | 452ca17b-1c0b-420f-8842-ee40061b87cf:model_usage |  | claude-opus-4-8,<synthetic> |  | 2026-06-19T06:24:58.909000Z | 44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a | 0 | models |
| aichats | token_receipt | 1 | aichat_tok_fc58aacc1f99048553db2f89abbcd402 | item:fcb37307678c54a9abcd30aa6eacc8b5 | codex_local | usage_summary | rollout-2026-06-20T15-44-20-019ee486-334f-7d41-8aa7-94ad8c89ee0d:token:2168 | aichat_art_c5e634b4b1ca1181e1a8627be36ef85d | rollout-2026-06-20T15-44-20-019ee486-334f-7d41-8aa7-94ad8c89ee0d:token:2168 |  | gpt-5.5 |  | 2026-06-20T16:46:04.576000Z | cbb80bfcfd6d22bdf9498477738e257a4d87728bef9e111ed58f5a49268bda63 | 0 | provider_total_reported |
| aichats | token_receipt | 2 | aichat_tok_08403253171d81aa7ebba20ffc62f5c2 | item:fcb37307678c54a9abcd30aa6eacc8b5 | codex_local | usage_summary | rollout-2026-06-20T15-44-20-019ee486-334f-7d41-8aa7-94ad8c89ee0d:token:2160 | aichat_art_c5e634b4b1ca1181e1a8627be36ef85d | rollout-2026-06-20T15-44-20-019ee486-334f-7d41-8aa7-94ad8c89ee0d:token:2160 |  | gpt-5.5 |  | 2026-06-20T16:45:55.908000Z | d8a9db120cbc0746577ac1506a968aafb6c0361e16a13c89fde3b4d90f82eb2b | 0 | provider_total_reported |
| aichats | token_receipt | 3 | aichat_tok_3e07d890c92cdc1cc48fb98f3ca76103 | item:fcb37307678c54a9abcd30aa6eacc8b5 | codex_local | usage_summary | rollout-2026-06-20T15-44-20-019ee486-334f-7d41-8aa7-94ad8c89ee0d:token:2153 | aichat_art_c5e634b4b1ca1181e1a8627be36ef85d | rollout-2026-06-20T15-44-20-019ee486-334f-7d41-8aa7-94ad8c89ee0d:token:2153 |  | gpt-5.5 |  | 2026-06-20T16:45:35.826000Z | e171a5f141735b5f2afc1b4cb227accc7c3b4e683313b3e687869cbfe9adb684 | 0 | provider_total_reported |
| aichats | tool_call | 1 | aichat_tool_f124e2fb1a279a5019133f7bbf4ce66b | item:fcb37307678c54a9abcd30aa6eacc8b5 | codex_local | usage_summary | call_0lT7pzn6hXOGQi1rGO3B7ezL | aichat_art_c5e634b4b1ca1181e1a8627be36ef85d | call_0lT7pzn6hXOGQi1rGO3B7ezL |  |  | shell_command | 2026-06-20T16:46:08.708000Z | 5bb28fab4a691688bf23b6ca83005215304ae661669b138aaff0e3ac04280892 | 13 | tool_type |
| aichats | tool_call | 2 | aichat_tool_6ae5b94b970e480a675c327fce5d577b | item:fcb37307678c54a9abcd30aa6eacc8b5 | codex_local | usage_summary | call_vkjoOQ0cvU50aVFpsgKbQy7k | aichat_art_c5e634b4b1ca1181e1a8627be36ef85d | call_vkjoOQ0cvU50aVFpsgKbQy7k |  |  | function_call_output | 2026-06-20T16:46:04.575000Z | 81486366ecca89b86c49432d13c4109a33addd326be20b54c94a4af52016e4f8 | 239 | tool_type |
| aichats | tool_call | 3 | aichat_tool_03cbba17c507e33cbdda7150291e6f78 | item:fcb37307678c54a9abcd30aa6eacc8b5 | codex_local | usage_summary | call_yh8OO7Q5IjJzSiBFnUbMU501 | aichat_art_c5e634b4b1ca1181e1a8627be36ef85d | call_yh8OO7Q5IjJzSiBFnUbMU501 |  |  | function_call_output | 2026-06-20T16:46:04.454000Z | 7260fe25eadf5791214f76a2a662ee9e7435ac2dd373ef4890db5d8d2497f419 | 44 | tool_type |
| communications | message | 1 | item:159742ff635357999250a30284426024 | item:89ddf127ca3e541cad97d2f6fa21acdd | matrix_element | conversation_browser | $MvFspWX30WyyXAXq99kZleLuxkPnrruH3InwePauY3g | communications_artifact_cea5d64df4e137d3a95415ada05ad01c | $MvFspWX30WyyXAXq99kZleLuxkPnrruH3InwePauY3g |  |  |  | 2026-06-18T13:55:21.769000+00:00 | 032435d28369dff3bd8d2b299075cc00 | 0 | body,body_format,captured_at,collection_status,conversation_id,event_id,event_type,formatted_body,happened_at,has_media,id,media_count,media_ids,media_items,message_type,origin_server_ts,room_id,sender,source_modalities,source_ref_id,source_system,source_text_column,source_tool,summary,transcribed_a |
| communications | message | 2 | item:7461e8272ea65503add8e193edbed83b | item:53296f242289559395fced384e26f619 | matrix_element | conversation_browser | $GiR3Wiv4VSGXjjxPIJzwUU5Zzuz07uRKxnjl6JDyrc0 | communications_artifact_cea5d64df4e137d3a95415ada05ad01c | $GiR3Wiv4VSGXjjxPIJzwUU5Zzuz07uRKxnjl6JDyrc0 |  |  |  | 2026-06-18T11:50:06.843000+00:00 | 280e46c7094ed533a69133aec6184537 | 0 | body,body_format,captured_at,collection_status,conversation_id,event_id,event_type,formatted_body,happened_at,has_media,id,media_count,media_ids,media_items,message_type,origin_server_ts,room_id,sender,source_modalities,source_ref_id,source_system,source_text_column,source_tool,transcription_status, |
| articles | article | 1 | item:1e6af8bb38805965b249d14fb1fbf8ec | item:b3dba51a659456f783743425d4f16f98 | pratikr_public_data | article_browser | https://x.com/pratikredy/status/2043535091138498768 | articles_artifact_3f2e8525536e96488b8081b64e61c8bf | https://x.com/pratikredy/status/2043535091138498768 |  |  |  | 2026-04-13T00:00:00+00:00 | 1d6b740aaab9c7d5b4effc4980787762 | 0 | date,excerpt,title,topic,url |
| articles | article | 2 | item:764d2afac20759a6ae5d6ab7f683be92 | item:60fea02e9a135569aee6f78f4b8e7e5f | pratikr_public_data | article_browser | https://x.com/pratikredy/status/2043531826023772587 | articles_artifact_3f2e8525536e96488b8081b64e61c8bf | https://x.com/pratikredy/status/2043531826023772587 |  |  |  | 2026-04-13T00:00:00+00:00 | c4a67038e842bb9f8e9b474fa2a05746 | 0 | date,excerpt,title,topic,url |
| articles | article | 3 | item:11abd047a2975b60b2dad2685cc6b931 | item:643eb3ab596b55b38c26d71d5ead07c6 | pratikr_public_data | article_browser | https://x.com/pratikredy/status/2042987223541527010 | articles_artifact_3f2e8525536e96488b8081b64e61c8bf | https://x.com/pratikredy/status/2042987223541527010 |  |  |  | 2026-04-11T00:00:00+00:00 | e8696f3e0db0d497fddf89d11f3b3959 | 0 | date,excerpt,title,topic,url |
| youtube | video | 1 | item:45b1e7b133695ef88c77789e7132206a | item:3f9be2f5882859be90cb10b17cc1e41b | youtube | video_browser | 43N-u1DViIw | youtube_artifact_c346f9eae2a3cabdaac464579f41511d | 43N-u1DViIw |  |  |  | 2025-05-26T00:00:00+00:00 | b05d3529203452d9b8b834d36880b7b8 | 0 | annotation,embedUrl,id,publishedText,thumbnailUrl,title,url |
| youtube | video | 2 | item:c85e08f71eb853418e70fc3134230805 | item:c867b4a37507504abd704f2ead9b551b | youtube | video_browser | 7c5U9sup31U | youtube_artifact_c346f9eae2a3cabdaac464579f41511d | 7c5U9sup31U |  |  |  | 2024-10-18T00:00:00+00:00 | 76ed555b080e299334f586590024cbc4 | 0 | annotation,embedUrl,id,publishedText,thumbnailUrl,title,url |
| youtube | video | 3 | item:e719c89de20d543e923f56ff371a46c9 | item:5d0e549951b556a499cb93324a859b0e | youtube | video_browser | FzRqAn1my7Q | youtube_artifact_c346f9eae2a3cabdaac464579f41511d | FzRqAn1my7Q |  |  |  | 2024-05-23T00:00:00+00:00 | cd6c3a0099135afe6da78b94d1c82ebd | 0 | annotation,embedUrl,id,publishedText,thumbnailUrl,title,url |
| media | media | 1 | item:b1b9b49a10b45e1cbce4833717203241 | item:1e7b628bdc9b5d378b0d95f21b19f2ba | media_library | media_browser | 8834f9bd7bb9350c | media_artifact_5c3f6d5e8e8fc97f0bd3888916538249 | 8834f9bd7bb9350c |  |  |  | 2026-06-19T06:07:50.734526+00:00 | 5c28713e1dd07c73e909ca1effb6adb0 | 0 | captured_at,compressed,happened_at,id,image_height,image_sha256,image_width,media_type,mime_type,original_path,original_size_bytes,stored_path,stored_size_bytes,title |
| media | media | 2 | item:4d81db2628b257ab846adf84ac33977f | item:022bbb31226e5636b10c8260b6cba7d9 | media_library | media_browser | 1ab96b5fcd4c55cd | media_artifact_5c3f6d5e8e8fc97f0bd3888916538249 | 1ab96b5fcd4c55cd |  |  |  | 2026-06-19T06:07:49.389393+00:00 | df3c8e6dea02e219d65e3a090f9e4397 | 0 | captured_at,compressed,happened_at,id,image_height,image_sha256,image_width,media_type,mime_type,original_path,original_size_bytes,stored_path,stored_size_bytes,title |
| media | media | 3 | item:481a495ffa69520ab1cd767cccc37cec | item:69592330957157e891641c7b208aee20 | media_library | media_browser | d5da2a2bc713fcf0 | media_artifact_5c3f6d5e8e8fc97f0bd3888916538249 | d5da2a2bc713fcf0 |  |  |  | 2026-06-19T06:07:48.121201+00:00 | f7fc7e444627be50c87b3b3d5ad3e1eb | 0 | captured_at,compressed,happened_at,id,image_height,image_sha256,image_width,media_type,mime_type,original_path,original_size_bytes,stored_path,stored_size_bytes,title |

## Phase 4 - Row Type Distribution

| table | row_type | rows | source_lanes | consumption_lanes | earliest_event_at | latest_event_at |
| --- | --- | --- | --- | --- | --- | --- |
| x | post | 1359 | x_scraper | timeline | 2020-08-20T18:21:37+00:00 | 2026-06-18T09:10:36+00:00 |
| meetings | meeting | 13 | meeting_bric | meeting_library | 2026-05-04T00:00:00+00:00 | 2026-06-16T00:00:00+00:00 |
| switchboard | task | 101 | switchboard_task_ledger | task_ledger | 2026-03-28T05:40:00+00:00 | 2026-06-08T03:56:00+00:00 |
| agentops | note | 70 | canonical_editor | manager | 2026-05-31T05:26:22+00:00 | 2026-06-20T09:43:48+00:00 |
| maps | map | 169 | pratikr_public_data | map_browser | 2020-11-05T00:00:00+00:00 | 2024-11-28T00:00:00+00:00 |
| charts | chart | 147 | pratikr_public_data | chart_browser | 2019-11-14T18:30:00+00:00 | 2026-06-03T02:03:16+00:00 |
| aichats | chat | 3253 | chatgpt_web,claude_local,claude_web,codex_local | usage_summary | 2023-12-24T18:33:01.274154Z | 2026-06-20T10:15:11.106000Z |
| aichats | message | 139361 | chatgpt_web,claude_local,claude_web,codex_local | usage_summary | 2023-12-24T18:33:01.274154Z | 2026-06-20T16:46:07.441000Z |
| aichats | model_usage | 3257 | chatgpt_web,claude_local,claude_web,codex_local | usage_summary | 2023-12-24T18:33:01.274154Z | 2026-06-20T10:15:11.106000Z |
| aichats | token_receipt | 36038 | claude_local,codex_local | usage_summary | 2025-10-08T12:10:10.789000Z | 2026-06-20T16:46:04.576000Z |
| aichats | tool_call | 87402 | chatgpt_web,claude_local,codex_local | usage_summary | 2023-12-24T18:42:41.665585Z | 2026-06-20T16:46:08.708000Z |
| communications | message | 2 | matrix_element | conversation_browser | 2026-06-18T11:50:06.843000+00:00 | 2026-06-18T13:55:21.769000+00:00 |
| articles | article | 44 | pratikr_public_data | article_browser | 2014-01-01T00:00:00+00:00 | 2026-04-13T00:00:00+00:00 |
| youtube | video | 8 | youtube | video_browser | 2024-05-06T00:00:00+00:00 | 2025-05-26T00:00:00+00:00 |
| media | media | 18 | media_library | media_browser | 2026-06-16T01:13:29.165655+00:00 | 2026-06-19T06:07:50.734526+00:00 |

## Phase 4 - Source Lane Distribution

| table | source_lane_id | rows | row_types |
| --- | --- | --- | --- |
| x | x_scraper | 1359 | post |
| meetings | meeting_bric | 13 | meeting |
| switchboard | switchboard_task_ledger | 101 | task |
| agentops | canonical_editor | 70 | note |
| maps | pratikr_public_data | 169 | map |
| charts | pratikr_public_data | 147 | chart |
| aichats | chatgpt_web | 102616 | chat,message,model_usage,tool_call |
| aichats | claude_local | 37873 | chat,message,model_usage,token_receipt,tool_call |
| aichats | claude_web | 5145 | chat,message,model_usage |
| aichats | codex_local | 123677 | chat,message,model_usage,token_receipt,tool_call |
| communications | matrix_element | 2 | message |
| articles | pratikr_public_data | 44 | article |
| youtube | youtube | 8 | video |
| media | media_library | 18 | media |

## Phase 4 - Consumption Lane Distribution

| table | consumption_lane_id | rows | row_types |
| --- | --- | --- | --- |
| x | timeline | 1359 | post |
| meetings | meeting_library | 13 | meeting |
| switchboard | task_ledger | 101 | task |
| agentops | manager | 70 | note |
| maps | map_browser | 169 | map |
| charts | chart_browser | 147 | chart |
| aichats | usage_summary | 269311 | chat,message,model_usage,token_receipt,tool_call |
| communications | conversation_browser | 2 | message |
| articles | article_browser | 44 | article |
| youtube | video_browser | 8 | video |
| media | media_browser | 18 | media |

## Phase 5 - ID Cleanliness

| table | primary_key | rows | missing_pk | duplicate_pk_groups | missing_palimpsest_id | orphan_rows | missing_row_type | missing_source_lane_id | missing_source_record_id |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| x | x_id | 1359 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| meetings | meeting_id | 13 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| switchboard | switchboard_id | 101 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| agentops | agentops_id | 70 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| maps | map_id | 169 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| charts | chart_id | 147 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| aichats | aichat_id | 269311 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| communications | communication_id | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| articles | article_id | 44 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| youtube | youtube_id | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| notes | note_id | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| media | media_id | 18 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

### Aichats Extra ID Checks

| check | count |
| --- | --- |
| missing aichat_chat_id for message/token/tool/model rows | 0 |
| duplicate aichat_id groups | 0 |
| duplicate weak source-key groups | 4652 |
| duplicate source keys with chat/artifact scope | 0 |

### Aichats Top Source Lane Counts

| source_lane_id | rows |
| --- | --- |
| codex_local | 123677 |
| chatgpt_web | 102616 |
| claude_local | 37873 |
| claude_web | 5145 |

## Phase 6 - Index Audit

| table | index_name | columns/expression | unique? | why needed | likely_keep? |
| --- | --- | --- | --- | --- | --- |
| agentops | agentops_pkey | agentops_id | yes | primary/unique identity enforcement | yes |
| agentops | ix_agentops_content_hash | content_hash | no | content dedupe/integrity lookup | yes |
| agentops | ix_agentops_event_at | event_at | no | time filtering/order | yes |
| agentops | ix_agentops_palimpsest | palimpsest_id | no | parent join lookup | yes |
| agentops | ix_agentops_row_type_lane | row_type, source_lane_id | no | typed-row/source-lane filtering | yes |
| agentops | ix_agentops_source_artifact | source_artifact_id | no | source artifact lookup | yes |
| agentops | ix_agentops_source_event | source_event_id | no | source event lookup | yes |
| agentops | ix_agentops_time | happened_at DESC | no | time filtering/order | yes |
| aichats | aichats_pkey | aichat_id | yes | primary/unique identity enforcement | yes |
| aichats | ix_aichats_chat_type | aichat_chat_id, row_type | no | typed-row/source-lane filtering | yes |
| aichats | ix_aichats_content_hash | content_hash | no | content dedupe/integrity lookup | yes |
| aichats | ix_aichats_event_at | event_at | no | time filtering/order | yes |
| aichats | ix_aichats_model_time | model, event_at | no | time filtering/order | yes |
| aichats | ix_aichats_palimpsest | palimpsest_id | no | parent join lookup | yes |
| aichats | ix_aichats_row_type_lane | row_type, source_lane_id | no | typed-row/source-lane filtering | yes |
| aichats | ix_aichats_source_artifact | source_artifact_id | no | source artifact lookup | yes |
| aichats | ix_aichats_source_event | source_event_id | no | source event lookup | yes |
| aichats | ix_aichats_source_message | source_message_id | no | general lookup/query support | yes |
| aichats | ix_aichats_time | happened_at DESC | no | time filtering/order | yes |
| articles | articles_pkey | article_id | yes | primary/unique identity enforcement | yes |
| articles | ix_articles_content_hash | content_hash | no | content dedupe/integrity lookup | yes |
| articles | ix_articles_event_at | event_at | no | time filtering/order | yes |
| articles | ix_articles_palimpsest | palimpsest_id | no | parent join lookup | yes |
| articles | ix_articles_row_type_lane | row_type, source_lane_id | no | typed-row/source-lane filtering | yes |
| articles | ix_articles_source_artifact | source_artifact_id | no | source artifact lookup | yes |
| articles | ix_articles_source_event | source_event_id | no | source event lookup | yes |
| articles | ix_articles_time | happened_at DESC | no | time filtering/order | yes |
| charts | charts_pkey | chart_id | yes | primary/unique identity enforcement | yes |
| charts | ix_charts_content_hash | content_hash | no | content dedupe/integrity lookup | yes |
| charts | ix_charts_event_at | event_at | no | time filtering/order | yes |
| charts | ix_charts_palimpsest | palimpsest_id | no | parent join lookup | yes |
| charts | ix_charts_row_type_lane | row_type, source_lane_id | no | typed-row/source-lane filtering | yes |
| charts | ix_charts_source_artifact | source_artifact_id | no | source artifact lookup | yes |
| charts | ix_charts_source_event | source_event_id | no | source event lookup | yes |
| charts | ix_charts_time | happened_at DESC | no | time filtering/order | yes |
| communications | communications_pkey | communication_id | yes | primary/unique identity enforcement | yes |
| communications | ix_communications_content_hash | content_hash | no | content dedupe/integrity lookup | yes |
| communications | ix_communications_event_at | event_at | no | time filtering/order | yes |
| communications | ix_communications_palimpsest | palimpsest_id | no | parent join lookup | yes |
| communications | ix_communications_row_type_lane | row_type, source_lane_id | no | typed-row/source-lane filtering | yes |
| communications | ix_communications_source_artifact | source_artifact_id | no | source artifact lookup | yes |
| communications | ix_communications_source_event | source_event_id | no | source event lookup | yes |
| communications | ix_communications_time | happened_at DESC | no | time filtering/order | yes |
| maps | ix_maps_content_hash | content_hash | no | content dedupe/integrity lookup | yes |
| maps | ix_maps_event_at | event_at | no | time filtering/order | yes |
| maps | ix_maps_palimpsest | palimpsest_id | no | parent join lookup | yes |
| maps | ix_maps_row_type_lane | row_type, source_lane_id | no | typed-row/source-lane filtering | yes |
| maps | ix_maps_source_artifact | source_artifact_id | no | source artifact lookup | yes |
| maps | ix_maps_source_event | source_event_id | no | source event lookup | yes |
| maps | ix_maps_time | happened_at DESC | no | time filtering/order | yes |
| maps | maps_pkey | map_id | yes | primary/unique identity enforcement | yes |
| media | ix_media_content_hash | content_hash | no | content dedupe/integrity lookup | yes |
| media | ix_media_event_at | event_at | no | time filtering/order | yes |
| media | ix_media_palimpsest | palimpsest_id | no | parent join lookup | yes |
| media | ix_media_row_type_lane | row_type, source_lane_id | no | typed-row/source-lane filtering | yes |
| media | ix_media_source_artifact | source_artifact_id | no | source artifact lookup | yes |
| media | ix_media_source_event | source_event_id | no | source event lookup | yes |
| media | ix_media_time | happened_at DESC | no | time filtering/order | yes |
| media | media_pkey | media_id | yes | primary/unique identity enforcement | yes |
| meetings | ix_meetings_content_hash | content_hash | no | content dedupe/integrity lookup | yes |
| meetings | ix_meetings_event_at | event_at | no | time filtering/order | yes |
| meetings | ix_meetings_palimpsest | palimpsest_id | no | parent join lookup | yes |
| meetings | ix_meetings_row_type_lane | row_type, source_lane_id | no | typed-row/source-lane filtering | yes |
| meetings | ix_meetings_source_artifact | source_artifact_id | no | source artifact lookup | yes |
| meetings | ix_meetings_source_event | source_event_id | no | source event lookup | yes |
| meetings | ix_meetings_time | happened_at DESC | no | time filtering/order | yes |
| meetings | meetings_pkey | meeting_id | yes | primary/unique identity enforcement | yes |
| notes | ix_notes_content_hash | content_hash | no | content dedupe/integrity lookup | yes |
| notes | ix_notes_event_at | event_at | no | time filtering/order | yes |
| notes | ix_notes_palimpsest | palimpsest_id | no | parent join lookup | yes |
| notes | ix_notes_row_type_lane | row_type, source_lane_id | no | typed-row/source-lane filtering | yes |
| notes | ix_notes_source_artifact | source_artifact_id | no | source artifact lookup | yes |
| notes | ix_notes_source_event | source_event_id | no | source event lookup | yes |
| notes | ix_notes_time | happened_at DESC | no | time filtering/order | yes |
| notes | notes_pkey | note_id | yes | primary/unique identity enforcement | yes |
| palimpsest | ix_palimpsest_category | category, subcategory, kind | no | general lookup/query support | yes |
| palimpsest | ix_palimpsest_feature | feature_key, tool_key, kind | no | general lookup/query support | yes |
| palimpsest | ix_palimpsest_kind_time | kind, happened_at DESC | no | time filtering/order | yes |
| palimpsest | ix_palimpsest_privacy | privacy_level, status | no | general lookup/query support | yes |
| palimpsest | ix_palimpsest_source_lookup | source_system, source_table, source_record_id | no | source identity lookup | yes |
| palimpsest | ix_palimpsest_status_time | status, happened_at DESC | no | time filtering/order | yes |
| palimpsest | palimpsest_pkey | palimpsest_id | yes | primary/unique identity enforcement | yes |
| palimpsest | ux_palimpsest_source | source_system, source_table, source_record_id) WHERE ((source_system <> ''::text) AND (source_record_id <> ''::text) | yes | primary/unique identity enforcement | yes |
| suite_data_registry | ix_suite_data_registry_cardinality | cardinality, parent_link_rule | no | general lookup/query support | yes |
| suite_data_registry | ix_suite_data_registry_child_type | child_table, row_type, status | no | typed-row/source-lane filtering | yes |
| suite_data_registry | ix_suite_data_registry_consumption_lane | consumption_lane_id, status | no | general lookup/query support | yes |
| suite_data_registry | ix_suite_data_registry_source_lane | source_lane_id, source_provider, status | no | typed-row/source-lane filtering | yes |
| suite_data_registry | suite_data_registry_pkey | registry_id | yes | primary/unique identity enforcement | yes |
| suite_data_registry | ux_suite_data_registry_identity | registry_level, child_table, row_type, source_lane_id, consumption_lane_id, id_field_name, id_level | yes | primary/unique identity enforcement | yes |
| switchboard | ix_switchboard_content_hash | content_hash | no | content dedupe/integrity lookup | yes |
| switchboard | ix_switchboard_event_at | event_at | no | time filtering/order | yes |
| switchboard | ix_switchboard_palimpsest | palimpsest_id | no | parent join lookup | yes |
| switchboard | ix_switchboard_row_type_lane | row_type, source_lane_id | no | typed-row/source-lane filtering | yes |
| switchboard | ix_switchboard_source_artifact | source_artifact_id | no | source artifact lookup | yes |
| switchboard | ix_switchboard_source_event | source_event_id | no | source event lookup | yes |
| switchboard | ix_switchboard_time | happened_at DESC | no | time filtering/order | yes |
| switchboard | switchboard_pkey | switchboard_id | yes | primary/unique identity enforcement | yes |
| x | ix_x_content_hash | content_hash | no | content dedupe/integrity lookup | yes |
| x | ix_x_event_at | event_at | no | time filtering/order | yes |
| x | ix_x_palimpsest | palimpsest_id | no | parent join lookup | yes |
| x | ix_x_row_type_lane | row_type, source_lane_id | no | typed-row/source-lane filtering | yes |
| x | ix_x_source_artifact | source_artifact_id | no | source artifact lookup | yes |
| x | ix_x_source_event | source_event_id | no | source event lookup | yes |
| x | ix_x_time | happened_at DESC | no | time filtering/order | yes |
| x | x_pkey | x_id | yes | primary/unique identity enforcement | yes |
| youtube | ix_youtube_content_hash | content_hash | no | content dedupe/integrity lookup | yes |
| youtube | ix_youtube_event_at | event_at | no | time filtering/order | yes |
| youtube | ix_youtube_palimpsest | palimpsest_id | no | parent join lookup | yes |
| youtube | ix_youtube_row_type_lane | row_type, source_lane_id | no | typed-row/source-lane filtering | yes |
| youtube | ix_youtube_source_artifact | source_artifact_id | no | source artifact lookup | yes |
| youtube | ix_youtube_source_event | source_event_id | no | source event lookup | yes |
| youtube | ix_youtube_time | happened_at DESC | no | time filtering/order | yes |
| youtube | youtube_pkey | youtube_id | yes | primary/unique identity enforcement | yes |

## Phase 7 - Registry Levels

| registry_level | rows |
| --- | --- |
| cardinality | 12 |
| consumption_lane | 37 |
| id_rule | 20 |
| index_rule | 12 |
| privacy_rule | 12 |
| row_type | 73 |
| source_lane | 30 |
| table | 12 |

## Phase 7 - Registry Rows

| registry_id | registry_level | child_table | row_type | source_lane_id | consumption_lane_id | id_prefix | cardinality | parent_link_rule | row_scope | status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| reg_26cab1ef7b167d16d866f3e0c43096a1 | cardinality | agentops |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_c17226f326db5d4fe5df8f03c512d6a2 | cardinality | aichats |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_2ad192a01c07f85ef079690e380e24fe | cardinality | articles |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_e7f8157bd0d9f7b03dc8b11be276a5b2 | cardinality | charts |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_0501f2aa6449283513b329f6a3874bb7 | cardinality | communications |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_8b053b312d06bd3b05bf5adf00513ff4 | cardinality | maps |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_0dcacc4d10258298c39858404c015907 | cardinality | media |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_9aca7ca934d4f6c4aad812d873782170 | cardinality | meetings |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_6d4b2c013536ae2b44992fdbc95ead13 | cardinality | notes |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_21eea5aee2b834d65f634870c8cc2d33 | cardinality | switchboard |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_5576eb3ab378f7ac7c128c13595c3e61 | cardinality | x |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_e2a43afe82f9bd8b39235f352c527804 | cardinality | youtube |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_21ed9d62d158c2b657aed620c67c8366 | consumption_lane | agentops |  |  | audit |  |  |  |  | active |
| reg_fcaa825cf52d89b96c4b3f35fa7d66f5 | consumption_lane | agentops |  |  | evidence |  |  |  |  | active |
| reg_2533d841b4e0a69960928c8c1d624ccb | consumption_lane | agentops |  |  | manager |  |  |  |  | active |
| reg_6635f008966a78f82c2ff749f9d12a25 | consumption_lane | aichats |  |  | activity_heatmap |  |  |  |  | active |
| reg_6e15d363d82cfc3264e3891962fafea9 | consumption_lane | aichats |  |  | chat_browser |  |  |  |  | active |
| reg_33dc1ac45c655cddb4f160666c4a1e16 | consumption_lane | aichats |  |  | message_browser |  |  |  |  | active |
| reg_4be2f48c897837750a7dff6ea14926b3 | consumption_lane | aichats |  |  | model_usage |  |  |  |  | active |
| reg_845b067d0013576e4601ff5bb6e033a9 | consumption_lane | aichats |  |  | palimpsest_timeline |  |  |  |  | active |
| reg_2701146fd13a219a3273c962ab5ee036 | consumption_lane | aichats |  |  | token_receipts |  |  |  |  | active |
| reg_aa20103007e4359c997b34fe6b97250f | consumption_lane | aichats |  |  | tool_usage |  |  |  |  | active |
| reg_98f5175abeb0db3364ab5c3432eb274d | consumption_lane | aichats |  |  | usage_summary |  |  |  |  | active |
| reg_1eb107478b582aef11f9eed7e3489d83 | consumption_lane | articles |  |  | article_browser |  |  |  |  | active |
| reg_40c4ad2a446decdf6dda6841c84f5d8f | consumption_lane | articles |  |  | search |  |  |  |  | active |
| reg_a3865d4f74802a6a4f4e2d0619a7c11e | consumption_lane | charts |  |  | chart_browser |  |  |  |  | active |
| reg_4823629d82db3a59b84b9372ee9788fd | consumption_lane | charts |  |  | search |  |  |  |  | active |
| reg_cdcd1a354922f53b9f2419318d01741b | consumption_lane | communications |  |  | conversation_browser |  |  |  |  | active |
| reg_191a5fe22a0a3ab3429a26c6861e38b7 | consumption_lane | communications |  |  | search |  |  |  |  | active |
| reg_03b66a37fc650b933ca65ba376755353 | consumption_lane | maps |  |  | map_browser |  |  |  |  | active |
| reg_76ffaf944b619f4b543f1bede20c2664 | consumption_lane | maps |  |  | search |  |  |  |  | active |
| reg_c0b7faa6fa6b85258e96d36ec7334e5d | consumption_lane | media |  |  | file_view |  |  |  |  | active |
| reg_ed589f389892a5b3284e2243c1916c01 | consumption_lane | media |  |  | media_browser |  |  |  |  | active |
| reg_5f5990c74860e4e63644a41aa81fdf55 | consumption_lane | meetings |  |  | meeting_library |  |  |  |  | active |
| reg_9fe384cd5687d2db6d2cab02502e0473 | consumption_lane | meetings |  |  | search |  |  |  |  | active |
| reg_4819876471aae7c9fb67e7278b82a9b1 | consumption_lane | meetings |  |  | status |  |  |  |  | active |
| reg_ef0b6e14e0caa8ae80899aeb49e8190d | consumption_lane | meetings |  |  | transcript_viewer |  |  |  |  | active |
| reg_fcc2aa9b040d8f309a2b578c7ec28ac9 | consumption_lane | notes |  |  | note_browser |  |  |  |  | active |
| reg_253a675d58b2fa1049e34a923f29d8b7 | consumption_lane | notes |  |  | ocr_search |  |  |  |  | active |
| reg_6b18ccfcc9d7ce03235c29a5a6e2d10c | consumption_lane | switchboard |  |  | branch_view |  |  |  |  | active |
| reg_40530a033e1ac5cb073f6b73ab70612f | consumption_lane | switchboard |  |  | status |  |  |  |  | active |
| reg_e1770267b2417aa6c990a48f22434cc2 | consumption_lane | switchboard |  |  | task_ledger |  |  |  |  | active |
| reg_558ff2ca473cb71e222853c4a5bc58cd | consumption_lane | x |  |  | media_viewer |  |  |  |  | active |
| reg_22f668ac9b757d4bde923eed77f49716 | consumption_lane | x |  |  | newspaper |  |  |  |  | active |
| reg_924976c079f563d84bcfabd589f444c8 | consumption_lane | x |  |  | post_browser |  |  |  |  | active |
| reg_cb966189948b510e5e4d6f4391029d88 | consumption_lane | x |  |  | search |  |  |  |  | active |
| reg_5a015d51ff0c11100c281a0ddc862a31 | consumption_lane | x |  |  | timeline |  |  |  |  | active |
| reg_ac04aba48608ec4c568af2ee626e19f4 | consumption_lane | youtube |  |  | search |  |  |  |  | active |
| reg_67f6a071d0942c3e4e25cf1663e11ed5 | consumption_lane | youtube |  |  | video_browser |  |  |  |  | active |
| reg_203ca5273d308caff1592d5b6e9a7e31 | id_rule | agentops |  |  |  | agentops_ |  |  |  | active |
| reg_acc0c2047a59bd62a9009aec51e471e1 | id_rule | aichats |  |  |  | aichats_ |  |  |  | active |
| reg_38c11b46b21f3628b6a25d5d6b6865be | id_rule | aichats | artifact |  |  | aichat_art_ |  |  |  | active |
| reg_e33b004a6c327ba6074de9b23c2b51d1 | id_rule | aichats | chat |  |  | aichat_chat_ |  |  |  | active |
| reg_0d27541fd38494d76a7a0cd2c99ac09f | id_rule | aichats | message |  |  | aichat_msg_ |  |  |  | active |
| reg_eb6de834af789512498a1767faa09d63 | id_rule | aichats | model_usage |  |  | aichat_model_ |  |  |  | active |
| reg_9f042fcafff9edbf25a545a10ac0c0f2 | id_rule | aichats | source |  |  | aichat_src_ |  |  |  | active |
| reg_0c9661bb7ea0c6386f067e0b41da017d | id_rule | aichats | sync_run |  |  | aichat_run_ |  |  |  | active |
| reg_e061f1c39fdb26401b8f2b5d448cd3c9 | id_rule | aichats | token_receipt |  |  | aichat_tok_ |  |  |  | active |
| reg_d15ad5ec872cb2c61697cbfd4035a451 | id_rule | aichats | tool_call |  |  | aichat_tool_ |  |  |  | active |
| reg_93b438908a5bc7867701115ea9e73dad | id_rule | articles |  |  |  | articles_ |  |  |  | active |
| reg_eac0e286b911309d8d5892b8c3e3adff | id_rule | charts |  |  |  | charts_ |  |  |  | active |
| reg_72c99aee7bb3f110c55717c853d23392 | id_rule | communications |  |  |  | communications_ |  |  |  | active |
| reg_f3a895f9fccbe86668ca9971573ca302 | id_rule | maps |  |  |  | maps_ |  |  |  | active |
| reg_abc0a869ecd4ea05a7d1f8691ae1bdfc | id_rule | media |  |  |  | media_ |  |  |  | active |
| reg_104d708a1573e1248f693c2b1175799d | id_rule | meetings |  |  |  | meetings_ |  |  |  | active |
| reg_e7811de46bf6278bf8365138c9c3d146 | id_rule | notes |  |  |  | notes_ |  |  |  | active |
| reg_3597a6d9b2f46cc6ffab8e3815aeee73 | id_rule | switchboard |  |  |  | switchboard_ |  |  |  | active |
| reg_afcfc64a493b519237782558d383a8bb | id_rule | x |  |  |  | x_ |  |  |  | active |
| reg_974e3a9782e8e5d8aa797c95ae1f3553 | id_rule | youtube |  |  |  | youtube_ |  |  |  | active |
| reg_2bc61fd1299bb9904a5e62b732a8bce2 | index_rule | agentops |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique |  | active |
| reg_a5b7d4620256c857e2813880882102db | index_rule | aichats |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique |  | active |
| reg_9c86c6b35f6c3302eebaea556ad534cd | index_rule | articles |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique |  | active |
| reg_30c22c2c164f6ed684bc3397c0d372b8 | index_rule | charts |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique |  | active |
| reg_50b9cf79bc61fd4070c496c0fcad9af4 | index_rule | communications |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique |  | active |
| reg_f11715753a43d15c9943e4d78fd3bca0 | index_rule | maps |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique |  | active |
| reg_3212dc90ff5d8dee8363e098261ef9cb | index_rule | media |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique |  | active |
| reg_b15cce4b3b5f0f1f1df678236bee6f04 | index_rule | meetings |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique |  | active |
| reg_dd461ffbfac0fdb4c3a9dcdcb001eb7a | index_rule | notes |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique |  | active |
| reg_a1c99856dc836513af68159bd81e66b7 | index_rule | switchboard |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique |  | active |
| reg_74851b1a347402a3defd870d4929186c | index_rule | x |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique |  | active |
| reg_72ca093705eb59346aa5bc4f3c0b7754 | index_rule | youtube |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique |  | active |
| reg_f29f27d43a48087f5a10681452c4b2c7 | privacy_rule | agentops |  |  |  |  |  |  |  | active |
| reg_479b58bb08e14613dbae65db43e43c50 | privacy_rule | aichats |  |  |  |  |  |  |  | active |
| reg_b0810c7b5e0c0d0a5303e3c2589a930b | privacy_rule | articles |  |  |  |  |  |  |  | active |
| reg_a816cfdc7650208bbfe5fcdc4e96ca4a | privacy_rule | charts |  |  |  |  |  |  |  | active |
| reg_b1705ceb55b6f5a8f0544c514aa3fc6f | privacy_rule | communications |  |  |  |  |  |  |  | active |
| reg_e5d5fa5b975718262f20ca60cfa50799 | privacy_rule | maps |  |  |  |  |  |  |  | active |
| reg_cb6d2868febafb49b14cffae91aec301 | privacy_rule | media |  |  |  |  |  |  |  | active |
| reg_08b00fdee04c5487566f270dfc2774bf | privacy_rule | meetings |  |  |  |  |  |  |  | active |
| reg_c1a7cd629135777a16ef12858a9dbd47 | privacy_rule | notes |  |  |  |  |  |  |  | active |
| reg_6c6c49b9764566720988b75e063019cd | privacy_rule | switchboard |  |  |  |  |  |  |  | active |
| reg_005e39d70a15752d6b9fc851372aa838 | privacy_rule | x |  |  |  |  |  |  |  | active |
| reg_e8978de11b1bab5225a05b490c0e8e9f | privacy_rule | youtube |  |  |  |  |  |  |  | active |
| reg_cd30e8dbac228adc313e38d18d148964 | row_type | agentops | approval |  |  |  | one_to_many | palimpsest_parent_required | approval | active |
| reg_5aa4eedd76ae3598ebc6a9b73c1ee8fe | row_type | agentops | decision |  |  |  | one_to_many | palimpsest_parent_required | decision | active |
| reg_4bb5e8a0f5e117bd596232b6091f7e57 | row_type | agentops | evidence |  |  |  | one_to_many | palimpsest_parent_required | evidence | active |
| reg_ca6747502f598394bbffb2f039f2e4f7 | row_type | agentops | instruction |  |  |  | one_to_many | palimpsest_parent_required | instruction | active |
| reg_7c8d1717a94387ce10bf5b32f9719345 | row_type | agentops | mistake |  |  |  | one_to_many | palimpsest_parent_required | mistake | active |
| reg_cc3a476eaaf71337793eb4cfbdf88429 | row_type | agentops | note |  |  |  | one_to_many | palimpsest_parent_required | note | active |
| reg_18d2a1ce9e5a8f663708008d67559c34 | row_type | agentops | research |  |  |  | one_to_many | palimpsest_parent_required | research | active |
| reg_49d5d73fab31bbf904490e73db4a330c | row_type | agentops | timestamp |  |  |  | one_to_many | palimpsest_parent_required | timestamp | active |
| reg_3bdbb888baa54257be39473fbf4121ba | row_type | aichats | artifact |  |  |  | one_to_many | links_to_chat | artifact | active |
| reg_32043b2493bdc70670f6c5600c3b5b24 | row_type | aichats | chat |  |  |  | one_to_many | palimpsest_parent_required | chat | active |
| reg_9c45d115f9aeeccf0c6609f11451c947 | row_type | aichats | message |  |  |  | one_to_many | links_to_chat | message | active |
| reg_1b5095d8a21f0899e574708684bd7b5c | row_type | aichats | model_usage |  |  |  | one_to_many | links_to_chat | model_usage | active |
| reg_0673ee8915b30a43686ce7963adcbd0c | row_type | aichats | source |  |  |  | one_to_many | links_to_chat | source | active |
| reg_610f777bcbcf1b67b6f98f65b30cabf2 | row_type | aichats | sync_run |  |  |  | one_to_many | links_to_chat | sync_run | active |
| reg_e36eaea5a6cc1358b8aaf020d2c8e04f | row_type | aichats | token_receipt |  |  |  | one_to_many | links_to_chat | token_receipt | active |
| reg_bc4972de0b33adbba202a0d98fcffd72 | row_type | aichats | tool_call |  |  |  | one_to_many | links_to_chat | tool_call | active |
| reg_9138bded7780767de00d8b863e1c5cf5 | row_type | articles | annotation |  |  |  | one_to_many | palimpsest_parent_required | annotation | active |
| reg_04e32403061876790f15b33aaaced101 | row_type | articles | article |  |  |  | one_to_many | palimpsest_parent_required | article | active |
| reg_9b177e8b23d1bfdc341655959be2e85f | row_type | articles | section |  |  |  | one_to_many | palimpsest_parent_required | section | active |
| reg_53dc4941a833be23a8aa4bab77027d28 | row_type | articles | source_artifact |  |  |  | one_to_many | palimpsest_parent_required | source_artifact | active |
| reg_cd27c9b0a5d6c71f8e87c1302eb0bb92 | row_type | charts | annotation |  |  |  | one_to_many | palimpsest_parent_required | annotation | active |
| reg_2930245127f201c2a57c9d4823785a8e | row_type | charts | chart |  |  |  | one_to_many | palimpsest_parent_required | chart | active |
| reg_c11104d6fe46665acd3865959640c316 | row_type | charts | datapoint |  |  |  | one_to_many | palimpsest_parent_required | datapoint | active |
| reg_420f757d9548acb428c45206f2cc4f84 | row_type | charts | source_artifact |  |  |  | one_to_many | palimpsest_parent_required | source_artifact | active |
| reg_e030f349a3da619fc4752eedb5b9817a | row_type | communications | conversation |  |  |  | one_to_many | palimpsest_parent_required | conversation | active |
| reg_a0796b710efb9f07a69bbf8e958c2af6 | row_type | communications | event |  |  |  | one_to_many | palimpsest_parent_required | event | active |
| reg_75c337136f33e76f0d2799d7b5da762e | row_type | communications | media_ref |  |  |  | one_to_many | palimpsest_parent_required | media_ref | active |
| reg_e06e64ef54348ed779a21aeff848ba0e | row_type | communications | message |  |  |  | one_to_many | palimpsest_parent_required | message | active |
| reg_48df9bc0c57f94f6d8e67690ae856418 | row_type | communications | room |  |  |  | one_to_many | palimpsest_parent_required | room | active |
| reg_2a5723756857198fea7372bc3b6ef288 | row_type | communications | sender |  |  |  | one_to_many | palimpsest_parent_required | sender | active |
| reg_3933b35b6203438c8937af6a99eb701a | row_type | communications | source |  |  |  | one_to_many | palimpsest_parent_required | source | active |
| reg_212df2138803b12a5ca7bb7ca2366714 | row_type | communications | sync_run |  |  |  | one_to_many | palimpsest_parent_required | sync_run | active |
| reg_ec1abe762d52a59b21b36df458f8b468 | row_type | maps | annotation |  |  |  | one_to_many | palimpsest_parent_required | annotation | active |
| reg_c1cfb8389e9a4c1e428c6a2da631a865 | row_type | maps | map |  |  |  | one_to_many | palimpsest_parent_required | map | active |
| reg_d45f77ba1dd8b6081261b43c72dc2358 | row_type | maps | marker |  |  |  | one_to_many | palimpsest_parent_required | marker | active |
| reg_8cdf3a319bfa2977ffac74e9dd460363 | row_type | maps | region |  |  |  | one_to_many | palimpsest_parent_required | region | active |
| reg_3bb3894b39fc0d6fa0ec502a81800f4b | row_type | maps | source_artifact |  |  |  | one_to_many | palimpsest_parent_required | source_artifact | active |
| reg_c9d54e99639bf89002fbdbe0c485b270 | row_type | media | compression_event |  |  |  | one_to_many | palimpsest_parent_required | compression_event | active |
| reg_8b7e9a97a4f73426015f9497edf16e70 | row_type | media | derivative |  |  |  | one_to_many | palimpsest_parent_required | derivative | active |
| reg_9710e9aa0d9729d1b10075f4889b3908 | row_type | media | media |  |  |  | one_to_many | palimpsest_parent_required | media | active |
| reg_41f29cae55c23edcf2c394038a34121c | row_type | media | source_artifact |  |  |  | one_to_many | palimpsest_parent_required | source_artifact | active |
| reg_7f4a76fbc39f8c05941962e32a51d74b | row_type | meetings | action_item |  |  |  | one_to_many | palimpsest_parent_required | action_item | active |
| reg_851de8d007022e907c992e0156687bf4 | row_type | meetings | media_artifact |  |  |  | one_to_many | palimpsest_parent_required | media_artifact | active |
| reg_eac30e68eb1c3051c1262cc111418bda | row_type | meetings | meeting |  |  |  | one_to_many | palimpsest_parent_required | meeting | active |
| reg_8505248a5da11e30b40b8891937e20c2 | row_type | meetings | source |  |  |  | one_to_many | palimpsest_parent_required | source | active |
| reg_93575fde339e0ad4d2b7c47ec100d6ce | row_type | meetings | speaker |  |  |  | one_to_many | palimpsest_parent_required | speaker | active |
| reg_32fb54c732d842d7ae07d4038e6d4bd8 | row_type | meetings | summary |  |  |  | one_to_many | palimpsest_parent_required | summary | active |
| reg_04052d203c1478419d40bd662a331783 | row_type | meetings | sync_run |  |  |  | one_to_many | palimpsest_parent_required | sync_run | active |
| reg_23848319d5b49ed1c4dc12ec41e5e7f4 | row_type | meetings | transcript_segment |  |  |  | one_to_many | palimpsest_parent_required | transcript_segment | active |
| reg_ed081449a58805ab8ce6d579dd59a4d4 | row_type | notes | image |  |  |  | one_to_many | palimpsest_parent_required | image | active |
| reg_a027fd629a6974277233881b77bfab0e | row_type | notes | note |  |  |  | one_to_many | palimpsest_parent_required | note | active |
| reg_7e0d7ab9d3dbf985d198272d37fe3a83 | row_type | notes | ocr_text |  |  |  | one_to_many | palimpsest_parent_required | ocr_text | active |
| reg_f42601aa47ac05208b6996e57939839a | row_type | notes | source_artifact |  |  |  | one_to_many | palimpsest_parent_required | source_artifact | active |
| reg_bc44f0e3533f594b5f3a7b23e7f442e0 | row_type | switchboard | agent_assignment |  |  |  | one_to_many | palimpsest_parent_required | agent_assignment | active |
| reg_5f186ccdb423204309260b1fa2653db2 | row_type | switchboard | branch |  |  |  | one_to_many | palimpsest_parent_required | branch | active |
| reg_3432bae2e99afbb3ad4fbd66326cab07 | row_type | switchboard | commit |  |  |  | one_to_many | palimpsest_parent_required | commit | active |
| reg_57aff7c650a588818c96e18bdd2c27b7 | row_type | switchboard | project |  |  |  | one_to_many | palimpsest_parent_required | project | active |
| reg_81d00a69a95bf6fd05a1a6832965c8b0 | row_type | switchboard | pull_bundle |  |  |  | one_to_many | palimpsest_parent_required | pull_bundle | active |
| reg_4f72f19e99fb0df744e75910c39dc842 | row_type | switchboard | service |  |  |  | one_to_many | palimpsest_parent_required | service | active |
| reg_8db8708cf33067845cf073c1dde1ab01 | row_type | switchboard | status_event |  |  |  | one_to_many | palimpsest_parent_required | status_event | active |
| reg_6ebe0655ade951978324fda2d38f9f1c | row_type | switchboard | task |  |  |  | one_to_many | palimpsest_parent_required | task | active |
| reg_37a5958122232bfc3e5ae500840411f6 | row_type | x | author |  |  |  | one_to_many | palimpsest_parent_required | author | active |
| reg_01cb31be38c1af1c751b45b04e4f4c92 | row_type | x | comment |  |  |  | one_to_many | palimpsest_parent_required | comment | active |
| reg_46e5b22be3494f41dc10eb420f0f062b | row_type | x | media_ref |  |  |  | one_to_many | palimpsest_parent_required | media_ref | active |
| reg_aa8a7f66e56b1e94b9257628f0af3164 | row_type | x | metric |  |  |  | one_to_many | palimpsest_parent_required | metric | active |
| reg_16c67c1ea43a5b4f9cd7aab28fcb20a0 | row_type | x | post |  |  |  | one_to_many | palimpsest_parent_required | post | active |
| reg_6582654feef5b8194bd938beeed14a77 | row_type | x | screenshot |  |  |  | one_to_many | palimpsest_parent_required | screenshot | active |
| reg_439319608ae1fb9b50ac3f8a1172399c | row_type | x | source |  |  |  | one_to_many | palimpsest_parent_required | source | active |
| reg_c6ee791e219ad409949c6deecc917796 | row_type | x | sync_run |  |  |  | one_to_many | palimpsest_parent_required | sync_run | active |
| reg_8d45c0a4a700e4abf13ac1cf81380208 | row_type | youtube | channel |  |  |  | one_to_many | palimpsest_parent_required | channel | active |
| reg_cac774ace2386393b183bf8c561480f4 | row_type | youtube | source_artifact |  |  |  | one_to_many | palimpsest_parent_required | source_artifact | active |
| reg_47c509c419cfa7fff8933aacc6253945 | row_type | youtube | transcript_segment |  |  |  | one_to_many | palimpsest_parent_required | transcript_segment | active |
| reg_a71f38af0b4085419cf0c918c2591206 | row_type | youtube | video |  |  |  | one_to_many | palimpsest_parent_required | video | active |
| reg_bfee82dc232d6f4b7ff26ce076ee8424 | source_lane | agentops |  | canonical_editor |  |  |  |  |  | active |
| reg_1aaa64021624c425a9ad0637e258b1f9 | source_lane | agentops |  | plans |  |  |  |  |  | active |
| reg_b0860d394d8d798c53a25cfd8b4e208b | source_lane | agentops |  | reports |  |  |  |  |  | active |
| reg_8d694b929d87ddebf5f531656e1f04c6 | source_lane | aichats |  | chatgpt_web |  |  |  |  |  | active |
| reg_2c0defc3b9f89ccc3b96005722cafef4 | source_lane | aichats |  | claude_local |  |  |  |  |  | active |
| reg_ccdf1ad6e31b0b68990ae57a68bf638b | source_lane | aichats |  | claude_web |  |  |  |  |  | active |
| reg_9063c5b3abe345eb08e09bc93fb784c7 | source_lane | aichats |  | codex_local |  |  |  |  |  | active |
| reg_8c3e084c33f73c5eafe6ef98f87b3b56 | source_lane | articles |  | articles_ts |  |  |  |  |  | active |
| reg_652f9faffcdb0d40f1f6d088ef747647 | source_lane | articles |  | pratikr_public_data |  |  |  |  |  | active |
| reg_6454fc611ef337e807a4854ad6657644 | source_lane | charts |  | chart_assets |  |  |  |  |  | active |
| reg_3d4c2ce2e328acdc9a4978443f6d24f5 | source_lane | charts |  | pratikr_public_data |  |  |  |  |  | active |
| reg_33fba66e328e9b1469974c1a6cc5a66e | source_lane | communications |  | matrix_element |  |  |  |  |  | active |
| reg_85abcc90f53cb4efb251bd88998fedb6 | source_lane | communications |  | media_refs |  |  |  |  |  | active |
| reg_b3be7265c62820db94014a9d11ba73d5 | source_lane | maps |  | map_assets |  |  |  |  |  | active |
| reg_9914366e078392e25722a67a796b9875 | source_lane | maps |  | pratikr_public_data |  |  |  |  |  | active |
| reg_d97548731d1f5942d4a6c5cc0240cf77 | source_lane | media |  | media_compressor |  |  |  |  |  | active |
| reg_9ce4e2d0985c1d489d4ddada7997410e | source_lane | media |  | media_library |  |  |  |  |  | active |
| reg_71a577cdad7e8a9b444b2f0cc8391fbe | source_lane | meetings |  | meeting_bric |  |  |  |  |  | active |
| reg_8bafdaf0af6323ccedef06a046e5dc7f | source_lane | meetings |  | screen_recordings |  |  |  |  |  | active |
| reg_a8edddb1dd75ae027223911f8bb31cd6 | source_lane | meetings |  | transcripts |  |  |  |  |  | active |
| reg_c4b821972b70321607d1fba4954b7c47 | source_lane | notes |  | image_scan |  |  |  |  |  | active |
| reg_d95be7fb624415e1199a8d58f9761cf2 | source_lane | notes |  | notes_ocr |  |  |  |  |  | active |
| reg_c1d9a81897ebfe8876df5ba6decd97ac | source_lane | switchboard |  | actions |  |  |  |  |  | active |
| reg_ad69cd4f59f16d0e0a744fe54aaefb62 | source_lane | switchboard |  | git |  |  |  |  |  | active |
| reg_2e53d6a034b92ae94048a6a42139a20a | source_lane | switchboard |  | switchboard_task_ledger |  |  |  |  |  | active |
| reg_bd03c42d0ae410c54ef4c338458463e7 | source_lane | x |  | screenshot_store |  |  |  |  |  | active |
| reg_7290c4311e400a98f7e1507fb293e6f4 | source_lane | x |  | twit_db |  |  |  |  |  | active |
| reg_319ac846540b3514ba771e6998626bfd | source_lane | x |  | x_scraper |  |  |  |  |  | active |
| reg_e9e7719542e12294a85ff072561ea4cd | source_lane | youtube |  | public_data |  |  |  |  |  | active |
| reg_43a38e22568cb0be93a1c27497a5924a | source_lane | youtube |  | youtube |  |  |  |  |  | active |
| reg_a99cb7051475b3b7fde7ab0aeeac017a | table | agentops |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_53307febae588c86434e5d88292e5cb4 | table | aichats |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_fcc77eb9158d2db7bc3b80e915e64c8c | table | articles |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_594957d4f48bb309c2b0f228b66571ba | table | charts |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_79a0ea85f66f249720c59f72bcd1155d | table | communications |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_c065af522e44156c5626df0cead48230 | table | maps |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_aec499529cdf99b6107e42402322d492 | table | media |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_75d4e578938b0eb1fed9c219031c46aa | table | meetings |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_627bbb6a09cbb89d5542cc65251ecc33 | table | notes |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_c2c2cd5e5eacd709f395aab9f5e504e5 | table | switchboard |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_b388a960f1bf07ac02d46e630c28c59c | table | x |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |
| reg_3e47ff8b9fd9d7e78d4ef0f67f7ec541 | table | youtube |  |  |  |  | one_to_many | palimpsest_id indexed_not_unique | typed_child_rows | active |

## Phase 7 - Registry/Live Match Audit

| child_table | row types registered not present | row types present not registered | source lanes registered not present | source lanes present not registered | consumption lanes registered not present | consumption lanes present not registered |
| --- | --- | --- | --- | --- | --- | --- |
| x | author,comment,media_ref,metric,screenshot,source,sync_run |  | screenshot_store,twit_db |  | media_viewer,newspaper,post_browser,search |  |
| meetings | action_item,media_artifact,source,speaker,summary,sync_run,transcript_segment |  | screen_recordings,transcripts |  | search,status,transcript_viewer |  |
| switchboard | agent_assignment,branch,commit,project,pull_bundle,service,status_event |  | actions,git |  | branch_view,status |  |
| agentops | approval,decision,evidence,instruction,mistake,research,timestamp |  | plans,reports |  | audit,evidence |  |
| maps | annotation,marker,region,source_artifact |  | map_assets |  | search |  |
| charts | annotation,datapoint,source_artifact |  | chart_assets |  | search |  |
| aichats | artifact,source,sync_run |  |  |  | activity_heatmap,chat_browser,message_browser,model_usage,palimpsest_timeline,token_receipts,tool_usage |  |
| communications | conversation,event,media_ref,room,sender,source,sync_run |  | media_refs |  | search |  |
| articles | annotation,section,source_artifact |  | articles_ts |  | search |  |
| youtube | channel,source_artifact,transcript_segment |  | public_data |  | search |  |
| notes | image,note,ocr_text,source_artifact |  | image_scan,notes_ocr |  | note_browser,ocr_search |  |
| media | compression_event,derivative,source_artifact |  | media_compressor |  | file_view |  |

## Phase 8 - Bloat Verdict

| Area | Verdict | Evidence | Recommendation |
| --- | --- | --- | --- |
| total column count 522 | large but explainable | 187 columns added to make 11 child tables typed-ready plus indexes/registry | monitor |
| common typed columns across all children | structured bloat | same source/lane/timing/status contract on every child table | keep_now |
| aichats typed rows | justified | 269311 rows with message/token/tool/model structure and zero duplicate aichat_id groups | keep_now |
| other 11 typed-ready columns | sparse by design | ready_not_synced rows keep current data but expose future rails | monitor |
| registry table usefulness | useful | 208 rows covering table,row_type,source_lane,consumption_lane,id,index,privacy,cardinality | keep_now |
| indexes | heavy but aligned | all 12 have parent and typed lookup indexes | monitor |
| sparse columns | expected risk | x.source_artifact_path 100.00%; x.source_artifact_sha256 100.00%; x.source_artifact_size_bytes 100.00%; x.source_artifact_mtime 100.00%; x.error_summary 100.00%; meetings.source_artifact_sha256 100.00%; meetings.source_artifact_size_bytes 100.00%; meetings.source_artifact_mtime 100.00%; meetings.error_summary 100.00%; switchboard.source_artifact_sha256 100.00%; switchboard.source_artifact_size_bytes 100.00%; switchboard.source_artifact_mtime 100.00%; switchboard.error_summary 100.00%; agentops.source_artifact_sha256 100.00%; agentops.source_artifact_size_bytes 100.00%; agentops.source_artifact_mtime 100.00%; agentops.error_summary 100.00%; maps.source_artifact_sha256 100.00%; maps.source_artifact_size_bytes 100.00%; maps.source_artifact_mtime 100.00% | needs_manual_review |
| duplicate semantic fields | some duplication | source_path/happened_at overlap with source_artifact_path/event_at by design | trim_later |
| query readiness | good | all API data-table reads and status/search endpoints returned HTTP 200 JSON on temp port | keep_now |
| dashboard readiness | good for schema, incomplete for non-AI detailed data | all children lane-aware; only aichats detailed-synced | monitor |

## Notes

- 522 columns are accepted for this task as structured typed-readiness bloat, not as an elegant final column shape.

- Sparse future-contract columns are intentionally marked monitor/trim_later or needs_manual_review; no column trimming is approved in this task.

- pg_stat_statements and pg_stat_statements_info are Postgres extension observability objects, not Suite product tables, and are excluded from the 14 product-table count.

- No raw message, prompt, response, transcript, or private text bodies are printed in this report.

- The audit did not rerun migrations or AI chat sync.

- Recommendations are inspection labels only; no trimming is proposed for this commit.
