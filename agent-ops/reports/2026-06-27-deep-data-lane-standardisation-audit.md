# Deep Data-Lane Standardisation Audit — 2026-06-27

Read-only deep dive over live Postgres (`suite` @ 127.0.0.1:5433), `backend/`, `suite-data-gate.json`,
and `agent-ops/`. No schema or data was changed. Goal: rate every lane for "ready to come out to the
world + ready for annotation", diagnose the column problem, and design the docs/certificates table.

---

## 1. The system in one picture (spine + satellite "spider web")

```
                      suite_data_registry   <-- MOTHER (the rulebook / auto-config table)
                              |  describes every table, row_type, id-rule, privacy-rule, lane
                              v
   source files --> read-API materialization --> palimpsest  <-- FATHER (spine, 40 cols)
   (only thing humans/tools touch)                  |  materialization-only, never hand-written
                                                     v
        13 child satellites (lanes), synced FROM the spine, never written directly
   x · meetings · switchboard · agentops · maps · charts · aichats
   communications · articles · youtube · notes · media · finances
```

Three hard invariants (all enforced in `mother/schema.py` + `suite-data-gate.json`):

- **Spine is materialization-only.** `PALIMPSEST_MANUAL_WRITES_ALLOWED = False`. Data flows
  `source file -> read API -> palimpsest -> child`. Nothing writes a child by hand.
- **Mother registers, Father owns the join, Child owns its own id.** Every child row carries
  `palimpsest_id` (FK, ON DELETE CASCADE) + its own `<lane>_id`.
- **Annotation is a separate, protected layer.** `annotation_json` exists on the spine *and* every
  child, with the comment "filled by the annotator, never overwritten by source rebuilds." This is
  the rail you're about to move onto — it is already built and currently empty everywhere.

This is genuinely good bones. The architecture is not the problem. The problem is **column discipline
inside the satellites** and **declared-but-unused row_types**. Details below.

---

## 2. Live data census (Postgres, today)

| Lane | Spine kind | Child rows | Cols | row_types declared | row_types actually used | Source-lane health |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| aichats | agent_session | **347,659** | **60** | 8 | 5 | 4 lanes (codex/claude local, chatgpt/claude web) |
| finances | finance | 11,502 | 46 | 8 | **1** | 3 lanes (UnionBank LiteParse + backfill, PhonePe) |
| x | tweet | 11,509 | 35 | 8 | 5 | 1 lane (twit scraper) |
| maps | map | 169 | 33 | 5 | n/a | 1 lane (public json) |
| charts | chart | 147 | 33 | 4 | n/a | 1 lane (public json) |
| agentops | agentops_note | 162 | 33 | 8 | 4 | 3 lanes (canonical/reports/proof) |
| switchboard | task | 111 | 33 | 8 | **1** | 1 lane (tasks-completed.md) |
| media | media | 48 | 43 | 4 | n/a | 1 lane (media ingest) |
| articles | article | 44 | 33 | 4 | n/a | 2 lanes (articles.ts + feed) |
| meetings | meeting | 14 | 34 | 8 | **1** | 3 lanes (bric + recordings + transcripts) |
| communications | communication | 11 | 43 | 8 | n/a | 2 lanes (Matrix — **partial/blocked**) |
| youtube | youtube | 8 | 33 | 4 | n/a | 1 lane (public json) |
| notes | note | **0** | 42 | 4 | 0 | 1 lane (OCR — **held**) |

Spine total: **21,149 rows**. Two lanes (aichats, finances) hold 92% of everything.

---

## 3. The column problem, measured (this is the real finding)

### 3a. Six columns are dead in *every* lane
Verified empty across all 13 tables: `source_artifact_sha256`, `source_artifact_size_bytes`,
`source_artifact_mtime`, `error_summary`, `label` (legacy), and `annotation_json` (empty only
because annotation hasn't started — **keep this one**, it's the future). The first five are pure
skeleton tax: ~5 columns × 13 tables = **65 dead columns** carried for nothing.

### 3b. aichats is the bloat poster child — 4 row shapes crammed into one 60-col table
Per-row-type fill of the typed columns:

| row_type | rows | has tokens | has tool | has text |
| --- | ---: | ---: | ---: | ---: |
| message | 172,555 | 6,515 | 0 | 99,046 |
| tool_call | 98,798 | 0 | 98,798 | 94,210 |
| token_receipt | 66,557 | 66,376 | 0 | 0 |
| chat (header) | 6,467 | 0 | 0 | 0 |
| model_usage | 3,282 | 203 | 0 | 0 |

A `message` row carries 10 token columns + 4 tool columns it never fills. A `token_receipt` row
carries every text/tool/id column empty. A `chat` header row is ~55 empty columns. This is the
**EAV-in-a-wide-table anti-pattern**: the table is wide enough for the union of all row_types, so
every row pays for columns belonging to other row_types. That's your "too many columns" feeling,
and it's structural, not cosmetic.

### 3c. "Enhancing a few lanes" made it worse, not standard
`CHILD_TABLE_EXTRA_COLUMNS` promoted metadata into typed columns for exactly the lanes you enhanced:
aichats (+26), finances (+13), media (+10), communications (+10), notes (+9). Everyone else sits at
the 33-col baseline. So the suite is now **two-tier**: 8 lean lanes and 5 fat lanes, with no rule for
which fields earn a column. That inconsistency is the thing that will bite when you publish.

### 3d. Declared row_types are mostly aspirational
finances declares 8 row_types, uses **1**. switchboard 8 → 1. meetings 8 → 1. The registry advertises
a richness the data doesn't have. For a public release this reads as "half-built." Either populate
them or trim the declarations to what's real.

---

## 4. Lane ratings (out of 5) — "ready for the world + annotation"

Scored on: real data present · source-lane health · schema fit (bloat) · row_type honesty ·
annotation-readiness · privacy/export gate.

| Lane | ★ | One-line verdict |
| --- | :---: | --- |
| **x** | **4 / 5** | Cleanest real lane. 11.5k rows, 5 honest row_types (post/comment/metric/media_ref/screenshot), 35 cols, newspaper-ready. Just needs annotation + drop the 5 dead cols. |
| **finances** | **4 / 5** | Strongest dataset: 11.5k rows, 1:1 spine map, real LiteParse provenance, clean field_groups. Knock: 7 of 8 row_types empty, 13 enhanced cols, zero annotation yet. |
| **agentops** | **3.5 / 5** | Control-plane lane, locked history, canonical-editor discipline. 4 of 8 row_types live. Solid but internal — not a "world" lane. |
| **maps** | **3 / 5** | 169 rows, clean public-json adapter, lean schema. Thin: 1 source, no annotation, single-shape. |
| **charts** | **3 / 5** | Same shape as maps. 147 rows, tidy, shallow. |
| **articles** | **3 / 5** | 44 rows, 2 lanes, feeds the newspaper. Real publish path but very little content. |
| **media** | **3 / 5** | Good compression schema (saved_pct view), append-only, but only 48 rows and 43 cols is heavy for the volume. |
| **switchboard** | **3 / 5** | Enabled root item, 111 task rows, but 7 of 8 row_types (project/service/branch/commit…) are vapor. Honest-down or build-up. |
| **aichats** | **3 / 5** | Biggest and richest (347k rows) **but lowest schema hygiene** — the 60-col bloat is here. High value, hardest standardisation job. The lane that most needs the split in §5. |
| **meetings** | **2.5 / 5** | Flagship extractor, but 14 rows and 1 of 8 row_types used. Tool is real, the lane is mostly empty. |
| **communications** | **2.5 / 5** | Still `partial`/blocked in the data gate (Matrix collector not flowing). 11 rows, 43 cols waiting. |
| **youtube** | **2 / 5** | 8 rows, single public json. Placeholder-grade. |
| **notes** | **1 / 5** | 0 rows, lane `held`, OCR not active, 42 empty columns. Schema-only. |

**Suite-wide standardisation score: 3 / 5.** Architecture 5/5, data richness 4/5, column hygiene
2/5, row_type honesty 2/5, annotation 0/5-but-wired. You are one disciplined cleanup away from a 4.

---

## 5. Fix the column problem before you annotate (recommended order)

1. **Drop the 5 dead skeleton columns** suite-wide (`source_artifact_sha256/size_bytes/mtime`,
   `error_summary`, `label`). Keep `annotation_json`. -65 columns, zero data loss.
2. **Adopt one rule for "column vs metadata_json":** a field earns a typed column only if (a) it's
   filled by ≥1 row_type for that lane AND (b) you filter/sort/join on it. Everything else lives in
   `metadata_json`. Apply the rule and the 5 fat lanes shrink toward the 33-col baseline.
3. **Split aichats by row shape.** The 60-col table is one table doing four jobs. Cleanest:
   keep `aichats` as the **message/turn** table (drop token + tool columns), and move
   `token_receipt` / `model_usage` rows to a sibling `aichat_usage` table. Each table then carries
   only the columns its rows fill. This is the single highest-leverage standardisation move.
4. **Make row_types honest.** For finances/switchboard/meetings, either populate the declared
   row_types or trim them in `lanes.py` to what's real. The registry should describe reality.
5. **Then turn on annotation** into the (now clean) `annotation_json` everywhere. Annotating a
   bloated, dishonest schema bakes the mess in permanently.

---

## 6. The "one important table" — Documents & Certificates (the Locker)

Your ask — *"a table to house all my important docs and certificates, very easy name, different
lanes different types like certificates, govt docs… and when a new type of data comes in all the set
things auto-configure and only the dynamic parts get built in a session"* — is **already the exact
shape this system was built for.** You do not invent a new mechanism; you add one lane.

### Name
`documents` table, friendly label **"Locker"** (parent spine kind: `document`).

### It is ONE table, types are row_types (do NOT make a table per doc type)
This is the trap you already hit with aichats — don't repeat it. One `documents` lane, and the
"different types" are `row_type` values:

```
row_types = certificate · govt_id · govt_doc · license · education ·
            financial_doc · medical · property · contract · receipt · other
```

A passport and a degree certificate share 95% of their fields (issuer, holder, number, issue date,
expiry, scan path). They belong in one table separated by `row_type`, not in 11 tables.

### The static/dynamic split = exactly your "auto-configure vs per-session"

**STATIC — auto-configured once, never per document (the "set things"):**
- One entry in `PALIMPSEST_KIND_CONFIG["document"]` → category/subcategory/feature_key/tool_key.
- Registry rows in `suite_data_registry`: the `table` row, one `row_type` row per type, the
  `id_rule` (`doc_…` prefix), the `privacy_rule` (default `private`), index rules.
- The spine→satellite sync, id generation, FK, privacy gate, and indexes all then flow
  **automatically** from the registry. That's your "all the set things auto configure."

**DYNAMIC — built per ingest session (the "only dynamic parts in a session"):**
- The actual extracted fields of each document — issuer, document number, holder name, issue date,
  expiry date, country, etc. — go into `metadata_json` (machine extract) and `annotation_json`
  (your reviewed truth). **No new columns per document, ever.**
- So adding a brand-new doc type ("voter ID") = add 1 row_type registry row (static, 1 minute);
  the per-card fields are just annotation in the session. Nothing in the schema changes.

### Minimal typed columns the Locker needs (earned, per the §5 rule)
On top of the standard skeleton: `doc_number`, `issuer`, `holder_name`, `issued_on`, `expires_on`,
`country`, `file_path`, `file_sha256`, `verified_state`. Everything else → `metadata_json` /
`annotation_json`. That keeps it near baseline width while staying searchable ("show me everything
expiring in 90 days", "all govt_docs for holder X").

### Suggested source lanes (where docs enter)
`locker_upload` (you drop a scan/PDF), `email_attachment` (later), `meeting_artifact` (a cert shown
in a recording). Start with `locker_upload` only.

### Why this is the right call
It reuses the spine, the registry auto-config, the privacy gate, and the annotation rail you already
built. It gives you the easy name, the lanes, and the types you asked for. And by keeping per-type
variation in annotation instead of columns, the Locker is born standardised — it will never grow the
aichats bloat.

---

## 7. Rows vs columns — what you actually did, and the law to standardise it

You made the rows-vs-columns choice per lane by instinct, and you were mostly **right** — you just
applied two philosophies and never wrote the rule down.

- **You chose ROWS (row_type fan-out) where the source is an event STREAM:** aichats
  (chat→message→tool_call→token_receipt), x (post→comment→metric→screenshot), communications
  (room→message→sender). One parent artifact explodes into many child events of different shapes.
  347k aichat rows is you *deliberately* capturing every turn, tool call and token receipt. Correct.
- **You chose COLUMNS where the entity is a SINGLE record with stable, queryable attributes:**
  finances (amount/balance/date/currency), media (width/height/sizes/compression), notes (ocr_*).
  Each row is one thing; the fields are its properties. Also correct.

**Where it broke: aichats is the one lane where you did BOTH at once** — fanned into 4 row shapes
*and* added 26 typed columns covering the union of all shapes. So a `message` row carries 14
token/tool columns it never fills; a `token_receipt` row carries ~30 text/id columns empty. The
table is "wide enough for the widest row_type", so every other row_type pays rent on columns it
doesn't use. That is the 60-column bloat — not too much data, **mixed shapes in one table.**

### The law (write this down)

> **1. One table = one row SHAPE.** A `row_type` may add *meaning* (a tag) but not a different
> *column footprint*. The moment two row_types fill disjoint column sets, they are two tables.
>
> **2. A field earns a typed COLUMN only if** (a) every row of that table's shape fills it **and**
> (b) you filter / sort / join / aggregate on it. Otherwise → `metadata_json` (machine) or
> `annotation_json` (your reviewed truth).
>
> **3. You collect "a lot" with ROWS, never with COLUMNS.** Volume = more rows. Per-item richness =
> JSON. Columns are only the few fields you slice the whole table by.

### aichats restandardised (you lose zero data)

| Table | Holds | Dense columns |
| --- | --- | --- |
| `aichats` (stays) | message + tool turn stream | role, content_text, model, ids, content_json |
| `aichat_usage` (new sibling) | token_receipt + model_usage rows | the 10 token columns — every row fills them |

You still collect all 347k events. You just stop making each row carry the other shapes' columns.
Volume preserved; each table becomes dense. Same law fixes finances/media later if they ever fan out.

### Close the loop with the registry (this is the "auto-configure" you want)

Today `suite_data_registry` lists row_types but **not their column footprint**. Add a
`live_columns_json` per row_type registry row. Then: (a) the schema is self-describing, (b) the
"new type comes in → set things auto-configure" promise becomes real, and (c) read_api could
*generate* the insert from the registry instead of 30 hand-written `_insert_*` functions (see §8).

---

## 8. Code / backend / UI hygiene — "is everything similar?" (you asked; honest answer: no)

| Area | ★ | Finding |
| --- | :---: | --- |
| Data architecture | ★★★★★ | Spine + registry + annotation layer is genuinely well designed and consistent. |
| Lane *interface* | ★★★★☆ | Every lane has the same `lanes.py / tools.py / latency.py` trio + a uniform `SPEC`. Good. |
| Lane *implementation* | ★★☆☆☆ | **Not similar at all.** `tools.py` ranges 7→183 lines. Only finances/aichats/meetings/x/communications have real ingest code; **7 lanes are 7-line stubs.** Uniform shell, wildly uneven insides. |
| Backend modularity | ★☆☆☆☆ | `read_api.py` = **12,442 lines, 415 functions** — schema DDL + ~30 bespoke `_insert_*` materializers + child sync + full-text + HTTP routing + media serving + X-post cropping, all in one file. One change touches everything. |
| Materialization design | ★★☆☆☆ | The **data** layer is declarative (registry) but the **code** layer is 30 imperative `_insert_pratikr_*` functions. The two contradict each other — that gap is why "auto-configure" isn't real yet. |
| HTTP layer | ★★☆☆☆ | Stdlib `http.server` + manual `if parsed.path == …` routing inside the god-file, even though FastAPI is installed. Fine privately, thin for "the world." |
| UI | ★★☆☆☆ | One `frontend/suite.html`, 1,427 lines, 44 inline `onclick=` handlers, no build/components. Works, but monolithic and not publish-grade. |
| Tests | ★★★★☆ | Real test suite under `father/suite/tests` (timeline, phase3, parity). Above average for a solo build. |

**Verdict on "is everything together / similar?":** the *contracts* are uniform (schema, lane SPEC,
registry) — that's the strong skeleton. The *implementations* are not: one 12k god-file, 7 stub
lanes vs 5 built lanes, declarative-data vs imperative-code. So the suite looks standardised from the
registry's altitude and is lumpy at the code altitude. Before "coming out to the world", the
read_api god-file is the #1 code-hygiene debt and the registry/code gap is the #1 design debt.

---

## 9. Net

- The web (father/mother/children + annotation layer) is excellent — **keep it.**
- The mess is **inside the satellites**: 65 dead columns, a 60-col aichats doing 4 jobs, 5 fat lanes
  with no column rule, and row_types that promise more than the data delivers.
- Do §5 (1→5) **before** annotation. Annotate-then-clean bakes the mess in.
- The Documents/Certificates "Locker" is a clean new lane, not a new system: static config
  auto-wires via the registry, dynamic fields live in annotation. It's the proof-of-concept for the
  whole "new type comes in, set things auto-configure" model.
```
```
