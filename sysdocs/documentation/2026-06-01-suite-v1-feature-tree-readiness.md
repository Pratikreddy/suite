# Suite v1 Data Gate Readiness

Generated: 2026-06-04 IST

This file supersedes the inflated 2026-06-01 feature tree. The active control surface is now one root data gate:

`/Users/p/Desktop/suite-v1-build/suite-data-gate.json`

Single privacy line:

```json
"privacy_default": "private"
```

Changing that one value is the intended privacy switch. Lanes inherit it by default; do not add per-feature privacy sprawl unless a lane has a real exception and evidence.

Lane exposure is also a single value:

```json
"exposure_state": "hold"
```

The same gate defines `node_type`, ports, enabled suite items, projection paths, and freshness policy.

## Root Suite Items

| Root item | Purpose | Gate | UI/data state | Boundary |
| --- | --- | --- | --- | --- |
| Switchboard | git/networking plus agentic control | partial | project registry and bric registry are live materialized JSON; git/runner actions are held | do not expand into old endpoint clones or extra product buckets |
| Palimpsest | timestamped data collection and private evidence memory | partial | meetings are dated; source counts exist; tool actions are held | do not pretend undated X/RAG/chat rows are timeline-ready |
| Agent Ops | manager record and source-language control plane | hold | metadata-only manager record; no UI/runtime built | do not turn manager ledgers into product features |

## Current Data Gate Shape

| Item | Live lanes | Partial/metadata lanes | Held lanes |
| --- | --- | --- | --- |
| Switchboard | project_registry, bric_registry | git_gate contract only | runner_actions |
| Palimpsest | none | dated_timeline, source_counts | tool_actions |
| Agent Ops | none | manager_record metadata only | agent_chrome_proof |

## Rules

- Keep the root table to exactly three suite items: Switchboard, Palimpsest, Agent Ops.
- Keep feature lanes inside `suite-data-gate.json`; docs should not become a second registry.
- Raw payloads, secrets, remote runner actions, and UI mutations remain disabled by the gate.
- A lane is not UI-ready because a contract/test exists. It is UI-ready only when the gate points to a materialized, redacted data file or an approved serving endpoint.
- Old Switchboard/Palimpsest/Agent Ops details are lineage and source refs until promoted through the gate.
