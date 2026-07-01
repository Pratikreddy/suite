# Suite Trust-Gap Annotation Runs And Wallet Source-Kind Proof - 2026-07-01

## Scope

| Area | Result |
|---|---|
| Annotation run state | Old abandoned run-ledger rows are now classified as `stale`, not `running`. |
| Annotation page load | UI hydrates latest `/api/annotation/runs` rows by lane on page load. |
| Source metadata | Product, child/internal, local-ledger, and provider-live payloads now expose `source_kind`. |
| Wallet/spend provenance | OpenRouter wallet is labeled provider-live; annotation spend is labeled local ledger and estimated unless linked to provider billing. |
| Paid annotation | Not started. |
| Completion claim | Not made. |

## Live API Proof After Reload

| Endpoint | Proof |
|---|---|
| `/api/annotation/runs?limit=10` | `source_kind=local_annotation_ledger`; old `ann-x-mqwwp2td-02d206` and `ann-x-mqwwp2ff-675ee4` return `status=stale`, `stale=true`. |
| `/api/annotation/overview` | `source_label=source: palimpsest father`; `source_kind=palimpsest_father`; X shows `526` annotated and `992` pending; Charts shows `1` annotated and `146` pending. |
| `/api/openrouter/wallet` | `source_label=source: provider live`; `source_kind=provider_live_openrouter`; provider balance remains live from OpenRouter. |
| `/api/annotation/spend-history?limit=3` | `source_label=source: local annotation ledger`; `source_kind=local_annotation_ledger`; `ledger_rows_total=721`. |

## UI Proof

| Screenshot | Meaning |
|---|---|
| `agent-ops/proof/2026-07-01-suite-trust-gap/60-before-annotation-runs-source-kind.png` | Before live API reload for this slice. The board already showed Annotated cards and source text, while live backend still reported two stale June 27 runs as `running`. |
| `agent-ops/proof/2026-07-01-suite-trust-gap/61-after-annotation-runs-source-kind.png` | After live API reload. The board shows Annotated cards, provider/local provenance, local ledger rows, and Continue buttons; backend run API now reports stale run logs honestly. |

## Media Lane Proof

| Proofshot | Media row |
|---|---|
| `proofshot:trustgap-60-6d47364e2480a479` | `item:e5b21d45c4c654d695acc6866808d0f6` |
| `proofshot:trustgap-61-6d47364e2480a479` | `item:cf8af79f8cf2504b88bdd47bca0b3c18` |

## Verification

| Command | Result |
|---|---|
| `runtime/venv/bin/python -m py_compile backend/children/_shared/annotation.py backend/api/read_api.py backend/tests/test_annotation_run_stale_status.py backend/tests/test_read_source_labels.py` | passed |
| `runtime/venv/bin/python backend/tests/test_annotation_run_stale_status.py` | passed |
| `runtime/venv/bin/python backend/tests/test_read_source_labels.py` | `77` passed |
| extracted frontend script `node --check /tmp/suite-inline.js` | passed |
| `runtime/venv/bin/python backend/sync/manager.py sync --table media --json` | status `ok`; duplicate/missing/orphan proof `0` |

## Reload Note

`./start.sh reload read-api` restarted the managed Suite group, not only read-api:

| Service | New state |
|---|---|
| read-api | PID `22325`, listening `8790` |
| palimpsest-ui | PID `22328`, listening `8788` |
| matrix-collector | PID `22331` |
| Matrix containers | restarted by launcher |
| portchecker | PID `22337` |
| metabase | skipped, missing jar |

## Still Open

| Gate | Status |
|---|---|
| Full Redis read cache | not done |
| Kafka/Redpanda broker consumer/executor | not done |
| Full ClickHouse analytical mirror | not done |
| Global cost/latency/CPU/action ledger | not complete |
| Annotation metadata/labeling/version coverage | not complete |
| Full Palimpsest-only product-read enforcement | not complete |
