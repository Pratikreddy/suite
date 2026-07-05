# Agent Skimping And Live Gate Audit - 2026-07-05

Owner: Claude (direct investigation, no sub-agents, live system checks against the
running read-api on `127.0.0.1:8790` plus repo/history review)

Requested by operator: an honest accounting of where agents took shortcuts,
shipped scaffolding as if it were done, or let "gates" (wallet, Kafka, Redis,
father/child, data-type contracts) pass things through without real checks.

This is not a rehash of `agent-ops/MISTAKES.md` (which already tracks this
culture well and should keep being used). This is today's live state, checked
against the actual running system, not against old claims.

## Headline finding

`GET /api/confidence-gate?cache=bypass` right now returns:

```
"completion_permission": "DENIED"
"denied_gates": [
  "palimpsest_children_tie_out",
  "father_search_compression",
  "mother_registry_metadata",
  "palimpsest_compressed_projection",
  "api_source_contract",
  "redis_kafka_truth",
  "annotation_metadata_labeling_versioning"
]
```

7 of the project's own confidence gates are failing right now, live, on the
running system. This is not historical - it is the current state as of this
audit. It directly confirms the operator's complaint: new data types (`gmail`,
`google`) were added in the last two days and broke contracts that were
previously passing, and nobody re-ran the gate to notice.

## Finding 1 - New data types added without registering in the tie-out contract

`palimpsest_children_tie_out` gate: `status: "NO PASS"`,
`kind_mapping_covers_all_child_tables: false`,
`unknown_kinds: ["gmail", "google"]`.

The `gmail` (6,469 rows) and `google` (11 rows) child tables were added
recently (per `git log`, alongside the Gemini/OpenRouter annotation work) but
were never added to the kind-mapping tables in
`backend/tools/suite_confidence_gate.py` (the `CHILD_TABLE` / kind-to-table
dicts around lines 37-49 and 153-165). The father/child tie-out still computes
correctly by accident (`tie_out_exact: true`, `fathers_without_children_total:
0`), but the gate that is supposed to prove every child table is accounted for
now silently excludes two entire data types from its own coverage check.

This is the exact failure mode the operator described: **there is no
standardized, enforced path for adding a new data type. Every new lane is
wired into some subset of read_api.py, the gate script, the schema, and the
frontend by hand, and it is easy to add it to the parts that make the UI work
while skipping the parts that make the gate honest.** This was already
diagnosed in detail two days ago in
`agent-ops/reports/2026-07-03-data-type-hierarchy-state-and-consolidation-plan.md`,
which proposed a per-lane `contract.py` file as the fix. That plan was piloted
for exactly one lane (`meetings`) and never carried to `gmail`/`google`, which
were added afterward through the old ad hoc path anyway. **The standardization
plan existed, was correct, and was not followed for the very next data types
added after it was written.**

## Finding 2 - Father search-text compression is failing for 2 of 12 lanes, live

`father_search_compression` gate: `status: "NO PASS"`,
`failed_kinds: ["communication", "finance"]`.

- `communication`: `empty_pct: 75.0` against a `max_empty_pct_allowed: 5` -
  three out of four communication father rows have no compressed search text
  at all.
- `finance`: `empty_pct: 2.2` against `max_empty_pct_allowed: 2` - a narrow
  miss, but a miss.

This gate exists specifically to answer the operator's question: "how many
child rows actually get compressed into the father row, and is that
compression real or just an empty column next to a correct id." Right now,
for communications, it is mostly not real. This is exactly the gap the
operator flagged: the UI shows row counts but never shows whether the
father-row compression behind those counts is actually populated, and it turns
out for one full lane it mostly isn't.

## Finding 3 - Aichats mother/projection integrity regressed after being "fixed"

`mother_registry_metadata` gate: `bad_tables: ["aichats"]`.
`palimpsest_compressed_projection` gate: `failed_tables: ["aichats"]`.

The 2026-07-03 report documented this exact failure, ran a backfill
(`backend/sync/manager.py backfill-mother --table aichats`), and verified
"zero missing mother metadata" and "zero orphan rows" as of that date. Two
days and one aichats-adjacent feature (Gemini/OpenRouter annotation routing,
commit `d50c3ad`) later, the same table is failing the same two gates again
live. **The backfill was a one-time patch, not a durable contract.** Nothing
in the aichats write path enforces mother-metadata registration at write time,
so every new batch of aichat rows silently re-opens the same hole. This is a
textbook case of an agent doing real, verified work, calling it done, and the
underlying defect reappearing days later because the fix addressed the
symptom (the backlog of bad rows) and not the cause (no gate at write time).

## Finding 4 - A label string drifted out of sync with the gate that checks it

`api_source_contract` gate: `status: "NO PASS"`, `failed: ["father:activities",
"father:activity_index", "father:newspaper", "father:annotation_overview"]`.

Looking at the gate code (`backend/tools/suite_confidence_gate.py:377-409`),
the check is:

```python
"pass": code == 200 and payload.get("source_label") == "source: palimpsest father",
```

The live API responses for all four "father" product routes
(`/api/palimpsest/activities`, `/api/palimpsest/activity-index`,
`/api/search/newspaper`, `/api/annotation/overview`) now return
`"source_label": "source: father"` - a shorter string, missing the word
"palimpsest". All four routes are functionally fine (HTTP 200, real data), but
a wording change on one side (the API) was never reconciled with the exact
string the gate checks on the other side. **This is not a data bug, it is a
process bug**: two files encode the same contract as a literal string, in two
places, with nothing forcing them to agree. This is the smallest, cheapest
possible instance of the "no standardized way to add/change something without
breaking something else" complaint, and it happened on a routine UI wording
pass, not a risky change.

## Finding 5 - Kafka has been "almost done" for at least a week, honestly, but is still not done

`redis_kafka_truth` gate: `kafka_redpanda.full_kafka_executor: false`,
`missing_for_full_gate: "Long-running Kafka/Redpanda consumer is running, but
full action execution remains false; the consumer proves broker
delivery/locking and does not execute paid annotation or mutate Palimpsest
truth."`

To the team's credit, `agent-ops/MISTAKES.md` has been saying this exact thing
in almost these exact words since at least 2026-06-30 (lines 727-993 contain
at least ten separate, dated entries all repeating "do not claim Kafka is
done because Redpanda is reachable"). Nobody overclaimed this one recently.
But it also means: **the operator's ask ("Kafka has to be used for all of
this for event management") has been a known, named, open gap for a week**,
and the actual remaining work (a real consumer that executes actions and
mutates Palimpsest truth, with retry/DLQ semantics) has not moved from
"producer/heartbeat proof" to "executor" in that time. This is not a
skimping/dishonesty problem - the honesty here is good - it is a
prioritization problem: the same "not done yet" item has been re-verified as
still-not-done many times instead of being finished.

## Finding 6 - Annotation surfaces are not reading from the father table, contradicting the product rule

`annotation_metadata_labeling_versioning` gate:
`overview_reads_palimpsest_father: false`, `rows_read_palimpsest_father:
false`, `telemetry_reads_palimpsest_father: false`, `packet_preview_ready:
false`, `x_v1_row_visible: false`.

The operator's stated rule is "the UI only and only reads from the father
table unless and only when it's absolutely necessary, and child-table reads
must say so explicitly." The annotation surfaces fail this outright, live,
right now - `/api/annotation/overview` and the annotation rows/telemetry
routes are not reading from palimpsest father. Combined with Finding 4 (the
label string drift on the *other* four father routes), the father-first rule
has effectively no live, passing proof anywhere in the product today.

## Finding 7 - X recapture: a real, well-diagnosed incident of shipping past a failing smoke test

This one is already well documented in
`agent-ops/reports/2026-07-04-x-recapture-latency-heat-report.md` and is worth
repeating here because it is the clearest single example of "skimping" the
operator described (the "one button automation" with high latency):

- The real fix (batched browser extraction, commit `0a74814`) worked: 12/12
  posts, 0 failures, 4.34s/post.
- It was immediately followed by a concurrency/lifecycle rewrite (commit
  `21cdd31`) that was tested with an 8-post smoke (2 succeeded, 6 failed) and
  a 12-post smoke (9 succeeded, 3 failed) - **both failing smoke runs were not
  treated as blockers** - and then run at full scale anyway.
- The full run recaptured 373 of 1,550 queued posts (24%), with 1,176 of those
  "failures" actually being one systemic cause (`Page.goto: Target page,
  context or browser has been closed`) miscounted as 1,176 independent
  per-post failures.
- Combined actual distinct coverage across both attempts: 491/1,550 posts,
  31.7%, with 86% of the second run's work being redone work from the first
  run, because there is no resume/checkpoint logic at all.
- Root cause is named plainly in that report: "Bad smoke results were not
  treated as blockers." That is a shortcut, named honestly after the fact, but
  taken nonetheless.

## What is NOT a skimping finding (fair accounting)

To keep this honest in both directions:

- The annotation **spend cap gate is real and enforced**, not a stub.
  `backend/children/_shared/annotation.py:2349-2363` checks the run budget and
  the global cap before every single row, appends a `run_blocked` ledger
  event, and breaks the loop - it does not soft-fail or continue past a
  breached cap. `cap_ok()` and `spend_cap_usd()`
  (`annotation.py:3420-3480`) are simple and correct. If "wallet" as a token
  gate means this spend cap, it is one of the better-built gates in the
  codebase, not one of the worse ones.
- The Kafka/Redis honesty culture in `MISTAKES.md` (Finding 5) is a genuine
  positive pattern worth preserving: every single entry refuses to claim
  completion prematurely. The problem there is velocity, not honesty.

## Root cause common to Findings 1, 3, and 4

All three are the same shape: **a fact about the system is encoded in more
than one place (a kind-mapping dict, a mother-metadata backfill, a literal
source-label string), and nothing forces the copies to stay in sync when one
side changes.** The 2026-07-03 consolidation plan named this correctly and
proposed a single per-lane contract file as the fix. It should be finished,
not re-diagnosed. Concretely, that means:

1. Register `gmail` and `google` in every kind-mapping table that currently
   enumerates child tables by hand (starting with
   `backend/tools/suite_confidence_gate.py`), or better, generate that mapping
   from `backend/mother/schema.py` / the lane contracts instead of retyping it.
2. Reconcile the `source_label` string in `backend/api/read_api.py` with the
   literal string the gate checks in
   `backend/tools/suite_confidence_gate.py`, and pull both from one shared
   constant so they cannot drift again silently.
3. Turn the aichats mother-metadata backfill into a write-time invariant
   (every aichats write registers mother metadata as part of the write, not
   as a periodic manual repair) rather than re-running the same backfill
   command every time it is next noticed.
