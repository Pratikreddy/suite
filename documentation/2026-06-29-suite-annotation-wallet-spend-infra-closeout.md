# Suite annotation wallet, spend, and infra status closeout

Date: 2026-06-29

## What changed

| Surface | Change |
|---|---|
| Annotation wallet | OpenRouter balance stays provider-live from `/api/openrouter/wallet`; no UI balance is hardcoded. |
| Local annotation cap | Added visible cap editor on the main Annotation spend card. Saving writes only `runtime/annotation/config.json`. |
| Spend history | Added local spend history API and UI: total spend, cap, remaining amount, ledger rows, by-lane spend, latest rows. |
| Preflight cap check | Packet preflight now checks the next estimated packet cost against the remaining local cap, not only whether historical spend is under cap. |
| Suite overview | Redis, Kafka/Redpanda, and ClickHouse status now appear in the Suite overview from `/api/status.infra`. |
| Proof | Screenshot proof was saved under `agent-ops/proof/2026-06-29-wallet-spend-infra/` and ingested into Media. |

## Current live facts

| Metric | Value |
|---|---:|
| OpenRouter provider balance | `$17.804575` |
| OpenRouter provider usage | `$2.195425039` |
| OpenRouter total credits | `$20.00` |
| Local annotation spend | `$0.998571` |
| Local annotation cap | `$1.00` |
| Remaining before local cap | `$0.001429` |
| Local spend ledger rows | `721` |
| X annotations | `526` |
| Chart annotations | `1` |

## Guardrails

| Guardrail | Status |
|---|---|
| Paid annotation started by this fix | No |
| OpenRouter key changed | No |
| OpenRouter wallet balance stored as static value | No |
| Local cap silently raised | No |
| Redis installed | No |
| Kafka/Redpanda installed | No |
| ClickHouse installed | No |

## Infra rule

Postgres/Palimpsest remains the durable source of truth.

| Technology | Role | Current state |
|---|---|---|
| Redis | Derived read cache only; SQL/Palimpsest fallback required on miss/down/stale. | Not configured. |
| Kafka/Redpanda | Durable action/event orchestration and replay, not UI truth. | Not configured. |
| ClickHouse | Analytical serving mirror for events/costs/latencies/logs, not canonical writes. | Not configured. |

## Proof

| Proof | Path / ID |
|---|---|
| Annotation wallet/cap/spend screenshot | `agent-ops/proof/2026-06-29-wallet-spend-infra/annotation-wallet-cap-history.png` |
| Suite overview infra screenshot | `agent-ops/proof/2026-06-29-wallet-spend-infra/suite-infra-status.png` |
| Media proof id | `56e1c5e2df3867bb` |
| Media proof id | `d15f4b250441b780` |
