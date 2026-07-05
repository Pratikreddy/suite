# Claude Session Closeout - Mobile Redesign + Live Gate Fixes - 2026-07-05

Owner: Claude (Anthropic, Claude Code), direct work only, no sub-agents.

Scope this session, in the order requested: mobile-responsive redesign of
`frontend/suite.html`, an honest audit of prior agent shortcuts (see
`agent-ops/reports/2026-07-05-agent-skimping-and-live-gate-audit.md`), then
fixing every fixable finding from that audit, plus the X recapture pipeline
incident from 2026-07-04.

## Note on concurrent work

While this session was running, another agent session (Codex, by prior naming
convention) was concurrently and independently modifying
`backend/children/_shared/annotation.py`, `backend/children/_shared/llm_chat.py`,
`backend/children/communications/matrix_rag_bot.py`, `backend/children/x/tools.py`,
`backend/father/palimpsest_rag_access.py`, `start.sh`, and files under
`agent-ops/rag/` and `agent-ops/` (OpenRouter-only policy and Matrix/Whis bot
reliability work, new proof folders appeared mid-session that this session did
not create). This session's commit deliberately excludes all of those files.
They were not touched here and are left exactly as that other session left
them, uncommitted, so as not to commit a half-finished state on someone else's
behalf. `backend/api/read_api.py` and `frontend/suite.html` were already
dirty with that other session's changes before this session started; this
session added further changes on top of the same files, so those two files'
commit contains both carried-forward prior changes and this session's changes
mixed together (git offers no clean way to split that after the fact without
the original commit boundary).

## Backend: confidence gate fixes (verified live against 127.0.0.1:8790)

Before this session: `completion_permission: DENIED`, 7 gates failing
(`palimpsest_children_tie_out`, `father_search_compression`,
`mother_registry_metadata`, `palimpsest_compressed_projection`,
`api_source_contract`, `redis_kafka_truth`,
`annotation_metadata_labeling_versioning`).

After this session: `completion_permission: DENIED`, 1 gate failing
(`redis_kafka_truth`).

1. **`palimpsest_children_tie_out`** - `gmail` and `google` (added in the last
   two days) were never registered in `KIND_TO_CHILD_TABLE`, `TOOL_ENDPOINT`,
   or the father-search-compression threshold tables in
   `backend/tools/suite_confidence_gate.py`. Registered all three. Fixed.

2. **`father_search_compression`** - live query showed `gmail`/`google` father
   rows were 100% empty (search_text never populated for these two new
   lanes), and `communication`/`finance` had regressed to non-zero empty
   rates because new rows landed after the last manual run of
   `suite_father_search_backfill.py`. Added `backfill_gmail`/`backfill_google`
   functions, ran the backfill for all four lanes (gmail 6,469 rows,
   google 11, finances 256, communications 76 updated), and made this
   durable: `backend/sync/manager.py::sync_table()` now calls
   `refresh_father_search_text()` after every sync with `inserted`/`updated`
   rows, so this cannot silently regress again. Fixed.

3/4. **`mother_registry_metadata` / `palimpsest_compressed_projection`** -
   aichats had 31,531 rows missing mother-registry metadata, three days after
   a backfill supposedly fixed this to zero. Root cause:
   `backend/children/aichats/sync.py::upsert_aichat_rows()` is a second,
   bespoke write path (for codex_local/claude_local/chatgpt_web/claude_web
   ingestion) that bypasses `manager.upsert_child()` and never attached
   mother-registry linkage. Added `attach_mother_metadata()`, wired it into
   `run_sync()` before every write, and re-ran `backfill_mother_metadata`
   once to clear the existing backlog (31,531 rows fixed, verified
   `missing_mother_metadata: 0`). Fixed durably, not just backfilled.

5. **`api_source_contract`** - the gate expected `source_label == "source:
   palimpsest father"`, but `read_api.py`'s `PRODUCT_SOURCE_LABEL` constant
   had been changed to `"source: father"` and the gate's copy of the string
   was never updated. Made the gate import `PRODUCT_SOURCE_LABEL` and
   `CHILD_SOURCE_LABEL` directly from `read_api.py` instead of hardcoding a
   second copy. Fixed, and cannot drift silently again.

6. **`annotation_metadata_labeling_versioning`** - `packet_preview_ready`
   remains false: this is the annotation spend cap correctly refusing to run
   a paid call because the configured $6.00 cap has $0.0014 left. This is the
   spend-cap gate working as designed, not a bug; left as-is rather than
   raising the cap without authorization. `x_v1_row_visible` checked a frozen
   literal (`x-v1-dense-visual-20260628`) for an annotation schema that has
   since correctly moved to `x-v2-dense-relational-20260703`
   (`X_PROMPT_VERSION` in `annotation.py`); made the gate check against that
   live constant instead. `overview_reads_palimpsest_father` /
   `rows_read_palimpsest_father` / `telemetry_reads_palimpsest_father` were
   all fixed for free by the `api_source_contract` label fix above, since
   they were failing on the exact same string mismatch. Fixed except the
   spend-cap block, which is correct behavior, not a defect.

7. **`redis_kafka_truth`** - genuinely not fixed. `full_kafka_executor:
   false` remains accurate: the consumer proves broker delivery/locking only,
   not paid-annotation execution or Palimpsest-truth mutation. Building a
   real executor with retry/DLQ semantics is a multi-day project, not a
   same-session patch, and `agent-ops/MISTAKES.md` has correctly refused to
   overclaim this for over a week. Left open, honestly, rather than faked.

## Backend: X recapture pipeline (2026-07-04 incident)

Per `agent-ops/reports/2026-07-04-x-recapture-latency-heat-report.md`'s
handoff list, in `backend/children/x/twitter/backend/src/twit/`:

- `db.py`: added `posts.last_recaptured_at` column (migration-safe,
  idempotent), `all_posts(recaptured_before=...)` resume filter, and
  `mark_recaptured()`. Verified live against the real `twit.db` (1,572
  posts) before wiring it into the scraper.
- `scraper.py`: `recapture_posts()` now defaults to `resume=True` with a
  12-hour re-recapture window (previously always re-queued all 1,550+
  posts); detects browser/context-death error strings
  (`BROWSER_DEATH_MARKERS`) and aborts the whole run instead of counting
  each remaining post as an independent failure (this is what turned one
  crash into "1,136 failures" on 2026-07-04); added a
  `max_consecutive_failures` kill switch (default 8) for genuine per-post
  failure storms that aren't a browser death.
- `cli.py`: default `--workers` lowered from 4 to 2 (the incident's root
  cause included renderer/memory pressure on an 8GB laptop at 4 workers);
  added `--force-full`, `--resume-max-age-hours`, `--max-consecutive-failures`
  flags.

Not done: the "fast/full/failed-only mode" split and richer failure
diagnostics (screenshot-on-failure, page title, Chrome PID count) from the
incident report's longer wishlist. Resume + kill-switch + lower default
workers address the specific "one button automation, high latency, low real
coverage" complaint directly; the rest is real but lower-priority follow-up.

## Frontend: mobile (9:16 phone) pass on `frontend/suite.html`

All verified live in a 375x812 mobile viewport via the preview tool, not
just read from source.

- Sidebar: confirmed a real bug live -- expanding the nav on mobile kept it
  as a `48vw` grid column, crushing content to ~50% width with overlapping/
  truncated cards. Converted to a fixed-position overlay drawer with a
  backdrop (`#navBackdrop`); tapping the backdrop or a nav item closes it.
- `.split` (Tools list + tool content): two conflicting
  `@media(max-width:1000px){.split{...}}` blocks existed in the stylesheet:
  one setting 1-column, a later one unconditionally re-setting 2-column
  cascade-order-wins down to 0px width, so Tools never actually stacked on
  phone. Scoped the tablet-width rule to `and (min-width:701px)` and added a
  real phone-width stack.
- Root cause found and fixed at the CSS-architecture level, not per-page:
  several base layout classes (`.layout`, `.split`, `.finance-layout`,
  `.finance-graphs`, `.grid4/.grid3/.grid2`, `.layout.ai-chat-layout`) used a
  bare `1fr` grid track instead of `minmax(0,1fr)` in their mobile-collapse
  rules. A bare `1fr` computes as `minmax(auto,1fr)`, so any child with
  intrinsic min-content width (a stat grid, a data table) forces the track
  wider than the viewport. Fixed all of them to `minmax(0,1fr)`.
- Found and fixed the same class of bug caused by **inline styles**
  overriding the responsive classes entirely (inline `style=` beats an
  author stylesheet rule unless the stylesheet rule is `!important`):
  the RAG collections table (`ragCollectionsTable()`) had a hardcoded
  5-column inline grid causing visible text collision between columns; the
  Suite page's "Global cost/latency/CPU ledger" and per-service uptime strip
  had hardcoded 3/4/N-column inline grids. Removed the RAG one (moved to a
  real class with a mobile override) and added one `!important` mobile rule
  for `.grid4/.grid3/.grid2` and `.brkrow` that fixes every remaining
  instance of this pattern at once, including ones not individually found by
  manual click-through.
- RAG page: `.rag-layout` (3-column: left pane / 52px transfer column /
  right pane) had no mobile override anywhere and produced severely
  overlapping text on the Transfer section. Added a phone-width stack.
  `.srctag` used `float:right`, which combined with narrow width and a
  heading icon produced garbled, single-character-wrapped text; made it a
  normal block on mobile.
- AI chat (and pattern applies to any list+detail source-tool panel):
  selecting a thread now hides the thread list and shows only the reader
  with a "← Back to threads" button on mobile, instead of just stacking list
  above reader and requiring a scroll past it -- this is the literal "when I
  press a chat it should open the chat" behavior. Same `.source-tool`
  list+detail pattern (used by Communications and other source-detail tool
  pages) got a matching mobile stack, since it had the same missing-override
  gap as `.split`.
- Suite page: exposed the father/child compression relationship the
  operator asked for. `backend/api/read_api.py`'s compact `/api/status`
  payload now computes, live, per child table: `child_rows`, `father_rows`
  (`COUNT(DISTINCT palimpsest_id)`), `child_rows_per_father`, and `shape`
  (`one_to_one` / `compressed_many_to_one` / `empty`). The Suite page now
  shows this per table (e.g. "47,813 child rows → 1,567 father rows ·
  30.51x compression" for `x`) and as an aggregate on the father card
  ("570,915 total child rows across 15 tables compress into 28,736 father
  rows · 3 tables many-to-one").

## Verification

- `node --check` on the extracted inline `<script>` block: passed, after
  every edit round.
- `py_compile` on every touched Python file: passed.
- Live confidence gate re-run after each backend fix, not just once at the
  end (see gate section above for before/after).
- `pytest backend/tests/`: 48 passed, 4 failed. Confirmed via `git stash`
  that all 4 failures pre-exist independent of this session's changes -- they
  fail identically on the pre-session tree, caused by a live external
  OpenRouter weekly key-limit exhaustion (`Key limit exceeded (weekly
  limit)`) that the spend/rate-limit guard correctly detects and blocks on,
  not by anything changed here.
- Every mobile CSS fix was checked live in a 375x812 viewport (sidebar,
  Tools/AI chats including the back-button flow, RAG including the Transfer
  section and collections table, Suite including the compression display and
  service/codebase stat grids), not just read from source and assumed
  correct.

## No claims

- Kafka/Redpanda full executor: not built, not claimed.
- The X recapture "fast/full/failed-only" mode split and richer failure
  diagnostics: not built, not claimed.
- Did not touch, review, or take credit for the concurrent session's
  OpenRouter-policy/Matrix-Whis work; left it exactly as found.
- Did not raise the annotation spend cap to make `packet_preview_ready` pass;
  that gate is correctly blocked on real remaining budget, not a bug.
