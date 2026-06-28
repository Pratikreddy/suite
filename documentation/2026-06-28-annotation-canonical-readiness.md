# Annotation Canonical Readiness - 2026-06-28

This is the current annotation truth. Older Annotation notes, mock rows, dead-image screenshots, and pre-canonical packet notes are historical evidence only.

## Current State

| Area | Current truth |
|---|---|
| Live UI | `http://127.0.0.1:8788` |
| Live API | `http://127.0.0.1:8790` |
| Annotation packet schema | one canonical logical item per model call |
| Ready lanes | `x`, `charts`, `maps`, `aichats`, `meetings`, `communications`, `finances`, `media`, `articles`, `youtube`, `switchboard`, `agentops` |
| Blocked lane | `notes`, because there are no real OCR/source rows yet |
| Mock policy | mock/dry-run writes are disabled |
| Spend policy | paid runs must be exact-row/versioned until the V1 retry gate is proven stable |
| Current controlled V1 backend test | `ann-x-v1-controlled-10-20260628` plus `ann-x-v1-healed-retry-2-20260628` |
| Current stopped X run | `ann-x-mqwyvll0-6d593a`: 140 written, 22 failed, stopped by operator |
| Current run review | `/annotation/review?type=x&run_id=ann-x-mqwyvll0-6d593a&limit=200` |
| Current live monitor | `/annotation/live?run_id=ann-x-mqwyvll0-6d593a` |

## In-App Review UX

The Palimpsest UI Annotation page reads `/api/annotation/rows`, which is a
father-row review payload labeled `source: palimpsest father`.

The in-app viewer keeps the table as the primary review mode and adds:

- snippets/clamping for long strings, arrays, and objects
- per-cell Read more/Collapse controls
- a persisted column chooser for media, entity, cost, latency, tokens/model,
  gist, type, evidence summary, visual/OCR fields, confidence, and lane-specific
  output columns
- optional card mode for compact scanning
- a 2,000-row bounded request for review, so completed runs with 526+ rows are
  not hidden behind the old 20/50-row panel default

## Backend-Rendered Review Pages

| Page | Purpose |
|---|---|
| `/annotation/live?run_id=<run_id>` | live/stopped run state, current/latest row, recent events, backend truth |
| `/annotation/review?type=<lane>&run_id=<run_id>&limit=200` | all completed rows for a run, ordered by run ledger |
| `/annotation/packet?run_id=<run_id>` | current/latest compact model packet |
| `/annotation/failures?run_id=<run_id>` | row-level model/JSON failures |

These pages are rendered by the Python read API and use plain HTML links/forms.
They are the preferred Annotation operator surface when a run is in progress or
has just stopped. Do not rely on old capped 20/50-row panel screenshots as
current truth.

## Board Columns

| Column | Meaning |
|---|---|
| Inserted | source data exists, but the lane contract is not ready |
| Metadata checked | packet, prompt, fields, and model are ready; drag this card to annotate pending rows |
| Annotated | completed rows exist and can be reviewed now, even when the lane is only partially annotated |
| Relationships later | relationship extraction waits until annotation coverage and quality are acceptable |

Partial annotation is valid. A lane can appear in both Metadata checked and
Annotated: the Metadata card is for running remaining pending rows; the
Annotated card is for reviewing completed rows. Annotation rows live in
`palimpsest.annotation_json`; telemetry and versions live in
`palimpsest.metadata_json.annotation_telemetry` and
`annotation_json.versions[]`.

## Canonical Rule

| Layer | Meaning |
|---|---|
| Mother | the thing / registry identity / relationship contract |
| Father canonical row | one stored logical item that annotation sees |
| Children | bounded supporting evidence/assets/provenance only |
| Raw evidence | recoverable provenance, not product-visible row spam |

Annotation must not repair bloated storage by dumping every child row into product rows. The packet builder gives the model one canonical row and nested evidence. This is now the live read/annotation contract.

## Lane Behavior

| Lane | Annotation input rule |
|---|---|
| X | one full post/thread entity with nested comments, media refs, links, repo/page enrichment, metrics, and raw evidence refs |
| Charts | chart image plus visible text/OCR, axes, legend, units, data points, source text, visual description |
| Maps | map image plus visible text/OCR, legend, regions, symbols, inferred place, map form, features |
| AI chats | one conversation/chat unit with summary, decisions, action items, tools/files, cost summary, open questions |
| Meetings | transcript/artifacts only; do not send or require raw video |
| Communications | one message/thread unit with participants, artifacts, topics, response needs, links, attachments |
| Finances | one transaction with merchant/counterparty, amount sense, category, user tags, account context, follow-up |
| Media | one media item with detailed visual/OCR description and provenance |
| Articles/YouTube | one content item with claims, entities, sources, topics, usefulness |
| Switchboard/Agent Ops | one operational note/task/evidence item with decisions, blockers, follow-ups |
| Notes | blocked until real OCR/source rows exist |

## Proof Artifacts

| Proof | Path |
|---|---|
| Readiness proof note | `agent-ops/generated/2026-06-28-annotation-all-lanes-readiness-proof.md` |
| Board screenshot | `agent-ops/proof/2026-06-28-annotation-all-lanes-ready-board.png` |
| X canonical packet screenshot | `agent-ops/proof/2026-06-28-annotation-x-canonical-packet-panel.png` |
| Charts visual extraction packet screenshot | `agent-ops/proof/2026-06-28-annotation-charts-visual-extraction-panel.png` |
| Meetings transcript packet screenshot | `agent-ops/proof/2026-06-28-annotation-meetings-transcript-panel.png` |

## Do Not Use As Current Truth

- old mock annotations
- old dead/over-tall screenshot rows
- old chart/map rows where media did not resolve
- old statements that only X/charts/maps are annotation lanes
- old packet previews that send every child row as a primary product row
- old meeting notes that imply raw video must be sent to the model
- old viewer screenshots that show only 20, 36, 50, or 65 rows from a run

Those are historical debugging notes. The current implementation is one canonical item per call, lane-owned output fields, rich extraction, real-only writes, and live preflight proof.

## Model Output Rule

The OpenRouter call now prefers provider-enforced JSON schema mode, requests
OpenRouter `response-healing`, and uses a larger output budget for dense X rows.
If a model/provider rejects schema mode, the backend falls back to JSON object
mode rather than starting a fake/mock write.

The fixed envelope is:

```json
{"confidence":0.0,"gist":"","type":"","tags":[],"entities":[{"kind":"","value":""}],"safety":{"privacy":"","nsfw":false,"flags":[]},"fields":{}}
```

The backend also attempts small JSON repair/salvage before marking a row failed.
If the model still emits invalid JSON, the failure belongs in
`/annotation/failures?run_id=<run_id>` and should be inspected before another
large run.

## X Annotation V0 / V1 Line

The 205 currently visible X annotations are **version 0** first-pass rows. They
are useful for rough topic search and should not be deleted, but they are not
the final dense visual annotation layer.

`x-v1-dense-visual-20260628` is the current X annotation contract.

| Area | V0 behavior | V1 requirement |
|---|---|---|
| Prompt | gist/topics often enough | dense visual + packet-aware extraction |
| Packet | one canonical row, but output could be shallow | one canonical row with post, comments, media, links, repos, metrics together |
| Media | sometimes ignored | `media_descriptions`, `media_ocr`, `extracted_text`, `visual_data` required when media exists |
| Evidence | often implicit | `evidence_summary` must say what came from post/comments/media/links/metrics |
| Confidence | over-calibrated near `1.0` | confidence must drop when OCR/visual detail/packet coverage is weak |
| QA | no explicit version/coverage fields | `annotation_version`, `visual_detail_score`, `ocr_present`, `packet_coverage_score`, `quality_flags`, `needs_retry`, `retry_reason` |
| Backend validation | allowed shallow rows | media-backed shallow rows are rejected before write |

Live proof after controlled backend test:

| Proof | Value |
|---|---|
| X prompt version | `x-v1-dense-visual-20260628` |
| X field count | `17` |
| Dynamic packet behavior | side panel fetches exact row packet by active/latest row id |
| Existing visible X rows | `205` annotated rows through `/api/annotation/rows?type=x&limit=205` |
| Controlled V1 rows | `10` exact-row/versioned rows after healed retry |
| First controlled run | `8 / 10` written, `2` invalid JSON failures, spend `$0.010177` |
| Strict schema-only retry | `0 / 2` written, `$0.00` ledger spend; proved schema alone was not enough |
| Healed retry | `2 / 2` written, `0` failed, spend `$0.004520` |
| Contact sheet | `agent-ops/proof/2026-06-28-x-v1-controlled-10-contact.png` |

The next X paid run should still be a controlled exact-row V1 batch, not blind
bulk. Existing v0 rows can be selected for retry if their visual fields are
missing or shallow.

## Versioned Retry Rule

Never destructively overwrite an existing annotation row.

Exact-row retry runs must pass `row_ids[]` and `save_as_version=true`. The
backend then writes the new v1 annotation as the current annotation while
preserving the previous v0 annotation under `versions[]`.

| Request shape | Result |
|---|---|
| `row_ids[]` without `save_as_version=true` for an annotated row | blocked |
| `row_ids[]` with `save_as_version=true` and `validate_only=true` | validates selected rows without writes or paid calls |
| `row_ids[]` with `save_as_version=true` and no `validate_only` | paid exact-row retry, preserving prior annotation history |

The broad drag/drop lane run still selects pending unannotated rows by lane and
limit. It is not the correct path for controlled v0 retries.
