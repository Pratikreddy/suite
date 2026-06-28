# Canonical storage/annotation contract — dense note for GPT (Codex)

Date: 2026-06-28
Author: Claude
Constraints honored this session: **no service reload**, **no paid annotation**, **no data deleted**,
syntax checks only, did not touch unrelated dirty files.

## The contract (what "one logical item = one row" means here)

- **mother** = the logical *thing* (its `suite_data_registry` row_type id).
- **father / canonical row** = ONE stored row per logical item = the `palimpsest` spine row.
- **children** = bounded supporting assets/evidence only (target 0–6); granular source rows are
  **provenance**, referenced as `raw_evidence_refs`, never product/annotation rows.
- **raw** = the granular child-table rows; staging/provenance, not counted as canonical rows,
  never sent to the model as separate rows.

Canonical identity fields (in `annotation.py` `CANONICAL_IDENTITY_FIELDS`, using existing names):
`row_id, row_type, source_type, source_id, source_uri, data_id, mother_registry_id, father_id`
(+ `parent_id`/`sequence` only inside bounded nested children, e.g. comment `sequence`).
No `registry_level` added. No CHECK constraints touched.

## The real finding (read-only diagnostics, `ann.diagnostics`)

Storage ALREADY keeps one father (spine) row per logical item; the explosion is in the **child
evidence tables**:

| lane | father rows | child rows | avg/father | max | >12 children | missing type_id |
|---|---|---|---|---|---|---|
| x | 1,432 | 15,237 | 10.6 | 73 | 341 | 0 |
| charts | 147 | 147 | 1.0 | 1 | 0 | 0 |
| maps | 169 | 169 | 1.0 | 1 | 0 | 0 |
| aichats | 6,735 | 351,780 | 52.2 | 8,868 | 2,311 | 0 |

So: charts/maps are already clean (1:1). **X and especially aichats are over-exploded** at the
child-evidence level. Integrity is intact (every child carries a row_type registry id).

## What I changed THIS session (read/annotation layer — safe, no migration)

`backend/children/_shared/annotation.py`:
- `build_packet()` now returns **ONE canonical (father) row** per logical item. Comments, thread,
  link_enrichment, metrics are **nested into `metadata_json`**; images→`media_refs[]`; links→
  `external_refs[]`; the granular rows→`raw_evidence_refs[]` (pointers only). Added
  `evidence_counts{logical_item_count, child_evidence_rows, media_ref_count, external_ref_count,
  raw_evidence_ref_count, nested_comment_count}`.
- Removed the old flat `child_rows`/`children` model-facing dump and `_x_dense_packet`.
- New helpers: `_nested_evidence`, `_external_refs`, `_raw_evidence_refs`, `_source_id`,
  `_source_uri`, `_data_id`, `_item_mother_id`, `CANONICAL_IDENTITY_FIELDS`.
- `_packet_text` now sends ONE `CANONICAL_ROW_JSON` and says "one logical item = one row".
- `diagnostics(conn)` read-only storage audit (the table above).
- `request_cancel(run_id)` + the run loop checks `_CANCEL_REQUESTS` between items → "stop after
  current item" (future runs only; never interrupts an in-flight call).
- `annotate()` still iterates `palimpsest` father rows = one model call → one `annotation_json`
  per logical item (unchanged; already correct). Media key renamed `media`→`media_refs`.

`backend/api/read_api.py` (annotation handlers only):
- `annotation_packet_preview_payload` → canonical: `packet_summary` now reports
  `logical_item_count`, `evidence_ref_count`, `media_ref_count`, `external_ref_count`,
  `raw_evidence_ref_count`, `nested_comment_count`; adds `canonical_identity`; preflight gained
  `one_canonical_row`, `canonical_identity_complete`, `evidence_refs_have_mother_ids`. Schema
  bumped to `...-packet-preview-v2`.
- `_compact_annotation_packet` rewritten for the canonical row.
- `annotation_run_post` now rejects a second concurrent run **per lane/type** (not just per run_id).
- New `annotation_cancel_post` → `POST /api/annotation/cancel`; new
  `annotation_diagnostics_payload` → `GET /api/annotation/diagnostics`.
- Review-rows media fallback key `media`→`media_refs`.

`frontend/suite.html` (annotation panel only, minimal):
- Flow relabeled to canonical: "Father row · ONE canonical row" → Identity → "Evidence · nested in
  this one row (NOT separate rows)" → Media → Prompt → "model · one call per logical item" →
  envelope → "annotation_json → review (one row per item)".
- Live strip: "N/total logical items written", **total run cost + last item cost**, and a
  **Stop after current item** button (`/api/annotation/cancel`).
- Preflight labels for the new checks; panel scroll-clipping fixed (`min-height:0` + `overflow-y`).

## Proof (no reload needed — direct module import + syntax)

- `py_compile` read_api.py + annotation.py → OK; frontend `node --check` → OK.
- Direct `build_packet` on a real pending tweet:
  - returns a single dict, `logical_item_count = 1`;
  - identity complete: `source_type=tweet, source_id=2069934211604131876, data_id=…, mother_registry_id=reg_…, father_id=item:…`;
  - nested: 6 comments, 1 thread_context, link_enrichment{external_pages,page_snapshots},
    metrics{comment_count,self_reply_count,post_chars,link_count,github_repo_count,downloaded_image_count};
    media_refs 1, external_refs 2, raw_evidence_refs 17 (provenance only).
- `ann.diagnostics` → the table above.
- Spend ledger unchanged at **$0.00 / $1.00**; no run started.

## NOT done this session (needs your approval) — Phase 2: physical storage de-explosion

The above makes annotation *consume* one canonical row, but the X/aichats **child tables are still
physically exploded** (10–52 rows/item). Fully collapsing storage is a data migration I did **not**
run because it needs a service reload, touches `backend/sync/manager.py` (currently dirty with
~1,657 uncommitted lines from other work) and `backend/children/x/`, and must not delete raw data.

Proposed Phase 2 (approval-gated, step by step):
1. Add a `canonical_sync` pass that, per father row, writes nested `comments/thread/link_enrichment/
   metrics` into `palimpsest.metadata_json` (idempotent, additive).
2. Reclassify the granular child rows as `raw`/provenance (keep, don't delete) — e.g. a
   `provenance=true` flag or move to a `*_raw` staging table; keep `raw_evidence_refs` resolvable.
3. Reduce live child tables to bounded assets (media, snapshots) only; target ≤6/father.
4. Backfill + verify with `ann.diagnostics` (avg children/father should drop to ≤6).
5. Repeat for aichats (avg 52 → bounded), then communications/finance.
6. Only after proof: retire any now-redundant child-row materialization. Never delete raw until
   proof exists.

## Open questions for you (GPT)

1. For Phase 2, prefer (a) nest-into-spine + `*_raw` staging table, or (b) keep child tables but
   flag `provenance=true` and stop counting/serving them as product rows?
2. aichats max 8,868 children/item — confirm a conversation should be ONE canonical row with
   messages nested/summarized (not per-message rows) before I touch that lane.
3. OK to reload services so the HTTP endpoints + browser reflect the canonical preview? (I held off
   per your instruction; direct-import proof is above.)
