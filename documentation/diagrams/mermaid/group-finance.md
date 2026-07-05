# Finance — pull boundaries and data flow

Generated live at 2026-07-05T10:13:56Z. Each source lane is a distinct PULL boundary
(its own auth, rate limits, and failure modes). One-button automations fan out across
every lane in the group at once.

```mermaid
flowchart LR
  L_phonepe_liteparse(["pull: phonepe_liteparse"]) --> T_finances
  L_unionbank_backfill(["pull: unionbank_backfill"]) --> T_finances
  L_unionbank_liteparse(["pull: unionbank_liteparse"]) --> T_finances
  T_finances["finances<br/>11,758 child rows — 70% done"]
  T_finances -->|1:1| FATHER
  FATHER[("palimpsest father")]
```

| Table | Row types (live) | Source lanes (registry-backed) |
| --- | --- | --- |
| finances | transaction 11,758 | phonepe_liteparse, unionbank_backfill, unionbank_liteparse |
