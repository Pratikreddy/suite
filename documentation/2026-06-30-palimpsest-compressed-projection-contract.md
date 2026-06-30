# Palimpsest Compressed Projection Contract

Palimpsest is the product-facing father table. Child tables may store multiple
source/evidence rows for one logical data item, but product and outside readers
should be able to read one compressed, human-readable Palimpsest row.

This is strict, but it is not strict `1 child row = 1 Palimpsest row`.

## Contract

- Every child row must have a non-empty `palimpsest_id`.
- Every child `palimpsest_id` must resolve to an existing `palimpsest` row.
- Every child row must carry registry/mother-derived identity where available:
  `row_type`, `source_lane_id`, `source_record_id`, child primary id, and
  mother registry metadata.
- A lane is `exact_1_to_1` only when each father has exactly one child row.
- A lane is `compressed_many_to_one` when multiple child evidence rows resolve
  to one logical father row. This is valid for lanes such as X and AI chats.
- A Palimpsest father row must contain readable product fields through title,
  summary, and structured `metadata_json`.

## X Projection

X stores source/evidence rows such as posts, comments, thread context, images,
videos, screenshots, external pages, GitHub repo snapshots, and metrics.

The Palimpsest father row is one logical X post. Its metadata uses the
`suite_palimpsest_compressed_projection_v1` schema and compresses:

- post text
- author
- posted/captured dates
- comments
- media refs
- external refs
- metrics
- link/GitHub enrichment where available

## AI Chat Projection

AI chats store source/evidence rows such as messages, token receipts, tool
calls, and model usage records.

The Palimpsest father row is one logical conversation/thread/session. Its
metadata uses the same compressed projection schema and stores only metadata:

- summary
- latest timestamp
- source/provider
- model
- message count
- token totals
- estimated cost
- row kind counts

Raw private chat text must not be written into the Palimpsest product
projection.

## Verifier

Run the read-only verifier from the Suite root:

```bash
python3 -m backend.sync.palimpsest_projection --json
```

Per child table it reports:

- `child_rows`
- `distinct_palimpsest_fathers`
- `orphan_rows`
- `child_rows_per_father`
- `lane_shape`
- `product_projection_exists`
- `missing_counts`

Many-to-one compression is reported as `compressed_many_to_one`, not as a
failure. Failures are orphan rows, missing identity/registry fields, or missing
product father projections.
