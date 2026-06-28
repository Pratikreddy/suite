# X Pre-Annotation Enrichment Plan

Date: 2026-06-28
Scope: all Suite child data rules first, then one-time X/tweet enrichment, then annotation.

## Non-Negotiable Rule

Annotation cannot start from loose adapter strings.

Every child row in every child table must be findable through:

- father: `palimpsest.palimpsest_id`
- mother: `suite_data_registry.registry_id`
- child: `<child_table>.<child_id_column>`

The row type itself must have a mother id. The child row metadata must carry that id. This applies to X, aichats, media, communications, maps, charts, articles, youtube, notes, meetings, finances, switchboard, and agentops.

Required child metadata keys:

- `row_type_registry_id`
- `mother_row_type_registry_id`
- `mother_registry.registry_id`
- `mother_registry.registry_level`
- `mother_registry.child_table`
- `mother_registry.row_type`
- `parent_palimpsest_id`
- `source_fact_id`

Allowed mother levels are only the existing `suite_data_registry.registry_level` values:

- `table`
- `row_type`
- `source_lane`
- `consumption_lane`
- `id_rule`
- `index_rule`
- `privacy_rule`
- `cardinality`

No new `registry_level`. No child type exists just because an adapter said a string.

## Current X Truth

- Live Suite DB engine: Postgres.
- Suite tweet parents: 1,432.
- Annotated tweet parents: 20, from the current mock/dry-run path.
- Pending tweet parents: 1,412.
- X child rows: 7,444 comments, 1,433 media refs, 1,432 posts, 1,432 metrics, 104 screenshots.
- Twit source DB: 1,437 posts, 2,839 post versions, 7,444 comments, 1,612 thread chunks, 104 screenshot rows.
- Parent tweet metadata already has useful raw material: 493 image-bearing parents, 248 downloaded-video parents, 359 video-ref parents, 162 GitHub-repo parents, 411 link-bearing parents, 851 parents with media refs.
- Existing generic `media_ref` facts are classified but not row-type-clean: 473 image refs, 403 video-presence refs, 373 link refs, 184 GitHub-repo refs.
- Screenshot problem is confirmed: 78 of 104 X screenshots are taller than 1200px, 34 are taller than 1800px. These are not good primary annotation media.

## Packet Rule

One annotation unit is one full data row entity, not one isolated asset.

For tweets, the packet must be:

- tweet parent row,
- post text and source metadata,
- full thread and comment context,
- downloaded images,
- video posters and bounded video metadata,
- GitHub links and repo snapshots,
- external links and page snapshots,
- metrics,
- screenshots only as fallback/proof.

Example packet shape:

```json
{
  "entity": "tweet",
  "father": {"palimpsest_id": "..."},
  "mother": {"kind_registry_id": "..."},
  "children": {
    "post": [{"child_id": "...", "row_type_registry_id": "..."}],
    "thread_context": [{"child_id": "...", "row_type_registry_id": "..."}],
    "images": [{"child_id": "...", "row_type_registry_id": "...", "path": "..."}],
    "videos": [{"child_id": "...", "row_type_registry_id": "...", "poster": "..."}],
    "github_repos": [{"child_id": "...", "row_type_registry_id": "..."}],
    "repo_snapshots": [{"child_id": "...", "row_type_registry_id": "..."}],
    "external_pages": [{"child_id": "...", "row_type_registry_id": "..."}],
    "page_snapshots": [{"child_id": "...", "row_type_registry_id": "..."}],
    "metrics": [{"child_id": "...", "row_type_registry_id": "..."}]
  }
}
```

## Phase 0: Common Data Invariant

Goal: all child rows, for all data types, can be found through mother and father.

Work:

1. Add a common sync helper in `backend/sync/manager.py`.
2. Generate stable row-type mother ids using the existing `reg_...` convention.
3. Ensure a `suite_data_registry` row exists for every `(child_table, row_type)` before a child row writes.
4. Add `row_type_registry_id` and `mother_registry` into every child row `metadata_json`.
5. Backfill current child rows so existing data also has row-type ids.

Verification:

- Query every child table for rows missing `metadata_json.row_type_registry_id`.
- Query every child table for row-type ids not found in `suite_data_registry`.
- Fail annotation packet build if any packet child row lacks a mother row-type id.

## Phase 1: X Row-Type Mother Rows

Goal: tweet enrichment has explicit child row types before enrichment writes.

Required X row types:

- `post`
- `comment`
- `thread_context`
- `image`
- `video`
- `github_repo`
- `repo_snapshot`
- `external_page`
- `page_snapshot`
- `screenshot`
- `metric`

Compatibility:

- Keep existing `media_ref` rows for old views.
- Do not use `media_ref` as the annotation packet source when a typed row exists.

## Phase 2: One-Time X Candidate Ledger

Goal: know exactly what each existing tweet needs before opening Chrome or fetching URLs.

Output:

- `data/children/x/runtime/enrichment/candidates.jsonl`
- `data/children/x/runtime/enrichment/summary.json`

For each tweet candidate:

- parent `palimpsest_id`,
- status id,
- current child row counts,
- thread/comment availability,
- media availability,
- GitHub repo links,
- external links,
- video policy state,
- screenshot quality state,
- planned enrichment steps.

No network. No browser. No DB mutation except optional runtime report files.

## Phase 3: One-Time Media/Link/Repo Enrichment

Goal: enrich existing tweets once, before annotation.

Rules:

- GitHub repos use GitHub API or lightweight HTML first.
- External pages use HTTP metadata first.
- X media metadata uses the existing Twit media backfill first.
- Chrome/CDP is only for X pages that really require logged-in browser state.
- Do not open 1,432 visible windows; use one controlled browser context with bounded tabs and a resume ledger.
- Store fetched data as metadata summaries, not huge raw page dumps.
- Video files remain bounded by the existing size cap; otherwise store poster plus metadata.

Outputs:

- `repo_snapshot` child rows,
- `page_snapshot` child rows,
- typed `image` rows,
- typed `video` rows,
- typed `github_repo` rows,
- typed `external_page` rows,
- typed `thread_context` rows.

## Phase 4: Screenshot Cleanup

Goal: stop bad legacy screenshots from polluting annotation.

Rules:

- Delete or de-register tall legacy X screenshots that are bad evidence.
- Tall threshold: height over 1200px unless explicitly needed.
- Prefer downloaded image, video poster, or page image.
- Re-capture only when no better visual evidence exists.

DB cleanup:

- remove matching Twit `post_screenshots` rows,
- remove matching Suite `x.row_type='screenshot'` child rows,
- resync X parent metadata so bad paths disappear from packets.

## Phase 5: Packet Builder

Goal: one full dense packet per tweet.

Packet order:

1. father parent row,
2. mother row-type ids,
3. post row,
4. thread context,
5. comments,
6. images,
7. videos,
8. GitHub repo identity,
9. repo snapshot,
10. external page identity,
11. page snapshot,
12. metrics,
13. fallback screenshots.

The packet preview must show:

- child row counts by type,
- mother row-type ids present,
- selected media paths,
- omitted legacy screenshots,
- token estimate,
- fetch/enrichment latency.

## Phase 6: Proof Before Annotation

Before any real annotation:

- Build five sample packets:
  - image tweet,
  - video tweet,
  - GitHub repo tweet,
  - external link tweet,
  - thread/plain tweet.
- Show before/after packet diffs.
- Capture screenshot proof of the review view.
- Store proof screenshot as a media row.
- Add an Agent Ops note with image path, reason, and what the screenshot proves.

## Phase 7: Annotation

Annotation starts only after:

- mother ids exist,
- all child rows carry row-type registry ids,
- one-time enrichment is synced,
- bad screenshot fallback is cleaned,
- packet preview proves full tweet/image/video/repo/page/thread context is being sent.

No relationship building yet. Annotation is dense metadata, tags, labels, summary, and fields only. Relationships happen after annotation is complete.
