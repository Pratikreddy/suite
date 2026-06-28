# Chart + Map Visual Design / Annotation Taxonomy Inventory

Date: 2026-06-28
Author: annotation pass (Claude)
Scope: define the *labeling metadata* (labels, tags, entities, lane fields) for the
chart and map annotation lanes, grounded in (a) the real controlled vocabulary already
present in the public dataset and (b) a direct visual pass over representative files.

This doc is the source of truth that the lane prompts, label policy, and the Annotation
side-panel label chips are aligned to. Update this doc first, then the prompts.

## Sources actually viewed

Representative files were viewed (contact sheets, ~40 images per sheet):

- `/Users/p/Downloads/Charts` — `agent-ops/proof/2026-06-28-downloads-charts-contact-sheet-01..04.png`
- `/Users/p/Downloads/Maps` — `agent-ops/proof/2026-06-28-downloads-maps-contact-sheet-01..05.png`
- `/Users/p/Desktop/main/pratikr/frontend/public/data/charts` — `2026-06-28-pratikr-charts-contact-sheet-01..04.png`
- `/Users/p/Desktop/main/pratikr/frontend/public/data/maps` — `2026-06-28-pratikr-maps-contact-sheet-01..05.png`

Controlled-vocab counts below come from the live annotation JSONs that already classify
this corpus:

- `…/public/data/charts-annotations.json` (147 items)
- `…/public/data/maps-annotations.json` (169 items)

These are the **authoritative** label sets. The annotation model must reuse them so new
Suite annotations stay consistent with the existing public dataset (no parallel vocab).

## CHARTS lane

### Label field (`type` = `chartType`) — controlled vocab

Real distribution across 147 classified charts:

| chartType | count | what it looks like (visual pass) |
|---|---|---|
| `screenshot` | 75 | UI/app/web screenshot containing a chart or numbers (crypto apps, dashboards) |
| `bar-chart` | 25 | vertical/horizontal bars, grouped/stacked bars |
| `line-chart` | 12 | time series, multi-line trend, area |
| `photo-of-chart` | 12 | camera photo of a printed chart / newspaper / screen |
| `diagram` | 9 | network graph, flow, schematic, non-axis figure |
| `scientific-figure` | 5 | paper figure, multi-panel, annotated science plot |
| `market-chart` | 5 | candlestick / OHLC / trading view |
| `map-like-chart` | 2 | choropleth or geographic value chart (chart, not a map) |
| `dashboard` | 2 | multi-tile metric board; **also where video frames land** |

Also seen in the visual pass and folded into the above: pie/donut, scatter, bubble,
radar/spider. Pie/scatter/bubble/radar → use the closest of the controlled labels
(`bar-chart`/`line-chart`/`diagram`) plus a precise tag (`pie`, `scatter`, `bubble`,
`radar`); do **not** invent new chartType values.

### `signalType` (lane field) — controlled vocab

`trend` (63) · `comparison` (57) · `reference` (21) · `distribution` (4) · `workflow` (2)

### `domain` (tag/entity context) — controlled vocab

`markets` (56) · `business` (41) · `ai` (20) · `unknown` (14) · `geography` (6) ·
`health` (3) · `science` (2) · `energy` (2) · `education` (2) · `personal-reference` (1)

### Tag categories (dense, evidence-grounded)

- subject/topic: `crypto`, `gdp`, `benchmark`, `models`, `economics`, `ranking`, `network`
- geography tags: `india`, `countries`, `world`
- form tags (when label is coarse): `pie`, `scatter`, `bubble`, `radar`, `candlestick`
- signal tags: `trend`, `comparison`, `reference`, `distribution`

### Entities (`{kind,value}`)

`metric` (e.g. GDP, market cap, accuracy), `org` (companies, models), `place`
(countries/regions), `asset` (BTC, ETH, equities), `time_range` (axis span).

### Lane fields (`fields`, lane-owned only)

`chart_type` (must equal the chartType label), `axes` (x/y described), `key_finding`
(one neutral sentence), `signal` (= signalType vocab), `trend` (direction/magnitude).

### Chart media note (drives packet preview)

- 143/147 pending charts resolve to a real image; **4 are `.mp4` video frames**
  (e.g. *Energy Mix United States*). Video-only chart rows carry no still image, so they
  must **not** be the first packet preview and must not be annotated without a frame
  extraction. Packet preview now prefers an image-backed pending chart; the 4 video rows
  are surfaced as a `video_only_pending` blocker count, not annotated blindly.

## MAPS lane

### Label field (`type` = `mapForm`) — controlled vocab

Real distribution across 169 classified maps:

| mapForm | count | what it looks like (visual pass) |
|---|---|---|
| `map/visualization` | 103 | data-styled / digital map, choropleth, value-by-region |
| `thematic infographic map` | 38 | designed infographic built on a map (cost-of-X by country) |
| `physical/topographic map` | 9 | terrain, relief, 3D, satellite-render landform |
| `route/planning map` | 7 | routes, transit, plan/zoning, directions |
| `satellite/screenshot map` | 6 | satellite imagery / map-app screenshot / night lights |
| `historical map` | 6 | old / hand-drawn / antique cartography |

### `subject` (lane field) — controlled vocab

`general map interest` (120) · `economics` (11) · `demographics` (10) · `water` (6) ·
`terrain` (4) · `resources` (3) · `infrastructure` (3) · `real estate` (2) ·
`history` (2) · `culture` (2) · `cost of living` (1) · `climate` (1)

### Tag categories

- region: `india`, `karnataka`, `bengaluru`, `africa`, `europe`, `world`, `global`, `states`
- theme: `infographic`, `thematic`, `physical`, `route`, `satellite`, `historical`
- subject: `economics`, `demographics`, `water`, `terrain`, `resources`

### Entities (`{kind,value}`)

`place` (country/state/city), `region` (continent/zone), `feature` (river, range, road),
`metric` (the value mapped: cost, population, density).

### Lane fields (`fields`, lane-owned only)

`visible_text` (OCR of labels/legend/title), `inferred_place` (best place guess),
`map_form` (must equal the mapForm label), `subject` (= subject vocab),
`features` (notable visual features: legend, scale bar, choropleth, pins).

## X lane (unchanged vocab, included for completeness)

Label field `type` = `content_type`: `news`, `tool`, `opinion`, `thread`, `promo`,
`personal`. Lane fields: `key_points`, `content_type`, `repos`, `domains`, `claim`.
Packet is the full tweet entity (post + comments + thread + images + videos + github +
repo/page snapshots + metrics), never the bare tweet text.

## How this feeds the system

1. `backend/children/_shared/annotation.py` → `LANES[type].label_vocab` carries the
   controlled label set above; `PROMPTS[type]` names the vocab + field schema explicitly.
2. `/api/annotation/overview` and `/api/annotation/packet-preview` expose `label_vocab`,
   `label_policy`, `tag_policy`, and lane `fields` so the operator can inspect the exact
   labeling boundaries before any paid run.
3. The Annotation side panel renders the label vocab as chips and shows the tag / entity /
   field policy, so "what label space the model is allowed to use" is visible on screen.
