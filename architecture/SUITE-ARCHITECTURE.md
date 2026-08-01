# Suite Architecture Contract

Contract: `suite-core-architecture` · `suite-architecture-contract-v1` · effective 2026-07-10

> This file is generated from `architecture/suite-architecture.v1.json`. It is a readable reference, not an independent authority. Do not edit it by hand.

## The whole system in one line

```text
source lane -> typed Child detail -> Mother identity/rules -> Palimpsest Father -> consumption lane
```

A relationship lane links separate records without pretending they are the same record.

## Authority and design evidence

The current JSON contract is the executable encoding of the user-approved handwritten design. A newer explicit user correction wins over every file or implementation.

| Evidence | Path | SHA-256 | Role |
|---|---|---|---|
| `canonical_map` | `architecture/source/CANONICAL-MAP.png` | `cb0f2404f5c659c17466b1b739f83763f1f342821ce2e01bb8f38e7e2fd2296f` | primary architecture drawing |
| `gate_1` | `data/children/media/proof/2026-07-05-history-building-architecture-anchor.png` | `1f80f68b3ba95a76b191a81c4d0595ba09680c5ba3cdd631cd0a9706ebb40fb1` | mother, father, child, lanes, Whis, and consumption evidence |
| `gate_2` | `data/children/media/proof/2026-07-05-history-building-gate-anchor-rotated.png` | `7cee974aa1a25aea5a9c0b128af680091fe60e2e6152b714741e99af34ad25d4` | model log, version, and duplicate gate evidence |
| `gate_3` | `data/children/media/proof/2026-07-05-history-building-third-gate.png` | `a3e0cea7834f058c791b9dd9b32a6331be0550faa52f48b134f7e48a947b9ad4` | source versus consumption correction and SQL foundation evidence |

## Permanent data roles

- **Postgres:** the only durable runtime truth (`suite`).
- **Mother:** `suite_data_registry` controls `identity`, `ids`, `rules`, `privacy`, `cardinality`, `row_types`, `source_lanes`, `consumption_lanes`, `relationship_lanes`, `parent_links`.
- **Children:** `typed_child_tables` retain source-specific detail and admin evidence. They are not the normal product surface.
- **Father:** `palimpsest` is the product, timeline, and search spine used by normal UI and consumption lanes.
- **Child exception:** a direct Child read is allowed only when it is visibly labelled as admin or source detail.

## Three different lane jobs

- **Source lanes** answer “where did this come from?” and bind to `typed_children`. Examples: `x_scraper`, `meetings`, `gmail`, `communications`, `agentops`, `website_events`, `repos`.
- **Consumption lanes** answer “who uses the Father row and for what?” and read `palimpsest_father`. Examples: `signals`, `rag`, `on_this_day`, `calendar`, `obsidian`, `search`, `ui`, `pratikr_public_export`.
- **Relationship lanes** answer “how are separate identities connected?” and connect records without identity merge. Examples: `related_items`, `father_connections`.

A source lane never turns into a consumption lane merely because the same feature has both an importer and a UI.

## Agent Ops

Agent Ops is one Postgres table: `agentops`. A permanent Agent Ops source folder is **not allowed**.
Any required files flow `table_to_generated_files` into `runtime/generated/agentops`. They are untracked, disposable, rebuildable, and never truth.

## Whis

Whis is the assistant interface/persona, not a data table. The durable source/domain lane is `communications`. Whis operates through `memory`, `tools`, `abilities`, reads Father-backed product truth, and writes only through controlled actions and the model gate.

## Model output gate

Model output is only a candidate until accepted. Normal product surfaces may use only the `accepted` state.

Every receipt requires: `model_receipt_id`, `source_packet_hash`, `source_packet_ref`, `provider`, `model`, `prompt_version`, `output_schema_version`, `output_version`, `log_pointer`, `duplicate_state`, `trust_state`, `cost_usd`, `tokens_input`, `tokens_output`, `tokens_total`, `latency_ms`, `status`, `palimpsest_id`, `child_table`, `child_record_id`.

## Infrastructure boundaries

- **Redis:** `derived_read_cache_only`; rebuildable from Postgres/Palimpsest; direct Postgres fallback is mandatory.
- **Redpanda:** `ordered_action_orchestration_only` on `suite.actions.events`; it orders work but stores no product truth.
- **ClickHouse:** enabled: **no**. It may only become an analytical mirror after explicit user approval.

## Approved generated consumption

- **pratikr.com public export:** reads `palimpsest_father` only, requires public approval and accepted trust, and permits raw Child export: **no**.
- **Obsidian:** a generated read/export view using `palimpsest_father`, `relationship_lane`. Its generated vault is disposable and rebuildable from Postgres; user-authored notes must never be overwritten.

## Forbidden shortcuts

- A filesystem folder cannot replace the Agent Ops table.
- Source, consumption, and relationship lanes cannot be collapsed into one direction.
- Redis, Redpanda, ClickHouse, Whis, generated public files, and Obsidian cannot become durable product truth.
- pratikr.com public output cannot read raw Child rows.
- Unaccepted or unreceipted model output cannot become Father product text.

Run `python3 architecture/validate_contract.py` to validate this reference and the machine contract.
