# 2026-07-01 Suite Trust-Gap Not-Done Backlog

Owner: Suite docs/cleanup agent
Status: open backlog and acceptance gate, not a completion report

## P0/P1/P2 Backlog

| priority | area | current truth | next required outcome |
|---|---|---|---|
| P0 | Redis read cache | Full Suite-wide Redis read cache is not done. Targeted cache/fallback paths exist, but cache coverage is not global. | Define cacheable read models, freshness metadata, SQL fallback, rebuild path, and verifier probes for every covered surface. |
| P0 | Kafka/Redpanda consumer/executor | Kafka/Redpanda broker reachability and producer/event scaffolding are not a consumer/executor. | Implement broker-consumed executor with idempotency keys, retry, dead-letter, lag/status API, and replay proof. |
| P0 | ClickHouse mirror | ClickHouse is not a full analytical mirror. Reachability or telemetry tables do not prove mirror completeness. | Build Postgres/Palimpsest outbox or CDC mirror with high-water marks, reconciliation, stale fallback, and query proof. |
| P0 | All-lane human-style E2E API tests | Complete user-flow E2E across every child/source lane is not done. | Add tests that exercise real API workflows as a human would: list, select, source label, mutate only when intended, and verify father/child contract. |
| P0 | AI-chat pull DDL-deadlock risk | Open risk remains if schema changes happen inside the sync/pull path. | Move/guard DDL outside hot pull execution; prove concurrent pull/status polling cannot deadlock or block normal reads. |
| P0 | Palimpsest-first hard gate | Palimpsest-first is improved but the hard gate remains open. | Add an independent verifier that fails any normal product API/UI path reading child tables without explicit source-detail/admin labeling. |
| P1 | Cost/latency/CPU global ledger | Global ledger is incomplete. Current proofs are slice-specific. | Record per-route cost, latency, CPU/process impact, cache state, and data freshness in one durable ledger with trend checks. |
| P1 | Annotation/versioning/metadata/labeling taxonomy | Taxonomy must be explicit everywhere. Metadata, labels/tags, and dense annotation are separate layers. | Publish and enforce per-lane fields for metadata, labeling/tagging, annotation text, version, source, model/human owner, and review state. |
| P1 | UI card cleanup | UI card cleanup remains partial. Sampled surfaces were fixed, not every product surface. | Audit every card/table/detail surface for source label, overflow, snippets/read-more, responsive behavior, and current data. |
| P2 | CEO/status readback | Status can still be overclaimed by future agents. | Keep this backlog linked from research, Switchboard, and canonical edit log until independent verifier closes it. |

## Acceptance Criteria By Area

| area | acceptance criteria |
|---|---|
| Redis | Every cache key has source/version/freshness metadata; Redis down/miss/stale returns correct SQL/Palimpsest data; cache can be rebuilt from Postgres; verifier proves covered endpoints with Redis warm, cold, stale, and unavailable. |
| Kafka/Redpanda | A real consumer group executes queued actions; executor is idempotent; retries and dead-letter behavior are visible; lag/status API exists; replay does not duplicate durable truth. |
| ClickHouse | Mirror rows carry `palimpsest_id`, source lane, event id, generated_at, schema version, and high-water mark; stale/unavailable mirror falls back to SQL; reconciliation proves no silent drift. |
| All-lane E2E | Each lane has API tests for normal product read, source-detail exception where applicable, selected detail, pagination/windowing, source labels, empty/error states, and no accidental mutation on GET. |
| AI-chat pull | Pull path has no runtime DDL in the hot execution path, or DDL is explicitly locked/migrated first; concurrent status/read/pull probes pass without deadlock. |
| Palimpsest-first gate | Normal product endpoints default to Palimpsest father projections; child reads require explicit opt-in and visible labeling; CI/verifier fails source-contract regressions. |
| Cost/latency/CPU ledger | One ledger records route, timestamp, payload bytes, latency, CPU/process signal, cache state, source label, and verifier id for every major Suite surface. |
| Taxonomy | Metadata, labeling/tagging, and annotation have separate definitions, storage fields, versioning, owner/reviewer metadata, and coverage metrics per lane. |
| UI cards | Every card clamps text, avoids horizontal overflow, shows source when it matters, uses current API data, and has screenshot proof at desktop and narrow widths where feasible. |

## What Counts As Proof

| proof type | required standard |
|---|---|
| Independent verifier pass | A fresh agent or test pass reads the live repo/runtime and reports pass/fail without relying on the implementer summary. |
| Live API proof | Endpoint probes include exact URL, status, source label, key counts, latency/payload where relevant, and stale/fallback state. |
| Database proof | Queries show row counts, orphan/missing identity checks, high-water marks, and reconciliation against Palimpsest/Postgres truth. |
| Browser/UI proof | Screenshots are current, visually inspected, and stored under `agent-ops/proof/`; proof paths are indexed if they become Suite data. |
| Test proof | Syntax checks plus targeted tests pass; all-lane claims require all-lane tests, not a representative sample. |
| Infra proof | Redis/Kafka/ClickHouse claims prove behavior under normal, missing, stale, failure, and fallback conditions, not just process reachability. |

## What Is Forbidden To Claim

| forbidden claim | why it is false today |
|---|---|
| "Suite trust-gap is done" | P0 infrastructure, all-lane E2E, AI-chat DDL risk, Palimpsest hard gate, global ledger, taxonomy enforcement, and UI cleanup remain open. |
| "Redis is done" | Only targeted cache behavior has been proven; full Suite-wide read cache and rebuild/fallback matrix are not done. |
| "Kafka/Redpanda is done" | No broker-consumed executor with retry, dead-letter, lag/status, and replay proof is complete. |
| "ClickHouse is done" | Reachability/telemetry is not a full analytical mirror over Palimpsest/Postgres. |
| "All lanes are E2E tested" | Human-style API workflows across every lane are not complete. |
| "AI-chat pull is fully safe" | DDL-deadlock risk remains open until concurrency proof exists. |
| "Palimpsest-first is fully enforced" | The hard source-contract gate and independent verifier are still open. |
| "Annotation is done" | Metadata, labeling/tagging, and dense annotation are separate layers and must be reported separately by lane. |
| "UI cards are cleaned up globally" | Only sampled surfaces have proof; broader card cleanup remains partial. |
| "Done because one agent says done" | No future agent can say done without an independent verifier pass. |

## Exact Next Implementation Order

| order | implementation step | completion gate |
|---|---|---|
| 1 | Freeze this not-done backlog as the closeout gate in Agent Ops/Switchboard. | Generated doc, research note, Switchboard planning row, and canonical edit log all point to the same open backlog. |
| 2 | Add the independent verifier harness for source contracts and overclaim checks. | Verifier fails when Redis/Kafka/ClickHouse/all-lane/Palimpsest claims lack proof. |
| 3 | Remove or migrate AI-chat pull DDL from the hot sync path. | Concurrent pull/status/read test passes without deadlock or long blocking. |
| 4 | Implement Palimpsest-first hard gate across product APIs. | Normal product reads prove father default; child/internal reads require explicit opt-in and labels. |
| 5 | Build all-lane human-style E2E API tests. | Every lane has list/select/source/paging/error/no-GET-mutation coverage. |
| 6 | Complete Redis read-model cache coverage only for approved derived read models. | Warm/cold/stale/down tests pass with SQL fallback and rebuild proof. |
| 7 | Implement Kafka/Redpanda consumer/executor. | Idempotent execution, retry, dead-letter, lag/status, and replay proof pass. |
| 8 | Implement ClickHouse analytical mirror. | High-water marks, reconciliation, stale fallback, and query proof pass. |
| 9 | Finish global cost/latency/CPU ledger. | Major API/UI surfaces emit durable ledger rows with verifier-traceable metrics. |
| 10 | Enforce metadata/labeling/annotation/version taxonomy per lane. | Coverage metrics report each layer separately and cannot be collapsed into "annotation done." |
| 11 | Complete UI card cleanup across every product surface. | Screenshot proof and overflow checks pass for all card/table/detail surfaces. |
| 12 | Run final independent verifier pass. | Only after this pass may a future agent say the trust-gap goal is done. |

## 2026-07-01 Executable Gate Added

| item | result |
|---|---|
| gate file | `backend/tools/suite_confidence_gate.py` |
| command | `runtime/venv/bin/python backend/tools/suite_confidence_gate.py --strict` |
| current permission | `DENIED` |
| gates passing | child mother/father identity; mother registry metadata; compressed Palimpsest projection; API source contract |
| gates still failing | Redis/Kafka/ClickHouse truth; global cost/latency/CPU ledger; annotation/metadata/labeling/version coverage |
| strict exit | `1` by design while any required gate is open |
| JSON artifact | `/tmp/suite-confidence-gate.json` |
| tests run | `test_palimpsest_projection.py`, `test_action_queue.py`, `test_runtime_optional.py`, `test_read_source_labels.py` |
| claim rule | A future agent may not say this goal is done unless this gate and an independent verifier both grant permission. |
