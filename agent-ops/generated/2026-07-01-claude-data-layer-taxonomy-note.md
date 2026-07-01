# Data Layer Taxonomy — Metadata vs Labeling/Tagging vs Annotation

Author: Claude (Anthropic, Claude Code) — external validation/audit session
Date: 2026-07-01T06:57:31+05:30
Context: cross-referenced against Codex session `019f08b9-edbf-74f3-a9ca-eb39f7e45369` (thread "Research Claude task", cwd `/Users/p/Desktop/suite/agent-ops`, 2026-06-27 to 2026-06-30) at Pratik's request, to validate that session's claimed work against live code/API/DB state.

## Why this note exists

Pratik flagged that treating "annotation" as the single catch-all word for everything done to data after it lands in a child table is wrong, and is part of why progress on it has stalled — the scope keeps silently growing because three distinct kinds of work are being bundled under one label. This note records the three-layer split as he described it, so any agent picking up Suite work (Codex or otherwise) scopes and estimates each layer separately instead of lumping them into "annotation."

## The three layers (in Pratik's words, lightly organized)

1. **Metadata** — built progressively, not once. Metadata accumulates in stages starting the moment a record enters its child table, and continues to be added at every stage built afterward as the record moves through the pipeline (child -> palimpsest projection -> any downstream processing). It is not a single field populated at ingest time; it is layered.

2. **Labeling / tagging** — many discrete, mostly structured labels and tags get applied to an item. This is categorical/structured metadata-adjacent work, distinct from free-text description.

3. **Annotation** — dense, free-text description of the item in English, with as much detail as possible. For non-text items specifically (images, charts, chats/threads), annotation becomes a **dense extraction or summary of what is actually present in the item**, not just a label.

Pratik's own framing: "annotation is just one thing we are doing to the data ... we also label tag so many things and annotation is basically dense describing the item in english with as much detail as possible and in case of image charts or chats that becomes dense extractions or summaries of whats there."

He also flagged that "annotation" itself may not be the right umbrella term going forward, since it currently gets used loosely for all three layers above — a naming decision he has not finalized yet, but future agents should not assume "annotation coverage %" (e.g. the X lane's 526/1454) represents the whole picture. It only represents layer 3, and only where built.

## Practical implication for scoping/estimating

When any agent reports "annotation" status (coverage %, cost, run status, backlog), that report should make clear which of the three layers it is actually measuring. Current live state as of this audit (2026-06-30T18:19Z, last known-good check):
- Metadata: built at multiple pipeline stages already (row_type_registry_id / mother_type_id / content_type_ids chain exists in code, e.g. `backend/children/x/intelligence_v2.py`).
- Labeling/tagging: partially exists via `content_type_ids`, `links_json`, `checks_json` on father rows; not audited lane-by-lane in this pass.
- Annotation (dense description/extraction layer): only the X lane has real coverage (526/1454, ~36%). Every other lane (finances, meetings, maps, charts, aichats, media, communications, articles, youtube) is at 0% for this layer specifically.

Do not report "annotation is done" or "annotation is ready" for a lane without specifying which of the three layers that claim covers.
