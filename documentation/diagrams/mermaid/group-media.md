# Media — pull boundaries and data flow

Generated live at 2026-07-05T10:13:56Z. Each source lane is a distinct PULL boundary
(its own auth, rate limits, and failure modes). One-button automations fan out across
every lane in the group at once.

```mermaid
flowchart LR
  L_media_library(["pull: media_library"]) --> T_media
  L_pratikr_proof(["pull: pratikr_proof"]) --> T_media
  L_screenshots(["pull: screenshots"]) --> T_media
  T_media["media<br/>282 child rows — 70% done"]
  T_media -->|1:1| FATHER
  L_pratikr_public_data(["pull: pratikr_public_data"]) --> T_maps
  T_maps["maps<br/>169 child rows — 100% done"]
  T_maps -->|1:1| FATHER
  L_pratikr_public_data(["pull: pratikr_public_data"]) --> T_charts
  T_charts["charts<br/>147 child rows — 88% done"]
  T_charts -->|1:1| FATHER
  L_youtube(["pull: youtube"]) --> T_youtube
  T_youtube["youtube<br/>8 child rows — 70% done"]
  T_youtube -->|1:1| FATHER
  FATHER[("palimpsest father")]
```

| Table | Row types (live) | Source lanes (registry-backed) |
| --- | --- | --- |
| media | desktop_screenshot 250, media 31, audio 1 | media_library, pratikr_proof, screenshots |
| maps | map 169 | pratikr_public_data |
| charts | chart 147 | pratikr_public_data |
| youtube | video 8 | youtube |
