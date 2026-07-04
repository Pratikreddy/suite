# 2026-07-03 — English-as-compression + Facets plan (BUILD NOTES — pick up here if agent dies)

CEO brief (2026-07-03, verbatim intent): convert all data into **dense English as a method of
compression**; optionally also restructure into machine-readable data (tables/charts) — *he has
no use for that yet, so it stays optional*; find **a facet for everything**: commonly occurring
topics across lanes, plus **custom topics** he defines; materialize facets as **MD files** —
"every name place animal thing gets a file and its related data gets pulled into these files";
Signals rename (DONE, committed fc6e9b5/8a8fe5c); pratikr pull must keep working.

## Task list + status

| # | Task | Status |
|---|------|--------|
| T1 | Annotation prompts: `compressed_record` (English compression artifact) + `facet_candidates[]` on every lane | DONE (this commit) |
| T2 | Facet builder: scan palimpsest annotations → one MD file per facet + index + custom topics | DONE (this commit) |
| T3 | Signals rename + rotation fix | DONE previously (commits 8a8fe5c, fc6e9b5; proofs in agent-ops/proof/2026-07-03-signals-ui/) |
| T4 | Facets API route in read_api (`/api/facets`) | NOT DONE — deliberately skipped: read_api.py has ANOTHER AGENT'S uncommitted changes; adding mine would entangle commits. Files + CLI are the v1 interface. Next agent: add GET /api/facets serving `data/father/facets/facets-index.json` once read_api tree is clean. |
| T5 | pratikr facet/topic export | NOT DONE — **blocked on CEO decision**: facet names come from private lanes (people, meetings). DO NOT export facet names to pratikr without his explicit public-safety call. The existing pratikr pull (charts/maps via `pratikr/frontend/scripts/build-public-visual-data.py`) is unaffected and keeps working. |
| T6 | Re-annotation runs so v2.1 fields actually exist on rows | NOT DONE (paid) — CEO action: Enrichment page → Enhanced column → "Re-annotate stale → v2" batches, or POST /api/annotation/run {type, select:"stale"}. Facet builder gets richer automatically as rows gain `facet_candidates`. |

## 2026-07-03 evening update (commit 894ffe1)
- **Enrichment UI now exposes the full backend** (T-extra, CEO demand): every Enhanced card has
  a "V2 ENRICHMENT" panel — live v2-current/stale/weak counts, count-labeled `↻ Stale → v2` /
  `↻ Weak` batch buttons, `Check batch (free)` (validate_only dry-run), Candidates link — plus a
  header **"🚀 Start v2 — all lanes"** master button (one confirm → one ≤50-row paid batch per
  ready lane, pending first, else stale). Verified live on :8789 preview with real counts
  (x 1,497 stale / 25 weak · charts 89/11 · maps 169/10 · meetings 15/2).
- **pratikr refresh done (charts/maps/tweets only)**: `build-public-visual-data.py` re-run
  (146 charts + 20 maps from vision annotations, 14 safety-gated, no fabricated items) and
  `build-public-tweets` re-run (1,452 tweets). pratikr tests 17/17. Re-run both after big
  annotation runs finish to pick up new visual posts.
- ⚠️ **CRITICAL for next agent/CEO**: a live paid X annotation run (997 rows, run
  `ann-x-mr1zj10x-c6aa17`) was in progress — the read API was NOT restarted, so the running
  process does **not** yet serve the v2.1 envelope fields (`compressed_record`,
  `facet_candidates`). **After the live run completes, restart the read API**
  (`kill <pid of backend/api/read_api.py>` then
  `nohup runtime/venv/bin/python backend/api/read_api.py --host 127.0.0.1 --port 8790 &`)
  BEFORE starting new v2 batches, or the compression/facet fields will be missing from outputs.

## Dense definitions (what was actually built)

### T1 — English-compression fields (backend/children/_shared/annotation.py)
Two new fields in `COMMON_ENRICHMENT_FIELDS`, defined in `PROMPT_ENVELOPE`, typed in
`_annotation_field_schema`:
- `compressed_record` (string) — ONE dense English paragraph that could REPLACE the raw record
  with minimal loss: who/what/when/where, every number, every name, outcome, why it matters.
  This is the compression artifact. Written so a later model can reconstruct the substance
  without the raw data.
- `facet_candidates[]` (array of strings) — "kind :: Name" for every proper noun worth filing
  (person, place, org, product, animal, project, event, topic). These feed the facet files
  directly; `structured extraction` beyond this stays in the existing optional `visual_data`.
No version bump: all X rows are already stale vs v2, zero extra cost.

### T2 — Facet builder (backend/father/facets.py — NEW file, self-contained)
- Reads palimpsest (Postgres or sqlite via backend.api.db) rows with non-empty annotation_json.
- Facet sources per row: `entities[]` (kind/value), `fields.facet_candidates[]` ("kind :: Name"),
  and tags (topic facets, only if they clear min-count).
- Normalizes to slugs, drops junk (len<3, pure numbers, >60 chars), min-count threshold
  (default 2, `--min-count`), cap (`--max-facets`, default 500 by count desc).
- Custom topics: `runtime/facets/topics.json` — `{"topics":[{"name":..., "include":[terms]}]}`;
  matched case-insensitively against tags + gist + search_phrases + entity values. Custom topic
  files are ALWAYS written (no min-count).
- Writes `data/father/facets/<slug>.md`: YAML-ish frontmatter (name, kinds, counts by lane,
  updated_at), item bullets grouped by lane (`date — gist — palimpsest_id — confidence`),
  top-10 co-occurring related facets (`[[slug]]` links).
- Writes `data/father/facets/INDEX.md` + `facets-index.json` (machine-readable index).
- Idempotent: full regeneration each run; stale files for vanished facets are deleted
  (only inside data/father/facets/, only files it generated — marker in frontmatter).
- CLI: `runtime/venv/bin/python backend/father/facets.py --write [--min-count N] [--max-facets N]`
  (no --write = dry-run summary only).

## Storage note
`runtime/facets/topics.json` and `data/father/facets/*` are **gitignored** (repo policy for
runtime/ and data/). The dossiers are regenerable from the database in one command; only the
code and docs are committed. First run produced 504 files (3.2 MB) from 1,770 annotated rows —
top facets: llm 266 · developer-tools 221 · github 173 · india 158 · open-source 157.

## Where the build notes live (for the next agent)
- THIS file (master).
- `AGENTS.md` — pointer added.
- `backend/father/facets.py` — header docstring repeats contract.
- `runtime/facets/topics.json` — self-documenting seed.
- Claude memory: `project_suite_x_pipeline_v2.md` + MEMORY.md index (auto-memory dir).
- Sibling doc: `2026-07-03-x-pipeline-v2-upgrade.md` (X pipeline + Signals, previous session).

## Known unknowns (explicitly NOT assumed)
- Whether facet names may appear on pratikr.com (privacy) — CEO must decide (T5).
- Whether machine-readable restructuring (tables per facet) is wanted — CEO said "idk, no use
  yet"; only `visual_data` + `metrics[]` exist, nothing new built for it.
- Which custom topics he wants first — topics.json seeded with examples he can edit.

## 2026-07-04 addendum — CEO ask: suite-wide activity metrics (NOT YET BUILT)
CEO (pre-server-migration): collect fine-grained activity metrics per job / task / tool /
source lane — wall time, CPU, memory, disk consumed, ideally power — "so easily collected to
such a fine-tuned level". First piece shipped: recapture now reports per-phase latency
(goto/extract/scroll/db) per post and in run events (commit 0a74814). Next agent: a thin
`backend/_shared/activity_metrics.py` decorator/context-manager (start/stop → wall_ms, cpu_ms
via resource.getrusage, rss delta, bytes written) that every tool entrypoint wraps, appending
to `runtime/activity-metrics.jsonl` with {job, lane, tool, run_id} keys; suite_telemetry_ledger
table already exists as a candidate sink. Disk-per-lane is one `du` sweep per run of
data/children/<lane>. Keep it boring and append-only.
