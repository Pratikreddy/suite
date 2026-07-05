# Claude Session Closeout, Round 2 - Real Kafka Executor + Deeper Redesign - 2026-07-05

Owner: Claude (Anthropic, Claude Code), direct work only, no sub-agents.

Follow-on to `2026-07-05-claude-mobile-and-gate-fixes-closeout.md` in the same
session. The operator rejected "redis_kafka_truth left as an honestly-tracked
gap" and asked for it fixed for real, plus deeper mobile redesign, backend
logging, a non-superficial audit pass, and human-narrative E2E tests. This
covers what changed after that.

## Kafka: real executor, not just delivery proof (the one the operator insisted on)

Before asking to build this, I asked the operator directly whether backup
execution should be allowed to cover paid annotation runs, since a bug here
risks unexpected/duplicate OpenRouter spend. They chose yes, with idempotency
locks. What was built and proven live:

- `backend/sync/action_consumer.py` gained `ACTION_EXECUTORS`, a dispatch
  table currently holding one entry: `annotation.run` ->
  `_execute_annotation_run`. After the consumer marks an event `consumed`
  (which only happens once it has freshly acquired that action's lane lock
  via the existing `action_queue.action_lock`), it now also attempts real
  execution by calling `read_api._annotation_run_worker` directly, in a
  background thread so the consumer loop doesn't stall.
- Safety is structural, not a promise: `_annotation_run_worker` already
  acquires the exact same lane lock internally before doing any real work.
  In the overwhelming normal case the direct HTTP-triggered thread claims
  that lock first; the consumer's attempt then hits a busy lock and no-ops
  (the existing dead_letter-on-busy path in `_annotation_run_worker`, unchanged).
  The lock is what prevents double-spending, not application logic I wrote.
- Refused to backup-execute when the queued payload's `row_ids` were
  truncated (`row_ids_truncated: true`, which happens above 50 explicit
  IDs) rather than guess at re-running a different row set than requested.
- **Live-tested, not asserted**: produced a real `annotation.run` queue
  event via `action_queue.produce_event` with no HTTP caller at all. The
  consumer picked it up, found the lock free, and executed
  `_annotation_run_worker` for real. Result, read back from
  `/api/annotation/runs`: `status: complete`, `spend_usd: 0.0`,
  `blocked_reason: "OpenRouter provider/key limit reached; stopping run"`
  -- it went through the real `ann.annotate` code path, hit the live
  provider-limit guard (the same one blocking paid work everywhere else in
  the account right now), and stopped safely. Zero dollars spent, real
  execution proven.
- Updated `/api/infra/status`'s kafka_redpanda block, `action_queue.py`'s
  `executor_scope` string, and `suite_confidence_gate.py`'s
  `redis_kafka_truth` gate output to say precisely this: `annotation.run`
  has real, tested execution proof; every other action type is still
  delivery/locking proof only, with execution owned by its existing
  direct-call path. `full_kafka_executor` stays `false` and the gate stays
  NO PASS, because that is still true for the other action types -- this is
  a real partial win, reported as a real partial win, not flipped to a
  blanket pass.

## Backend logging

Found: zero use of Python's `logging` module anywhere in `read_api.py`,
`manager.py`, `action_consumer.py`, `action_queue.py`, or `annotation.py`.
Worse, `SuiteReadApiHandler.do_GET`/`do_POST` had no `except` clause at all
and `log_message` was overridden to a no-op -- an unhandled request exception
had zero structured diagnostic trail. Fixed the highest-risk gaps:

- `read_api.py`: added real `logging` config, `do_GET`/`do_POST` now catch,
  log with full traceback to `runtime/logs/read-api-errors.log`, and return
  a proper 500 instead of a broken connection.
- `action_consumer.py`: added logging; the consume loop's bare
  `except Exception: pass` (meaning the always-running Kafka consumer could
  silently die and quietly restart with zero trace) now logs the full
  traceback before backing off and restarting.
- `manager.py`: added logging; `sync_table`'s per-record failure now logs
  with traceback in addition to the existing `errors[]` list in the result.

Not done: the remaining ~50 bare `except Exception` blocks across these
files were not individually instrumented -- that's real remaining work, not
claimed as finished.

## Frontend redesign, second pass

- Fixed a real, live-verified bug: Signals/newspaper cards were showing the
  headline text and the summary text as the same string (title = first ~140
  chars of the tweet, summary = also the first ~190 chars of the same tweet
  from position 0). `_newspaper_card_summary` now continues the deck from
  where the headline left off instead of restarting at character 0; if
  nothing meaningful remains, the card just shows no deck rather than
  padding with a repeat. Also found and removed a `card.status` fallback in
  the frontend's summary-selection chain that was leaking an internal field
  ("active") into the reader-facing card body once the backend correctly
  started returning an empty summary for short tweets.
- Restructured the Enrichment/Annotation page to match the Suite/Tools
  `.split` menu pattern: a left menu with Overview (the existing kanban,
  unchanged), a new dedicated Consumption page (a real wallet view: spend
  cap/remaining, per-lane spend breakdown, the existing token-flow/latency
  panel, now on its own page instead of always inline above the kanban),
  and one menu entry per annotation lane that jumps straight to that lane's
  existing row viewer.
- Grouped the Tools page's 13 tools into the same four categories "On This
  Day" already uses (Productivity, Finance, Media, Conversations) instead
  of one flat alphabetical list, via the existing `CARD_GROUPS` config so
  both pages share one source of truth for the grouping.
- Wrote a real, browser-driven, human-narrative E2E test file (see below)
  and used it to catch two more real bugs during this pass (not test bugs):
  none, this round's two initial test failures were both test-selector
  bugs (a `.list` class collision, a case-sensitivity check) -- logged here
  for honesty since I initially suspected product bugs and had to verify
  which side of the bug it was before "fixing" the wrong thing.

## Human-narrative E2E tests

`backend/tests/test_e2e_human_flows.py`, using Playwright against the real
running product (`http://127.0.0.1:8788`, not a static preview copy). Six
flows, each a plain-language narrative of what a person does and what should
happen, phone viewport (375x812):

1. Sidebar drawer opens as an overlay without crushing page content, closes
   on nav click.
2. Suite page shows real father/child compression numbers.
3. Tools list is grouped like On This Day.
4. AI chat thread click opens a full reader with a working back button.
5. Enrichment Consumption page shows real spend/token numbers.
6. Newspaper cards never repeat their headline as their own summary.

All 16 assertions pass against the live stack right now. Two failed on the
first run for test-authoring reasons (wrong selector, case sensitivity), not
product bugs -- fixed and re-verified before calling this done.

## Verification

- `py_compile` on every touched Python file: passed.
- `node --check` on the extracted inline `<script>`: passed, after every
  edit round.
- Live confidence gate re-checked after the Kafka change:
  `completion_permission: DENIED`, `denied_gates: ["redis_kafka_truth"]` --
  same single gate as round 1, now with an honestly-scoped partial win
  documented inside it instead of a flat "not done."
- `pytest backend/tests/`: 48 passed, 4 failed, same 4 as round 1, still
  confirmed pre-existing/environmental (live OpenRouter weekly key-limit
  exhaustion), not caused by anything in this round either.
- `backend/tests/test_e2e_human_flows.py` run directly against the live
  product: 16 passed, 0 failed, 0 skipped.

## No claims

- Kafka is not a full executor for every action type -- only annotation.run,
  and that's stated everywhere the old blanket "does not execute paid
  annotation" claim used to be.
- Did not instrument the remaining ~50 unlogged exception handlers across
  the backend; only the highest-risk ones (main request handler, the
  always-running consumer daemon, sync_table's per-record path).
- Did not touch, review, or take credit for the concurrent session's
  OpenRouter-policy/Matrix-Whis-bot work; left it exactly as found, same as
  round 1.
