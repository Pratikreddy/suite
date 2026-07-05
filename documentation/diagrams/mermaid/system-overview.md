# Suite data architecture — system overview

Generated from the LIVE database at 2026-07-05T10:13:56Z by `backend/tools/suite_diagram_export.py`.
Completion scores are computed (ingestion 40% + father projection 30% + annotation coverage 30%).

**What this is: a deep personal-data operating system.** Sources → child tables (source lanes,
each with a registry id) → compressed into ONE father table (palimpsest) → consumption lanes
(each with a registry id) → UI / RAG / agents.

```mermaid
flowchart LR
  subgraph SOURCES["Source lanes (fixed to child tables, all registered ids)"]
    SRC_x["x_fx_recapture<br/>x_scraper"]
    SRC_meetings["meeting_bric"]
    SRC_switchboard["switchboard_task_ledger"]
    SRC_agentops["agent_timestamps<br/>agentops_md<br/>canonical_editor<br/>insultbench_md<br/>…"]
    SRC_maps["pratikr_public_data"]
    SRC_charts["pratikr_public_data"]
    SRC_aichats["ai_chat<br/>chatgpt_web<br/>claude_local<br/>claude_web<br/>…"]
    SRC_communications["matrix_element"]
    SRC_google["calendar_api<br/>drive_api<br/>gmail_api<br/>google_oauth_inventory<br/>…"]
    SRC_gmail["gmail_api"]
    SRC_articles["pratikr_public_data"]
    SRC_youtube["youtube"]
    SRC_media["media_library<br/>pratikr_proof<br/>screenshots"]
    SRC_finances["phonepe_liteparse<br/>unionbank_backfill<br/>unionbank_liteparse"]
  end
  subgraph CHILDREN["Child tables (source detail)"]
    C_x["x<br/>47,813 rows — 99% done"]
    C_meetings["meetings<br/>17 rows — 96% done"]
    C_switchboard["switchboard<br/>195 rows — 70% done"]
    C_agentops["agentops<br/>252 rows — 70% done"]
    C_maps["maps<br/>169 rows — 100% done"]
    C_charts["charts<br/>147 rows — 88% done"]
    C_aichats["aichats<br/>503,650 rows — 70% done"]
    C_communications["communications<br/>100 rows — 70% done"]
    C_google["google<br/>11 rows — 70% done"]
    C_gmail["gmail<br/>6,469 rows — 70% done"]
    C_articles["articles<br/>44 rows — 70% done"]
    C_youtube["youtube<br/>8 rows — 70% done"]
    C_notes["notes<br/>0 rows — 0% done"]
    C_media["media<br/>282 rows — 70% done"]
    C_finances["finances<br/>11,758 rows — 70% done"]
  end
  FATHER[("palimpsest father<br/>one row per logical item<br/>28.7K rows")]
  subgraph CONSUMPTION["Consumption lanes (fixed to father, all registered ids)"]
    UI["Suite UI (phone+desktop)<br/>90% done"]
    NEWS["Signals newspaper<br/>85% done"]
    RAG["RAG sqlite-vec<br/>50% done"]
    WHIS["Whis Matrix agent<br/>70% done"]
    OBS["Obsidian vault<br/>0% — planned next"]
  end
  SRC_x --> C_x
  C_x -->|many→1 (30.51x)| FATHER
  SRC_meetings --> C_meetings
  C_meetings -->|1:1| FATHER
  SRC_switchboard --> C_switchboard
  C_switchboard -->|1:1| FATHER
  SRC_agentops --> C_agentops
  C_agentops -->|many→1 (1.38x)| FATHER
  SRC_maps --> C_maps
  C_maps -->|1:1| FATHER
  SRC_charts --> C_charts
  C_charts -->|1:1| FATHER
  SRC_aichats --> C_aichats
  C_aichats -->|many→1 (72.96x)| FATHER
  SRC_communications --> C_communications
  C_communications -->|1:1| FATHER
  SRC_google --> C_google
  C_google -->|1:1| FATHER
  SRC_gmail --> C_gmail
  C_gmail -->|1:1| FATHER
  SRC_articles --> C_articles
  C_articles -->|1:1| FATHER
  SRC_youtube --> C_youtube
  C_youtube -->|1:1| FATHER
  SRC_media --> C_media
  C_media -->|1:1| FATHER
  SRC_finances --> C_finances
  C_finances -->|1:1| FATHER
  FATHER --> UI
  FATHER --> NEWS
  FATHER --> RAG
  FATHER --> WHIS
  FATHER --> OBS
```

## Infra boundaries

| Boundary | Completion | Why |
| --- | ---: | --- |
| Postgres / Palimpsest father | 100% | durable truth; identity+tie-out+compression gates PASS live |
| Redis read cache | 80% | full declared UI route coverage w/ postgres fallback; signals route pending |
| Kafka / Redpanda | 60% | real executor for annotation.run (lock-safe backup path); other actions delivery-proof only |
| RAG sqlite-vec | 50% | 1.5K text + media vectors live; majority of father corpus not yet embedded |
| Obsidian vault consumption lane | 0% | planned next consumption lane; not started |

## Child → father folding (live counts)

| Child table | Child rows | Father rows | Fold | Row types | Annotated |
| --- | ---: | ---: | --- | --- | ---: |
| x | 47,813 | 1,567 | many→1 (30.51x) | comment 31,733, image 6,014, media_ref 2,164, post 1,567, thread_context 1,567 | 1,497/1,567 |
| meetings | 17 | 17 | 1:1 | meeting 17 | 15/17 |
| switchboard | 195 | 195 | 1:1 | task 195 | 0/195 |
| agentops | 252 | 182 | many→1 (1.38x) | canonical_log 172, note 70, agent_ops_proof_metadata 5, agent_ops_file_metadata 4, agent_timestamp_ref 1 | 0/182 |
| maps | 169 | 169 | 1:1 | map 169 | 169/169 |
| charts | 147 | 147 | 1:1 | chart 147 | 89/147 |
| aichats | 503,650 | 6,903 | many→1 (72.96x) | message 209,858, tool_call 152,837, token_receipt 130,858, chat 6,638, model_usage 3,459 | 0/6,903 |
| communications | 100 | 100 | 1:1 | message 100 | 0/100 |
| google | 11 | 11 | 1:1 | service_item 10, sync_run 1 | 0/11 |
| gmail | 6,469 | 6,469 | 1:1 | message 6,469 | 0/6,469 |
| articles | 44 | 44 | 1:1 | article 44 | 0/44 |
| youtube | 8 | 8 | 1:1 | video 8 | 0/8 |
| notes | 0 | 0 | empty | — | 0/0 |
| media | 282 | 282 | 1:1 | desktop_screenshot 250, media 31, audio 1 | 0/282 |
| finances | 11,758 | 11,758 | 1:1 | transaction 11,758 | 0/11,758 |
