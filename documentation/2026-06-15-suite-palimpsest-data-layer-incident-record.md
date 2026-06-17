# Suite Palimpsest Data Layer Incident Record

Date: 2026-06-15

This records what happened in the Suite canonical data-map work in this chat. It is blunt and factual so the next Pro review or builder pass can see exactly where the work went wrong.

## Original Pro Plan Direction

The planning docs described one shared goal: Suite should stop treating timeline rows, search rows, task rows, newspaper cards, meeting rows, tweets, finance summaries, and agent sessions as separate source-of-truth tables. Every meaningful thing should resolve into one canonical human object that downstream surfaces view.

The intended direction was:

- private providers
- Suite / Palimpsest annotation, search, and newspaper surfaces
- curated export
- `pratikr` website receiver

The user repeatedly clarified that the UI was locked and the data layer was the problem.

## What I Did Wrong

1. I first treated the Pro-plan target table list literally as multiple product tables:
   - `items`
   - `item_text`
   - `item_links`
   - `item_tags`
   - `item_relations`
   - `item_events`
   - `item_exports`
   - `item_checks`

2. I built and committed that as a canonical item spine even though the user expected the visible data model to be a simple human-readable Palimpsest table, not a spread of technical item tables.

3. I then focused too much on DBeaver presentation: arranging diagrams, connectors, indexes, and colors. That did not fix the underlying naming/model mismatch the user was pointing at.

4. I renamed the tables from `items` / `item_*` to `palimpsest` / `palimpsest_*`. This was still wrong for the user’s latest clarification, because the user wanted `palimpsest` as one singular product table, not one central table plus seven side tables.

5. I started extracting the schema into `runtime/services/suite_palimpsest_schema.py` as one config file split into three sections. That matched part of the latest instruction, but it still preserved multiple Palimpsest connector tables, which the user rejected.

6. I opened/rebuilt the DBeaver discovery database around the multi-table model. That visually reinforced the wrong shape.

## Commits Already Made

These commits are already on local branch `suite`:

- `165fbc2 Build canonical item spine`
- `bd17c96 Reset Suite data layer to canonical items`
- `10fdd02 Add canonical item ERD connectors`

Those commits are part of the bad path from the user’s current clarification. They should be reviewed before any further work, and likely replaced or followed by a corrective commit that collapses the model to the user’s intended singular table.

## Current Uncommitted Work At Stop

At the time the user told me to stop, the worktree had uncommitted changes:

- modified `documentation/2026-06-14-suite-canonical-dbeaver-erd.md`
- modified `documentation/2026-06-14-suite-canonical-item-spine-modular-build-plan.md`
- modified `runtime/services/suite_read_api.py`
- new `runtime/services/suite_palimpsest_schema.py`

Those uncommitted changes are an interrupted attempt to rename the multi-table model to Palimpsest names and extract schema config. They should not be treated as the final requested design.

## Runtime Files Touched

The generated runtime SQLite files were rebuilt during the work:

- `runtime/suite-v1.5.sqlite3`
- `runtime/suite-v1-discovery.sqlite3`

Those runtime DB files are generated/ignored artifacts and should not be committed. The data was rebuilt from source projections during the attempted migrations; no raw SQLite dump or private payload was intentionally added to Git.

## Corrected Understanding

The user’s latest clarification is:

- Palimpsest should be one product table named `palimpsest`.
- The schema should be configured from one small file, split into clear sections but maintained as one source of truth.
- The config should stay under roughly 500 lines by keeping table/column declarations compact.
- The table must be easy to extend with annotation columns, tag kinds, and versioned tag data.
- The UI must not be redesigned or broken.
- DBeaver should show the simple model, not a mess of old technical tables.

## What The Next Builder Should Do

1. Stop building connector tables unless the user re-approves them.
2. Replace the current multi-table product schema with one `palimpsest` table.
3. Keep flexible structured columns on that table for extension, such as:
   - `tags_json`
   - `tag_versions_json`
   - `annotations_json`
   - `links_json`
   - `events_json`
   - `exports_json`
   - `checks_json`
   - `metadata_json`
4. Keep stable human columns directly readable in DBeaver:
   - `palimpsest_id`
   - `kind`
   - `title`
   - `summary`
   - `body_text`
   - `status`
   - `source_system`
   - `source_table`
   - `source_record_id`
   - `source_path`
   - `happened_at`
   - `captured_at`
   - `privacy_level`
   - `created_at`
   - `updated_at`
5. Preserve API response compatibility where the locked UI depends on old response keys.
6. Rebuild `runtime/suite-v1.5.sqlite3` and `runtime/suite-v1-discovery.sqlite3` from source inputs only.
7. Verify in SQLite:
   - only one Palimpsest product table is present,
   - old product tables are absent,
   - row counts match the source-backed prior counts,
   - indexes exist on `kind`, time, status, privacy, source, and tag search JSON if supported.
8. Open DBeaver once and verify the table is visually simple.

## Accountability

The core mistake was not the SQLite mechanics. The mistake was model interpretation. I kept translating the user’s request into a normalized engineer-facing schema when the user was asking for a simple human-facing Palimpsest table controlled by a compact config source.
