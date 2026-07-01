# Suite Media Screenshot Lane And Watcher Proof - 2026-07-01

## Scope

This is a verified partial trust-gap slice, not full Suite completion.

Fixed in this slice:
- Proof screenshots are ingested as `row_type=desktop_screenshot`, `source_lane_id=screenshots`.
- Media child rows are owned by `data/children/media/runtime/media-index.jsonl` and synced through `backend/sync/manager.py sync --table media`.
- `/api/data-model?compact=1` is contract-only by default and no longer performs live child counts unless `counts=1` is explicit.
- Duplicate Matrix/communications watcher processes are prevented by a watcher lock and `start.sh` orphan cleanup.
- The old orphan watcher PID `7710` was stopped during `./start.sh reload`.

Not fixed here:
- Full Redis read-model cache.
- Kafka/Redpanda consumer/executor.
- ClickHouse analytical mirror.
- Global cost/latency/CPU ledger.
- Full all-lane human-style E2E.
- Full Palimpsest-only hard gate.

## Independent Verifier

Gauss ran report-only route checks. It confirmed:
- `/api/data-model?compact=1` did not mutate media after the compact route patch.
- `/api/data/table?table=media&limit=5` still exposed the media race before the duplicate watcher fix.
- Two communications watcher processes were present before cleanup.

## Fixes

| file | change |
|---|---|
| `backend/children/communications/matrix_collect.py` | Added nonblocking `matrix-collector.watch.lock` around `watch` mode. |
| `start.sh` | Added orphan Matrix watcher cleanup before starting a new managed watcher. |
| `backend/api/read_api.py` | Made standalone compact `/api/data-model` defer counts unless `counts=1` is explicit; compact counts use direct read-only Postgres transaction. |
| `backend/children/media/media_ingest.py` | Media ingest records row type, source lane, and source provider. |
| `backend/sync/manager.py` | Media sync preserves media-index row type/source lane and prunes stale duplicate generated rows. |
| `backend/api/read_api.py` | Media tool route added and media child mirroring from Palimpsest legacy path skipped. |

## Final Route Proof

After ingesting proof screenshots and syncing media:

| route/check | result |
|---|---|
| media rows | `194` |
| desktop screenshots | `171` |
| screenshot lane rows | `171` |
| legacy generic media-index rows | `0` |
| duplicate `source_record_id` groups | `0` |
| after 15s watcher interval | unchanged |
| `/api/health` | HTTP 200, no media mutation |
| `/api/status?counts=1&t=after-proof-media` | HTTP 200, reports `media row_count=194`, no media mutation |
| `/api/data-model?compact=1` | HTTP 200, `counts_deferred=true`, no media mutation |
| `/api/data/table?table=media&limit=5` | HTTP 200, no media mutation |
| `/api/palimpsest/tool/media` | HTTP 200, no media mutation |

## UI Proof

| proof | path |
|---|---|
| Suite overview after watcher lock | `agent-ops/proof/2026-07-01-suite-trust-gap/14-final-suite-media-190-after-watcher-lock.png` |
| Suite full-page overview | `agent-ops/proof/2026-07-01-suite-trust-gap/15-final-suite-media-190-fullpage.png` |
| Suite media section header | `agent-ops/proof/2026-07-01-suite-trust-gap/16-final-suite-media-card-190.png` |
| Suite media count visible | `agent-ops/proof/2026-07-01-suite-trust-gap/17-final-suite-media-card-190-count-visible.png` |

Those four proof screenshots were then ingested as media rows, so the final live media count became `194`.

## Current Service State

| service | status |
|---|---|
| read-api | live on `8790`, PID `44481` |
| palimpsest-ui | live on `8788`, PID `44484` |
| matrix-collector | one managed watcher only, PID `44492` |
| metabase | still down/skipped, missing jar |

## Completion Gate

Completion is still denied. This slice fixes the media screenshot lane and duplicate watcher/race, but it does not finish the full Suite trust-gap goal.
