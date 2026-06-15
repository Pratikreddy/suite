# Suite Palimpsest DBeaver View

Use the resolved storage path from `suite-data-gate.json`. With `suite_version: 1.5`, DBeaver should open:

- `runtime/suite-v1.5.sqlite3`

The visible product schema is the parent Palimpsest table plus the approved
child data tables:

- `palimpsest`
- `x`
- `meetings`
- `switchboard`
- `agentops`
- `maps`
- `charts`
- `aichats`
- `articles`
- `youtube`

No compatibility views, API working tables, uptime tables, lane tables, or
normalized Palimpsest side tables should appear in DBeaver.

```mermaid
flowchart TB
    palimpsest["palimpsest\nparent timeline table"]
    x["x"]
    meetings["meetings"]
    switchboard["switchboard"]
    agentops["agentops"]
    maps["maps"]
    charts["charts"]
    aichats["aichats"]
    articles["articles"]
    youtube["youtube"]
    json["Palimpsest JSON columns\nlinks/tags/events/exports/checks/metadata"]

    x --> palimpsest
    meetings --> palimpsest
    switchboard --> palimpsest
    agentops --> palimpsest
    maps --> palimpsest
    charts --> palimpsest
    aichats --> palimpsest
    articles --> palimpsest
    youtube --> palimpsest
    palimpsest --> json

    classDef spine fill:#0f766e,stroke:#99f6e4,color:#ffffff,stroke-width:3px;
    classDef support fill:#1d4ed8,stroke:#bfdbfe,color:#ffffff,stroke-width:2px;

    class palimpsest,x,meetings,switchboard,agentops,maps,charts,aichats,articles,youtube spine;
    class json support;
```

## DBeaver Layout

1. Open the resolved DB path, currently `runtime/suite-v1.5.sqlite3`.
2. Confirm the visible tables are exactly the approved table names listed above.
3. Confirm every child table joins to `palimpsest.palimpsest_id`.
4. Do not draw a normalized ERD around temporary API projections; they should not exist in the file schema.

Current verified totals:

- `palimpsest` rows: 5,881
- `x` rows: 1,324
- `meetings` rows: 11
- `switchboard` rows: 92
- `agentops` rows: 367
- `aichats` rows: 3,210
- `articles` rows: 877
- `maps` rows: 0
- `charts` rows: 0
- `youtube` rows: 0
- embedded tag rows: 93,075
- embedded link rows: 10,802
- embedded event rows: 41,389
- embedded export rows: 11,762
- embedded check rows: 11,704
