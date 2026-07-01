# 2026-07-01 Suite Trust-Gap Source/UI Fixes

Owner: Codex

## Context

This slice followed the external Claude/Codex audit of session
`019f08b9-edbf-74f3-a9ca-eb39f7e45369`. The audit found real overclaims:
Redis is only partially proven, Redpanda/Kafka has no proven consumer/executor,
ClickHouse is telemetry-only, `/api/annotation/runs` was live-404, tool recency
still used browser-local clicks, and several UI cards still overflowed.

## Fixed In This Slice

| area | fix | proof |
|---|---|---|
| Annotation run history API | Added read-only `/api/annotation/runs?limit=N` backed by the local run ledger and labeled `source: local annotation ledger`. | Live route returns HTTP 200, `schema_version=suite-annotation-runs-v1`, 12 run rows. |
| Tools recency truth | Removed browser-local `suite.toolHits` ordering from Tools. Ordering now uses server action timestamps, stream row counts, then registry lanes. | Screenshot 53; collapsed rail shows icons only and no local helper/reason text. |
| Today source label | Added visible `source: palimpsest father` badge to Today page controls. | Screenshot 54. |
| Suite deferred counts | Compact Suite overview no longer renders false `0 total rows deferred`; it shows `deferred` with detail-source wording. | Screenshot 55. |
| Meeting overflow | Meeting selected/source-detail card text is clamped/contained and still visibly labeled child/internal. | Screenshot 56. |
| Finance overflow | Finance selected transaction detail stacks responsively at current viewport and no longer renders one-letter vertical text. | Screenshot 57. |
| Test coverage | Added source-contract tests for AI-chat daily scope and annotation run ledger route. | `backend/tests/test_read_source_labels.py`: 58 passed, 0 failed. |
| Proof media | Screenshots 53-57 indexed as `desktop_screenshot` rows under source lane `desktop_screenshots`. | `data/children/media/runtime/media-index.jsonl`. |

## Proof Screenshots

| proof | path |
|---|---|
| Tools server-only order | `agent-ops/proof/2026-07-01-suite-trust-gap/53-live-tools-server-only-order.png` |
| Today source label | `agent-ops/proof/2026-07-01-suite-trust-gap/54-live-today-source-label.png` |
| Suite deferred counts | `agent-ops/proof/2026-07-01-suite-trust-gap/55-live-suite-deferred-counts.png` |
| Meeting overflow clamp | `agent-ops/proof/2026-07-01-suite-trust-gap/56-live-meeting-overflow-clamp.png` |
| Finance overflow clamp | `agent-ops/proof/2026-07-01-suite-trust-gap/57-live-finance-overflow-clamp.png` |

## Live Endpoint Proof

| endpoint | result |
|---|---|
| `/api/annotation/runs?limit=5` | HTTP 200, local annotation ledger, 12 run rows. |
| `/api/palimpsest/activities?stream=ai_chat&source=child&limit=2` | `source: child table/internal`, `db_latest_day=2026-06-30`, `fallback_used=false`. |
| `/api/annotation/overview` | `source: palimpsest father`. |
| `/api/palimpsest/tool/meeting` | `source: child table/internal`, `surface_kind=tool/source-detail child exception`. |

## Still Open / Do Not Claim Done

| area | current truth |
|---|---|
| Full Redis cache | Not done. Redis is reachable, but only targeted cache paths are proven. |
| Kafka/Redpanda orchestration | Not done. Broker/reachability/event production exists, but no proven consumer/executor with retry/dead-letter/lag status. |
| ClickHouse analytics mirror | Not done. ClickHouse has API telemetry, not a full Palimpsest analytical mirror. |
| All-lane user-flow E2E | Not done. This slice tested targeted endpoints/UI, not every child table and workflow. |
| AI-chat pull deadlock risk | Open. Prior failure root cause was DDL in pull path: `ALTER TABLE ... DROP CONSTRAINT` can deadlock under concurrent sync. |
| Full card cleanup | Open. Tools, Today, Suite, Meeting, and Finance were patched; broader card polish remains active. |
| Metabase | Still skipped/down because local jar is missing. |

## Guardrail

Do not answer "everything is done" unless Redis cache coverage, broker-consumer
orchestration, ClickHouse mirror scope, and all-lane user-flow tests have their
own live proof. This slice is verified partial repair only.
