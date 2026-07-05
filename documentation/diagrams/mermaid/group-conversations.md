# Conversations — pull boundaries and data flow

Generated live at 2026-07-05T10:13:56Z. Each source lane is a distinct PULL boundary
(its own auth, rate limits, and failure modes). One-button automations fan out across
every lane in the group at once.

```mermaid
flowchart LR
  L_ai_chat(["pull: ai_chat"]) --> T_aichats
  L_chatgpt_web(["pull: chatgpt_web"]) --> T_aichats
  L_claude_local(["pull: claude_local"]) --> T_aichats
  L_claude_web(["pull: claude_web"]) --> T_aichats
  L_codex_local(["pull: codex_local"]) --> T_aichats
  T_aichats["aichats<br/>503,650 child rows — 70% done"]
  T_aichats -->|many→1 72.96x| FATHER
  L_meeting_bric(["pull: meeting_bric"]) --> T_meetings
  T_meetings["meetings<br/>17 child rows — 96% done"]
  T_meetings -->|1:1| FATHER
  L_pratikr_public_data(["pull: pratikr_public_data"]) --> T_articles
  T_articles["articles<br/>44 child rows — 70% done"]
  T_articles -->|1:1| FATHER
  L_x_fx_recapture(["pull: x_fx_recapture"]) --> T_x
  L_x_scraper(["pull: x_scraper"]) --> T_x
  T_x["x<br/>47,813 child rows — 99% done"]
  T_x -->|many→1 30.51x| FATHER
  FATHER[("palimpsest father")]
```

| Table | Row types (live) | Source lanes (registry-backed) |
| --- | --- | --- |
| aichats | message 209,858, tool_call 152,837, token_receipt 130,858, chat 6,638, model_usage 3,459 | ai_chat, chatgpt_web, claude_local, claude_web, codex_local |
| meetings | meeting 17 | meeting_bric |
| articles | article 44 | pratikr_public_data |
| x | comment 31,733, image 6,014, media_ref 2,164, post 1,567, thread_context 1,567, metric 1,567, page_snapshot 839, external_page 839, video 834, repo_snapshot 277, github_repo 277, screenshot 135 | x_fx_recapture, x_scraper |
