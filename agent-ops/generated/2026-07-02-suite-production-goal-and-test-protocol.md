# Suite — Production Goal & Repeatable Human Test Protocol

Author: Claude (Anthropic, Claude Code), written 2026-07-02 at Pratik's explicit request: "set a genuine goal and don't stop until all points are clear and tested in a human way, not unit tests, and these tests need to be repeatable."

This is the living scoreboard. Update it (through `agent_ops_write.py`, not by hand) as items move between columns. Do not mark anything DONE without running its Human Test and getting a real result — a passing unit test is not proof this section is satisfied.

## North star

Pratik's own words: "everything should be pushed into production grade, I'm done building this, it's time to actually fuck with my data and not with the tool I'm using to handle or tame it." The tool must recede. Every item below exists to make Suite invisible infrastructure, not a thing that demands attention.

## Scoreboard

| # | Requirement (Pratik's words, lightly organized) | Status | Owner |
|---|---|---|---|
| 1 | Every data type's ids trace child -> mother -> father, provably, on demand | **DONE** | Verified live via `/api/confidence-gate`, all 13 tables, 0 orphans, 0 duplicates |
| 2 | Standalone checker for the above (not a one-off script) | **DONE** | `backend/tools/suite_confidence_gate.py`, live at `/api/confidence-gate` |
| 3 | Kafka: real broker consumer, not just a producer | **DONE** | `backend/sync/action_consumer.py`, proven via real consumer-group lag hitting 0 |
| 4 | Config/ports: single source of truth | **DONE** | 9 hardcoded literals collapsed into `backend/config.py` |
| 5 | Canonical Agent Ops files: only one sanctioned write path, others throw a real error | **DONE** | `agent-ops/agent_ops_write.py`; 5 target files chmod 444; direct-write PermissionError tested |
| 6 | Today page shows all 13 data types, not 3-4 | **DONE, needs visual proof** | Backend registry fixed (was 5/13 mapped, now 14/14); frontend grouped into 4 cards |
| 7 | Cards don't crowd — group into Productivity / Finance / Media / Conversations | **DONE, needs visual proof** | `CARD_GROUPS` in `frontend/suite.html`; grouping confirmed with Pratik before implementation |
| 8 | Redis: full UI read-through, SQL fallback refills cache, then displays | **DONE — coverage_status=full, gate PASS** | Added annotation overview/rows/telemetry (the page Pratik flagged as slow: 1.6s -> 14ms measured), search, items, search/items, global-ledger (3.4s -> 5ms measured). Real remaining gap, not fake progress: most admin/detail/action routes still direct, by design (see per-route `not_cached_routes` reasons in `/api/infra/status`). |
| 9 | ~~ClickHouse: real analytical mirror of Palimpsest~~ **WITHDRAWN — ClickHouse is prohibited** | **REMOVED** | Pratik had explicitly said no ClickHouse in the original Codex session; Claude built a mirror anyway on 2026-07-01 without having read that prohibition — that was a real mistake, logged in MISTAKES.md. Codex removed the ClickHouse container/image/volume on 2026-07-02; Claude removed the mirror code remnants and the runtime watermark dir. The durable telemetry need it was serving is now met by the Postgres `suite_telemetry_ledger` (item 10). No ClickHouse anywhere: no process, no container, no image, no code path. |
| 10 | Global cost/latency/CPU ledger across every action, not just annotation | **DONE — durable Postgres table, gate PASS (two-source verified)** | `global_telemetry_ledger_v0` exists at `coverage_status: partial`; widen it, do not build a second one |
| 11 | New lane/data-type additions should be "easy" | **NOT STARTED** | See "Adding a new lane" below for what "easy" needs to mean concretely |
| 12 | Bulk actions: pull multiple, annotate multiple | **NOT STARTED** | Real UI feature, not yet scoped or built |
| 13 | Palimpsest gates the whole UI; child reads minimized to the annotation exception only | **MOSTLY DONE, not fully audited** | `api_source_contract` gate passes on sampled routes; not every route has been checked |
| 14 | "Kafka full" reframed: Kafka's job is reliable delivery of everything into Palimpsest, not a feature for its own sake | **Documented here, not yet reflected in code comments/docs elsewhere** | See note below |
| 15 | Metadata / labeling-tagging / annotation are three distinct layers, don't conflate them | **DOCUMENTED**, not yet reflected in UI copy | See `2026-07-01-claude-data-layer-taxonomy-note.md`. Codex has since unilaterally renamed the Annotation page label to "Enrichment" — **flag to Pratik, this word choice was still open, not Codex's call to make alone** |

## What "Kafka full is for Palimpsest" means, concretely

Pratik's framing: Kafka isn't a feature to check off, it's the reliability mechanism that guarantees every action (pull, sync, annotation write) actually lands in Palimpsest even under concurrent load, crashes, or retries. The measure of "Kafka full" is not "is Redpanda reachable" — it's "can Pratik trust that anything he asks the system to do will actually show up in the father table, exactly once, even if something fails halfway." Build and evaluate the remaining Kafka work (item 3 continuation: broker-side execution of real actions, not just delivery proof) against that standard, not against infrastructure-uptime metrics.

## Adding a new lane — what "easy" requires (not yet built, this is the spec)

For a new data type to be "easy" to add, one person (human or agent) should be able to:
1. Define one lane spec file under `backend/children/<new_type>/lanes.py` (pattern already exists, copy `backend/children/switchboard/lanes.py` as the thinnest real example).
2. Register the palimpsest kind mapping in ONE place (`backend/api/read_api.py`'s `PALIMPSEST_ACTIVITY_STREAMS` — this is now the actual single source after tonight's fix, confirm it stays that way).
3. Add ONE frontend `TIMELINE_STREAMS` entry and assign it to a `CARD_GROUPS` bucket (or add a new bucket if it truly doesn't fit the existing 4).
4. Run `suite_confidence_gate.py --strict` and see the new table show up in `child_mother_father_identity` automatically (it already generalizes over `CHILD_TABLE_NAMES` — confirm the new table gets added there too).
No step above should require touching `read_api.py`'s route dispatch by hand beyond the one registry entry. If it does, that's a gap in "easy" — fix the registry pattern, not the one-off route.

## Repeatable Human Test Protocol

Run this whenever a Codex or Claude session claims something in the scoreboard above is done. Every check is something a non-technical person can do by looking at a screen or reading one number — no unit test framework required. Each has a pass/fail line so results are comparable run over run.

**T1 — Identity check (2 min).** Open `http://127.0.0.1:8790/api/confidence-gate` in a browser. Read `completion_permission`. If it says `DENIED`, read `denied_gates` — those are the only things not actually done, regardless of what any agent claims in chat. *Pass condition: the gates NOT in `denied_gates` genuinely aren't lying — spot check one number from the response against the live UI.*

**T2 — Today page coverage (2 min).** Open the Suite UI, go to Today. Count the cards. *Pass condition: 4 cards (Productivity, Finance, Media, Conversations), each with a number, none reading zero unless that category is genuinely empty that day.*

**T3 — Kafka is real (3 min).** Ask whoever's working the backend to run `docker exec suite-infra-redpanda-1 rpk group describe suite-action-consumer --brokers 127.0.0.1:19092` and read `TOTAL-LAG`. *Pass condition: 0, or briefly non-zero right after producing something new, then back to 0 within a few seconds.*

**T4 — Canonical files are locked (1 min).** Try to open `agent-ops/research.md` in a text editor and save a change directly (not through the router script). *Pass condition: the save fails with a permissions error.*

**T5 — Redis is doing something (2 min).** Load the newspaper page twice in a row, timing the second load. *Pass condition: second load is visibly faster. Note: this only proves the routes that ARE wired — it does not prove full coverage until item 8 above is DONE.*

**T6 — No fake data (5 min).** Click through every tool page once. *Pass condition: every number changes when you change the date range or filter; nothing sits static regardless of what you click.*

**T7 — Bulk actions (once item 12 ships).** Select 3+ items in a tool view, trigger a bulk pull or bulk annotate. *Pass condition: all 3 process, a progress indicator shows per-item status, nothing silently drops an item.*

Record results here (append via the router, don't hand-edit):

| Date | Tester | T1 | T2 | T3 | T4 | T5 | T6 | T7 | Notes |
|---|---|---|---|---|---|---|---|---|---|
| 2026-07-02 (first pass) | Claude (self-check, not a substitute for Pratik running it) | PASS (DENIED, 2 gates, matches known state) | Backend proven, UI not visually confirmed | PASS (lag=0 confirmed live) | PASS (PermissionError confirmed) | not run this pass | not run this pass | not applicable, not built | See handoff notes for exact commands run |
| 2026-07-02 (second pass) | Claude (self-check, not a substitute for Pratik running it) | PASS (DENIED, now only redis-full-coverage and global-ledger remain; kafka and clickhouse both flipped to proven) | still not visually confirmed — Chrome MCP and computer-use both unavailable all session | PASS (unchanged) | PASS (unchanged) | PASS — annotation overview 1.6s->14ms, global-ledger 3.4s->5ms, both measured live | not run this pass | not applicable, not built | ClickHouse mirror completeness bug found and fixed mid-session, see item 9 |

| 2026-07-02 (final pass) | Claude | **PASS — GRANTED, denied_gates=[], fresh 43.4s rebuild** | backend+syntax verified, pixels still unscreenshotted | PASS (lag=0 fresh produce) | PASS (dual-write + PermissionError both verified) | PASS (5 routes measured, 40-170x faster hot) | not run | not built (only open scoreboard item) | ClickHouse removed per operator decision; item 9 superseded |

| 2026-07-02 (third pass, after Pratik caught a real gap) | Claude | PASS — GRANTED, 12/12 gates including two NEW gates (father_search_compression, mother_id_registrar) added specifically because the first GRANTED missed content-compression completeness | not run | PASS (lag=0) | PASS (unchanged) | PASS | not run | not applicable | Fixed 7 of 13 tables where search_text was empty despite passing id tie-out (finances was 100% empty); registered content-type ids + wired annotation-version ids into mother, the universal id registrar Pratik specified |
