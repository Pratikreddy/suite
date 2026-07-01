# 2026-07-01 Suite Trust-Gap Slice: AI Chat Cards, Meeting Selection, AI Pull Gate

Status: verified live partial fix; not full goal completion.

## Fixed In This Slice

| area | change | proof |
|---|---|---|
| AI-chat recent cards | Server trims heavy card payload text, defaults recent-thread sample to 2,500 rows, and normalizes JSON-like subagent status envelopes into readable titles/previews. | Live `/api/palimpsest/aichat/recent-threads?limit=5` returned readable titles and `sample_rows=2500`. |
| Meeting selection | UI clears `.loading` in a `finally` block, so failed or completed detail loads do not leave a stuck loading row. | Browser proof screenshot 59 shows one active meeting row, detail loaded, and `loadingRows=0`. |
| AI-chat pull schema safety | Added regression test plus confidence-gate check proving normal pull validates schema with `repair=False` and does not pass `--typed-ready` or `--repair-schema`. | `test_aichat_hot_path_schema_safety.py` passed; confidence gate includes `aichat_hot_path_schema_safety=PASS`. |
| Screenshot proof | Captured live proof screenshots 58 and 59. | `agent-ops/proof/2026-07-01-suite-trust-gap/58-live-aichat-readable-cards.png`; `59-live-meeting-selection-contained.png`. |
| Media lane | Indexed screenshots 58 and 59 as `desktop_screenshot` rows. | `data/children/media/runtime/media-index.jsonl`; media sync reported zero duplicate/missing/orphan rows. |

## Live Evidence

| check | result |
|---|---|
| `/api/palimpsest/aichat/recent-threads?limit=5` source label | `source: child table/internal` |
| AI-chat recent endpoint latency | about `500 ms` live for `limit=5`, `sample_rows=2500` |
| Raw JSON titles in top 5 | no |
| Meeting selected row loading state | `loadingRows=0` after detail load |
| Managed Suite reload | yes; read-api `31245`, UI `31248`, matrix collector `31251`, portchecker `31257` |
| Temp API | stopped |

## Tests

| command | result |
|---|---|
| `runtime/venv/bin/python -m py_compile backend/api/read_api.py backend/tools/suite_confidence_gate.py backend/tests/test_aichat_hot_path_schema_safety.py` | passed |
| frontend extracted script `node --check` | passed |
| `runtime/venv/bin/python backend/tests/test_aichat_hot_path_schema_safety.py` | passed |
| `runtime/venv/bin/python backend/tests/test_read_source_labels.py` | 58 passed |
| `runtime/venv/bin/python backend/tools/suite_confidence_gate.py --strict` | exited `1`, completion permission `DENIED` |

## Still Open

| area | truth |
|---|---|
| Redis | full Suite read cache is not done |
| Kafka/Redpanda | broker consumer/executor is not done |
| ClickHouse | full analytical mirror is not done |
| Global telemetry | cost/latency/CPU/page/workflow ledger is not complete |
| Annotation taxonomy | metadata/labeling/annotation/version coverage is not complete |
| UI cleanup | broader card/table/detail cleanup remains open |
