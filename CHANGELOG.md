# Changelog

All notable changes to this project are logged here, newest first. Each
entry names which agent/session made the change so work stays attributable
across concurrent agent sessions. See `agent-ops/reports/` and
`agent-ops/AGENT_OPS.md` for full detail behind any entry.

## 2026-07-05, round 3 - Claude (Anthropic, Claude Code)

Full detail: `agent-ops/reports/2026-07-05-claude-round3-lanes-diagrams-sweep-closeout.md`.

- Lane direction contract enforced in the confidence gate: every source lane
  fixed to a real child table, every consumption lane fixed to the palimpsest
  father, all with registry ids (54 source + 44 consumption lanes, 0
  violations, PASS live).
- Diagram-first architecture docs generated from LIVE data by the new
  `backend/tools/suite_diagram_export.py`: Mermaid (system + 4 group
  diagrams), Graphviz .dot, and self-contained HTML — every element carries a
  completion score; child→father fold ratios shown per table; JSON snapshot
  alongside for day-over-day diffs.
- 245 GitHub repos mined from the operator's own tweets (x table
  `github_repo` rows), ranked against the personal-data-OS problem; 6 Tier-1
  repos shallow-cloned to `vendor/investigations/` (gitignored) with the ONE
  part-to-take named for each.
- Today's full sweep codified as a repeatable project skill
  (`.claude/skills/suite-sweep/SKILL.md`) so small agents can run it daily.
- Verified at close: only `redis_kafka_truth` gate still denied (honest
  Kafka partial); tests 48/52 passing with the same 4 pre-existing
  environmental failures; phone UI confirmed rendering (blank screen fixed).

## 2026-07-05, round 2 - Claude (Anthropic, Claude Code)

Follow-on the same day after the operator rejected leaving Kafka as a
tracked-but-not-fixed gap. Full detail:
`agent-ops/reports/2026-07-05-claude-round2-kafka-executor-and-redesign-closeout.md`.

- Kafka is now a real executor for `annotation.run` specifically (not just
  delivery/locking proof): `backend/sync/action_consumer.py` will actually
  execute a queued annotation run as a lock-safe backup if the direct-call
  path never claimed it. Live-tested with no HTTP caller involved: the
  consumer picked it up, ran the real code path, spent $0.00, and was
  correctly stopped by the live provider-limit guard. Every other action
  type is still delivery-proof only, and the confidence gate says so
  explicitly now instead of a blanket "does not execute."
- Added real backend logging: `read_api.py`'s request handler had no
  `except` clause at all (an unhandled exception left zero trace); it and
  the always-running Kafka consumer's main loop now log full tracebacks
  instead of silently swallowing.
- Fixed a real newspaper bug: card summaries were always the headline text
  repeated from character 0. Summaries now continue past the headline or
  show nothing, never a duplicate.
- Enrichment/Annotation page restructured with a Suite/Tools-style menu,
  including a new dedicated Consumption (wallet) page.
- Tools page grouped into the same categories On This Day already uses
  (Productivity, Finance, Media, Conversations).
- Added `backend/tests/test_e2e_human_flows.py`: real Playwright-driven,
  human-narrative end-to-end tests against the live product, phone
  viewport. 16/16 passing.

## 2026-07-05 - Claude (Anthropic, Claude Code)

Mobile-responsive redesign of `frontend/suite.html` plus fixes for every
fixable finding from a live confidence-gate audit and the 2026-07-04 X
recapture incident. Full detail:
`agent-ops/reports/2026-07-05-claude-mobile-and-gate-fixes-closeout.md`.

### Fixed
- Confidence gate: 7 of 8 previously-failing live gates now pass
  (`palimpsest_children_tie_out`, `father_search_compression`,
  `mother_registry_metadata`, `palimpsest_compressed_projection`,
  `api_source_contract`, `annotation_metadata_labeling_versioning`). Only
  `redis_kafka_truth` remains open (full Kafka executor is a multi-day build,
  not a same-session patch).
- `gmail`/`google` child tables registered in the gate's kind-mapping and
  father-search-compression thresholds (added in the last two days, never
  wired into the gate).
- Father `search_text` compression: `gmail`/`google` were 100% empty,
  `communications`/`finances` had regressed after new rows landed post-backfill.
  Backfilled and made durable -- `manager.sync_table()` now refreshes
  `search_text` after every sync instead of relying on a manual CLI re-run.
- Aichats mother-registry metadata: a second, bespoke write path
  (`aichats/sync.py::upsert_aichat_rows`) bypassed the generic
  `manager.upsert_child()` mother-metadata attachment. Fixed at the write
  path, not just backfilled again.
- `api_source_contract` / `annotation_metadata_labeling_versioning` label
  drift: the gate's expected `source_label` string had gone stale against
  `read_api.py`'s actual constant. Gate now imports the constants directly
  instead of holding its own copy.
- X recapture pipeline (`backend/children/x/twitter/.../scraper.py`,
  `db.py`, `cli.py`): added resume semantics (skip posts recaptured within
  the last 12h by default), a browser/context-death detector that aborts
  the run instead of miscounting one crash as hundreds of per-post
  failures, a consecutive-failure kill switch, and lowered the default
  worker count 4 → 2.

### Changed (frontend/mobile)
- Sidebar nav on phone widths is now a real overlay drawer with a backdrop,
  not a grid column that crushed content to ~50% width when expanded.
- Fixed two conflicting `@media(max-width:1000px){.split{...}}` rules that
  silently kept the Tools list+content pane side-by-side (never stacking)
  all the way down to phone width.
- Fixed a systemic bug across shared layout classes (`.layout`, `.split`,
  `.finance-layout`, `.grid4/.grid3/.grid2`, `.layout.ai-chat-layout`): a
  bare `1fr` grid track instead of `minmax(0,1fr)` let intrinsic-min-width
  children force layouts wider than the viewport.
- Fixed several inline `style="grid-template-columns:..."` attributes that
  bypassed the responsive stylesheet entirely (RAG collections table, Suite
  page ledger/service-uptime strips).
- RAG page: added a phone-width stack for the 3-column retrieval layout, and
  fixed a `float:right` heading label that garbled into single-character
  wrapped text at narrow widths.
- AI chat and other list+detail source-tool panels: selecting an item on
  phone now hides the list and shows a full-width detail view with a
  "← Back" button, instead of just stacking list-above-detail.
- Suite page: father/child compression is now shown live, per table and in
  aggregate (e.g. "570,915 total child rows across 15 tables compress into
  28,736 father rows"), backed by a new `compression` field in
  `/api/status?counts=1` computed from Postgres, not estimated.

### Not done (left open, not claimed)
- Kafka/Redpanda full action executor (retry/DLQ, paid-annotation execution).
- X recapture fast/full/failed-only mode split; richer failure diagnostics
  (screenshot-on-failure, Chrome PID/memory capture).
