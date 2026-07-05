# Productivity — pull boundaries and data flow

Generated live at 2026-07-05T10:13:56Z. Each source lane is a distinct PULL boundary
(its own auth, rate limits, and failure modes). One-button automations fan out across
every lane in the group at once.

```mermaid
flowchart LR
  L_switchboard_task_ledger(["pull: switchboard_task_ledger"]) --> T_switchboard
  T_switchboard["switchboard<br/>195 child rows — 70% done"]
  T_switchboard -->|1:1| FATHER
  L_agent_timestamps(["pull: agent_timestamps"]) --> T_agentops
  L_agentops_md(["pull: agentops_md"]) --> T_agentops
  L_canonical_editor(["pull: canonical_editor"]) --> T_agentops
  L_insultbench_md(["pull: insultbench_md"]) --> T_agentops
  L_mistakes_md(["pull: mistakes_md"]) --> T_agentops
  L_research_md(["pull: research_md"]) --> T_agentops
  L_talk_to_agent(["pull: talk_to_agent"]) --> T_agentops
  L_talk_to_chrome(["pull: talk_to_chrome"]) --> T_agentops
  T_agentops["agentops<br/>252 child rows — 70% done"]
  T_agentops -->|many→1 1.38x| FATHER
  NOLANE_notes(["no source lane yet"]) --> T_notes
  T_notes["notes<br/>0 child rows — 0% done"]
  T_notes -->|empty| FATHER
  L_matrix_element(["pull: matrix_element"]) --> T_communications
  T_communications["communications<br/>100 child rows — 70% done"]
  T_communications -->|1:1| FATHER
  L_gmail_api(["pull: gmail_api"]) --> T_gmail
  T_gmail["gmail<br/>6,469 child rows — 70% done"]
  T_gmail -->|1:1| FATHER
  L_calendar_api(["pull: calendar_api"]) --> T_google
  L_drive_api(["pull: drive_api"]) --> T_google
  L_gmail_api(["pull: gmail_api"]) --> T_google
  L_google_oauth_inventory(["pull: google_oauth_inventory"]) --> T_google
  L_people_api(["pull: people_api"]) --> T_google
  L_profile_api(["pull: profile_api"]) --> T_google
  L_tasks_api(["pull: tasks_api"]) --> T_google
  L_youtube_api(["pull: youtube_api"]) --> T_google
  T_google["google<br/>11 child rows — 70% done"]
  T_google -->|1:1| FATHER
  FATHER[("palimpsest father")]
```

| Table | Row types (live) | Source lanes (registry-backed) |
| --- | --- | --- |
| switchboard | task 195 | switchboard_task_ledger |
| agentops | canonical_log 172, note 70, agent_ops_proof_metadata 5, agent_ops_file_metadata 4, agent_timestamp_ref 1 | agent_timestamps, agentops_md, canonical_editor, insultbench_md, mistakes_md, research_md, talk_to_agent, talk_to_chrome |
| notes | — | — |
| communications | message 100 | matrix_element |
| gmail | message 6,469 | gmail_api |
| google | service_item 10, sync_run 1 | calendar_api, drive_api, gmail_api, google_oauth_inventory, people_api, profile_api, tasks_api, youtube_api |
