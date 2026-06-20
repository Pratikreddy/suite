# Suite DB Latency + Source-Lane Observability Plan

Date: 2026-06-20
Base repo: `Pratikreddy/suite`
Base branch checked: `main`
Base commit checked: `21114a9852c8385842e553cff2ff2898bc47a99b`
Plan branch: `gpt-pro/db-observability-plan-20260620-21114a9`
Artifact type: plan only

## Scope boundary

This commit intentionally adds a planning artifact only. It does not implement schema changes, runtime changes, UI changes, tool changes, vector/RAG work, Metabase wiring, or raw private chat commits.

Locked truths used for this plan:

- Raw AI Chat sync captures source/chat/turn/token facts with stable IDs only.
- Pattern counts, insult/frustration signals, annotations, and mistakes are analysis/review layers, not raw sync facts.
- No raw private chats should be committed.
- Palimpsest remains the parent registration/index surface.
- Backend must stay small, fast, and readable.
- Observability must be per table and per source lane, and must not block UI reads.
- Metabase is not the latency source of truth. It can browse/dashboard later, but truth comes from Postgres stats, route logs, action/source facts, and collector output.
- No schema, tool, vector, RAG, or runtime build starts without explicit approval.

Note on `agent-ops/research.md`: at the verified base commit, the file is present but empty through GitHub file fetch. The 2026-06-20 evidence used here is therefore taken from `agent-ops/MISTAKES.md`, `agent-ops/insultbench.md`, `agent-ops/canonical-edits/suite-edit-log.jsonl`, and the runtime files listed below.

## Diagnosis table

| Problem | Evidence read | Risk | Smallest safe fix |
| --- | --- | --- | --- |
| Repo truth must be exact before planning | `main` compared identical to `21114a9852c8385842e553cff2ff2898bc47a99b`. | Planning against stale/public fallback code produces fake fixes. | Keep all follow-up work branched from this exact commit or a newer explicitly verified `main` SHA. |
| AI Chat web exports are not yet true turn/message materialization | `MISTAKES.md` and canonical log say indexed rows exist, but ChatGPT web and Claude web exports still have raw message IDs not represented as prompt/response turn rows. | Counts look large while the real machine-readable unit is missing. Pattern/mistake analysis would attach to blurry conversation rows. | After approval, materialize source -> chat/session -> turn/message -> token receipt facts with stable IDs and timestamps. Do not put mistakes or labels in raw sync. |
| Palimpsest is the parent surface and must not become random table soup | `suite_palimpsest_schema.py` defines one parent `palimpsest` table plus child satellites, one-to-one via `palimpsest_id`; manual writes are forbidden. | Adding new public tables for every idea creates bloat and weak joins. | Use existing Palimpsest spine and child satellites first. Any durable new table/column requires a small contract and approval. |
| Current storage state is mixed: gate says SQLite, runtime supports Postgres | `suite-data-gate.json` still declares SQLite storage, while `suite_db.py` has a single `runtime/suite-db.json` engine switch and Postgres shim. | Humans and agents argue over which DB is real. A timeless classic, like stepping on the same rake hourly. | Make Postgres the approved runtime source only after an explicit gate: config, migration/rebuild command, rollback, and checks. Do not silently edit the gate. |
| Read routes must not rebuild or materialize heavy data | `suite_read_api.py` Postgres path avoids full rematerialization once `.pg-built-at` exists; prior incidents record read-triggered rebuild/wipe risk. | UI reads stall or mutate data. Slow lanes can freeze the whole dashboard. | Keep read routes read-only. Put rebuilds, collectors, and rematerialization behind explicit action/worker lanes with timeouts and status rows. |
| Observability exists but is incomplete | Current read API exposes route latency from `runtime/logs/read-api.log`, table sizes, text coverage, and `pg_stat_statements` when available. | It can show endpoint/table pain, but not full source-lane health, lane bandwidth, lag, or completeness. | Extend the contract, not the code yet: define per-lane facts and approval gates. Reuse Postgres stats and current logs first. |
| Metabase is useful but not authoritative | User requirement says Metabase is not latency truth. Runtime code already has `/api/palimpsest/observability`. | A dashboard can show stale or sampled data and trick everyone into calling it observability. Humanity invented graphs and immediately trusted them too much. | Treat Metabase as optional read-only browser/dashboard over approved facts. Truth remains in API/log/Postgres/collector facts. |
| Agent Ops writer is only partially gated | `suite_bootstrap.py` allowlists target files and rejects secret-like values; canonical log notes missing per-record schema enforcement. | Bad records can enter the right file with the wrong shape. | Propose record schema gate first: required `id`, `kind`, `status`, `timestamp`, `source`, `owner`, `target_space`, `evidence_refs`, `projection_rule`. Build only after approval. |
| Source lanes have different speeds and failure modes | Local Codex/Claude are local files; ChatGPT/Claude web exports are slower and sometimes coarse; X, meetings, media, Matrix have separate artifacts/actions. | One slow/broken source can hold an entire table or UI hostage. | Isolate by `source_lane_id`, watermark, timeout, and latest-good snapshot. Mark one lane degraded without blocking other lanes or UI reads. |

## Source-lane model

A table is not a lane. A lane is a source path plus collector/materializer behavior. The table is the shared read surface.

| Source lane | Raw unit | Clean fact unit | Palimpsest mapping | Speed class | Isolation rule |
| --- | --- | --- | --- | --- | --- |
| `aichat_codex_local` | local JSONL/session events and token receipts | source, chat/session, turn/message, token receipt | `agent_session` now; proposed turn/message facts later | fast local | Must not wait for web export parsing. Process by session file and cwd/thread key. |
| `aichat_claude_local` | local project/session files | source, chat/session, turn/message where source proves IDs | `agent_session` now; proposed turn/message facts later | fast local | Same table target as AI Chat, separate lane watermark and failure status. |
| `aichat_chatgpt_web` | exported conversation JSON with raw message IDs | chat/session plus prompt/response turn/message rows | `agent_session`, future turn/message layer | slow batch | Batch import can lag without blocking local lanes. Last good web snapshot remains readable. |
| `aichat_claude_web` | exported conversation JSON plus metadata | chat/session plus message rows where IDs exist | `agent_session`, future turn/message layer | slow batch | Same isolation as ChatGPT web. Failure marks only this lane degraded. |
| `x_scraper` | Twit DB/source artifacts | tweet, screenshot/media refs, thread/comment text refs | `tweet` plus `x` satellite | medium external/local | X collection timeout/failure cannot block AI Chat, Agent Ops, or meetings. |
| `meeting_transcriber` | meeting library/index and artifact ledgers | meeting row, transcript availability, media refs | `meeting` plus `meetings` satellite | slow CPU/media | Diarization/transcription work must be action lane only, never read route. |
| `media_notes` | runtime/media and notes OCR artifacts | media/note row, OCR status, stored bytes | `media`/`note` satellites | medium local | Compression/OCR can be pending while existing rows remain readable. |
| `communications_matrix` | Matrix/Element JSONL events | event/message/media refs | `communication` satellite | partial/unbuilt | Missing collector must show partial, not poison Palimpsest. |
| `agent_ops_canonical` | markdown/jsonl evidence files | agentops note, canonical record, timestamp refs | `agentops_note` and Agent Ops lanes | fast local | Canonical writer gates the source. Analysis/mistake promotion remains separate. |

### Lane status states

| State | Meaning | UI/read behavior |
| --- | --- | --- |
| `live` | Latest lane run succeeded or has a valid latest-good snapshot. | UI reads latest facts. |
| `lagging` | Last success exists, but source watermark is old or queue is behind. | UI reads latest-good facts and shows lag. |
| `degraded` | Last run failed or timed out. | UI reads latest-good facts and shows failure reason. |
| `blocked` | Missing approval, missing source, or privacy gate. | UI shows blocked state, no fake data. |
| `not_machine_accessible` | Source cannot currently be pulled cleanly by tool/API. | UI/API says why and what approval/source is needed. |

## Minimal backend plan

### Phase 0 — freeze and baseline, no code

- Verify current `main` SHA before every builder run.
- Snapshot the current API behavior, table sizes, row counts, route latencies, Postgres/SQLite engine state, and source lane files.
- Confirm `agent-ops/research.md` is empty at the target GitHub commit so nobody pretends unread sections were read.
- Confirm no raw chat exports are committed.

Exit gate: a local baseline report exists with command output paths, not raw chat bodies.

### Phase 1 — observability contract approval, no schema yet

Approve or edit this minimal fact contract:

| Fact | Required fields | Source of truth |
| --- | --- | --- |
| Route latency | `endpoint`, `method`, `count`, `last_ms`, `p50_ms`, `p95_ms`, `max_ms`, `engine`, `latest_at` | `runtime/logs/read-api.log` and read API wrapper |
| SQL/query latency | `query_fingerprint`, `calls`, `mean_ms`, `total_ms`, `rows`, `sample_query` | Postgres `pg_stat_statements` where available |
| Table health | `table_name`, `row_count`, `size_bytes`, `parent_join`, `orphan_count`, `updated_at` | Postgres catalog/queries; SQLite fallback only while migration is active |
| Source lane health | `source_lane_id`, `source_family`, `status`, `last_success_at`, `last_failure_at`, `lag_seconds`, `watermark`, `error_summary` | action files, source manifests, collector outputs |
| Source lane bandwidth | `source_lane_id`, `bytes_in`, `bytes_out`, `rows_in`, `rows_out`, `artifact_bytes`, `sample_window` | file sizes, HTTP client counters where available, action logs; never guessed |
| Completeness | `source_lane_id`, `expected_unit`, `observed_units`, `missing_units`, `coverage_pct`, `grade` | source manifests and parser counts |
| Structure grade | `table_name`, `source_lane_id`, `id_coverage_pct`, `timestamp_coverage_pct`, `join_coverage_pct`, `privacy_gate_ok`, `grade` | Palimpsest/source IDs and validation queries |
| Machine accessibility | `source_lane_id`, `pull_mode`, `is_machine_accessible`, `blocker`, `next_action` | explicit source registry/gate config |

Exit gate: user approves the fields and whether they live first as JSON/API projection or a durable Postgres table.

### Phase 2 — keep backend small

Preferred implementation after approval:

- Reuse `suite_read_api.py`, `suite_db.py`, and existing action/status files.
- Add one tiny collector/poller loop only if needed, following the current `suite_portchecker.py` style.
- Use Postgres advisory locks or `FOR UPDATE SKIP LOCKED` only after schema approval, not before.
- No Celery, Airflow, Kafka, vector DB, RAG system, or heavy scheduler unless separately approved.
- Do not make Metabase required for any latency or health truth.

Exit gate: design proves the new backend code stays small and has explicit timeout/failure behavior.

### Phase 3 — Postgres runtime truth

After approval:

- Make `runtime/suite-db.json` the single live engine switch.
- Keep SQLite as rollback until Postgres checks pass.
- Reconcile `suite-data-gate.json` storage wording only through an explicit config/gate change.
- Ensure read routes never trigger source rebuilds.
- Ensure `.pg-built-at` or its replacement is not the only stale/fresh truth; source lanes need independent watermarks.

Exit gate: `curl /api/health`, `/api/status`, `/api/palimpsest/observability`, and key UI pages stay fast and read-only while collectors are idle or running.

### Phase 4 — source lane isolation

After approval:

- Treat every source lane as independently runnable and independently degradable.
- Persist or project lane status separately from table status.
- UI reads only latest-good materialized facts.
- Slow web exports use timeout/batch checkpoints and never hold the `aichats` table hostage.
- Local Codex/Claude lanes can finish even while ChatGPT/Claude web lanes lag.

Exit gate: intentionally break one source lane locally and prove other lanes still serve data.

### Phase 5 — AI Chat turn/message proposal

Only after explicit approval:

- Define `source_registry` from provider/source family/source instance.
- Define `chat_session_index` for stable chat/session IDs.
- Define `turn_message_index` for prompt/response/message IDs from raw source, including web export message IDs.
- Define `token_receipt_index` for model/token facts.
- Keep `pattern_counts`, `annotation_rounds`, and `mistake_trail` separate.

Exit gate: sample materialization proves IDs/timestamps without committing raw private chat bodies.

### Phase 6 — Agent Ops schema gate proposal

Only after explicit approval:

- Add a canonical record validator before projection.
- Required fields: `id`, `kind`, `status`, `timestamp`, `source`, `owner`, `target_space`, `summary`, `evidence_refs`, `projection_rule`, `approval.status`.
- Reject records with missing required fields, unknown target spaces, secret-like values, or raw private chat bodies.
- Keep projection deterministic and reversible to source record IDs.

Exit gate: bad sample records fail locally; valid sample records write only through canonical writer.

## Approval gates

| Gate | Approval required for | Default before approval |
| --- | --- | --- |
| A | Any new table, column, index, view, durable record type, or migration. | Do not build. |
| B | Making Postgres the declared Suite storage truth in tracked config/gate files. | Keep existing config unchanged. |
| C | New poller/worker loop, queue, or scheduler. | Use read-only checks and existing action files. |
| D | AI Chat turn/message/token materialization beyond current rows. | Plan only. |
| E | Pattern counts, insultbench, annotations, mistake promotion. | Analysis contract only. |
| F | Metabase dashboarding. | Optional read-only browser only, not truth. |
| G | UI surfacing or UI redesign. | No UI changes. |
| H | Vector/RAG build or similarity search. | No build. |

## Exact local checks Codex should run

Run from the local Suite checkout:

```bash
cd /Users/p/Desktop/suite
pwd
git status --short
git fetch origin main
git rev-parse main
git rev-parse HEAD
git log -1 --oneline main
```

Expected first gate: `git rev-parse main` must match the SHA approved for that run. For this plan run, that SHA was:

```text
21114a9852c8385842e553cff2ff2898bc47a99b
```

### Static file and Python checks

```bash
python3 runtime/services/suite_bootstrap.py agent-ops-status
python3 -m py_compile \
  runtime/services/suite_read_api.py \
  runtime/services/suite_palimpsest_schema.py \
  runtime/services/suite_bootstrap.py \
  runtime/services/suite_db.py
python3 - <<'PY'
from pathlib import Path
checks = [
    'agent-ops/research.md',
    'agent-ops/MISTAKES.md',
    'agent-ops/insultbench.md',
    'agent-ops/canonical-edits/suite-edit-log.jsonl',
    'runtime/services/suite_read_api.py',
    'runtime/services/suite_palimpsest_schema.py',
    'runtime/services/suite_bootstrap.py',
    'suite-data-gate.json',
    'start.sh',
]
for rel in checks:
    p = Path(rel)
    print(rel, 'exists=', p.exists(), 'bytes=', p.stat().st_size if p.exists() else 0)
PY
```

### Runtime service checks

```bash
./start.sh status || true
./start.sh stop || true
./start.sh start
./start.sh status
curl -fsS http://127.0.0.1:8790/api/health | python3 -m json.tool >/tmp/suite-health.json
curl -fsS http://127.0.0.1:8790/api/status | python3 -m json.tool >/tmp/suite-status.json
curl -fsS 'http://127.0.0.1:8790/api/palimpsest/observability?limit=1000' | python3 -m json.tool >/tmp/suite-observability.json
python3 - <<'PY'
import json
for path in ['/tmp/suite-health.json','/tmp/suite-status.json','/tmp/suite-observability.json']:
    data=json.load(open(path))
    print(path, 'schema=', data.get('schema_version'), 'storage=', data.get('storage') or data.get('health',{}).get('storage'))
PY
```

### Latency smoke checks

```bash
for path in \
  /api/health \
  /api/status \
  /api/lanes \
  /api/data/tables \
  /api/palimpsest/observability \
  /api/palimpsest/activities; do
  curl -sS -o /tmp/suite-curl.out -w "$path %{http_code} %{time_total}s %{size_download} bytes\n" "http://127.0.0.1:8790$path"
done
tail -n 80 runtime/logs/read-api.log || true
```

### Postgres engine and stats checks

```bash
python3 - <<'PY'
import sys
sys.path.insert(0, 'runtime/services')
import suite_db
cfg = suite_db.config()
print('engine=', suite_db.engine())
print('pg=', {k:v for k,v in cfg.get('postgres',{}).items() if k != 'password'})
PY
```

If engine is Postgres, run:

```bash
psql -h 127.0.0.1 -p 5433 -d suite -c "select version();"
psql -h 127.0.0.1 -p 5433 -d suite -c "select extname from pg_extension where extname='pg_stat_statements';"
psql -h 127.0.0.1 -p 5433 -d suite -c "select relname, pg_total_relation_size(oid) as bytes from pg_class where relkind in ('r','m') and relnamespace='public'::regnamespace order by bytes desc limit 30;"
psql -h 127.0.0.1 -p 5433 -d suite -c "select query, calls, mean_exec_time, total_exec_time from pg_stat_statements order by total_exec_time desc limit 15;" || true
```

If engine is SQLite, run:

```bash
sqlite3 runtime/suite-v1.5.sqlite3 ".tables"
sqlite3 runtime/suite-v1.5.sqlite3 "select 'palimpsest', count(*) from palimpsest;"
```

### Product table integrity checks

```bash
python3 - <<'PY'
import sys
sys.path.insert(0, 'runtime/services')
import suite_db
from suite_palimpsest_schema import CHILD_TABLE_NAMES
conn = suite_db.connect_postgres() if suite_db.is_postgres() else __import__('sqlite3').connect('runtime/suite-v1.5.sqlite3')
try:
    if not suite_db.is_postgres():
        conn.row_factory = __import__('sqlite3').Row
    with conn:
        parent = conn.execute('select count(*) as n from palimpsest').fetchone()['n']
        print('palimpsest_rows', parent)
        for table in CHILD_TABLE_NAMES:
            rows = conn.execute(f'select count(*) as n from "{table}"').fetchone()['n']
            orphans = conn.execute(f'select count(*) as n from "{table}" c left join palimpsest p on p.palimpsest_id = c.palimpsest_id where p.palimpsest_id is null').fetchone()['n']
            print(table, 'rows=', rows, 'orphans=', orphans)
finally:
    conn.close()
PY
```

### Read routes should not mutate product DB

For SQLite:

```bash
before=$(python3 - <<'PY'
from pathlib import Path
p=Path('runtime/suite-v1.5.sqlite3')
print(int(p.stat().st_mtime) if p.exists() else 0)
PY
)
curl -fsS http://127.0.0.1:8790/api/health >/dev/null
curl -fsS http://127.0.0.1:8790/api/status >/dev/null
after=$(python3 - <<'PY'
from pathlib import Path
p=Path('runtime/suite-v1.5.sqlite3')
print(int(p.stat().st_mtime) if p.exists() else 0)
PY
)
echo "sqlite_mtime_before=$before after=$after"
```

For Postgres, inspect whether reads change only allowed runtime samples/logs and not product tables. A future approved check should use table-level row-count snapshots before/after read-only endpoints.

### Source-lane evidence checks without raw chat output

```bash
python3 - <<'PY'
import json
from pathlib import Path
p=Path('suite-data-gate.json')
gate=json.loads(p.read_text())
for lane_id, lane in gate['root_items']['palimpsest']['lanes'].items():
    print(lane_id, 'state=', lane.get('state'), 'files=', len(lane.get('materialized_files', [])))
PY

python3 - <<'PY'
from pathlib import Path
root=Path('palimpsest/private/palimpsest-rag/index/assistant-usage/v2')
latest=root/'latest.json'
print('assistant_usage_latest_exists=', latest.exists(), 'bytes=', latest.stat().st_size if latest.exists() else 0)
# Do not print raw messages. Only structural top-level keys/count-ish metadata.
if latest.exists():
    import json
    data=json.loads(latest.read_text())
    if isinstance(data, dict):
        print('top_level_keys=', sorted(data.keys())[:30])
PY
```

### No raw private chat bodies committed

```bash
git ls-files | grep -Ei '(^|/)(conversations|chatgpt|claude).*\.json$|assistant-usage/.+\.json$' || true
git grep -nE '"mapping"|"chat_messages"|"messages"' -- ':!agent-ops/MISTAKES.md' ':!agent-ops/insultbench.md' ':!agent-ops/canonical-edits/suite-edit-log.jsonl' || true
```

Any hits must be reviewed before claiming the repo is clean. Counts, IDs, hashes, and redacted evidence are acceptable; raw full private chat bodies are not.

## Definition of good enough

A table/lane is robotics-and-AI-level usable only when:

- It has stable IDs at the source, parent item, and lane/materialization levels.
- It has timestamp coverage and source watermarks.
- It can be pulled by machine without opening the UI.
- It exposes p50/p95/max route latency and query latency where applicable.
- It exposes table row count, size, and join/orphan health.
- It exposes source-lane lag, last success/failure, bytes/rows in/out where available, and completeness grade.
- It can degrade one source lane without blocking other lanes.
- It does not fake bandwidth or completeness when the source does not provide it.
- It keeps private raw bodies out of GitHub.
- It stays small enough that a human can inspect it without needing a second database to understand the first database.
