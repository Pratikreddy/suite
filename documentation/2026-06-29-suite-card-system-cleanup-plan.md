# Suite Card System Cleanup Plan - 2026-06-29

Scope: planning only for the current Suite UI in `/Users/p/Desktop/suite/frontend/suite.html`, grounded in the live proof screenshots under `/Users/p/Desktop/suite/agent-ops/proof/2026-06-29-after-snappy-ui`.

Non-goals:
- Do not rewrite the frontend into React or another framework. Keep Suite as HTML + backend API + existing inline JS/CSS.
- Do not change backend behavior as part of the card cleanup. Any API field below is a display contract request for a later implementation phase.
- Do not invent fake data, hardcode display counts, or use static wallet/balance/news totals.
- Do not hide table overflow by dropping data silently. Use snippets, column controls, and read-more.
- Do not collapse Palimpsest father rows into child/internal labels. Product-facing labels stay Palimpsest-first unless the surface is explicitly child/internal detail.

## Current Card Bug Inventory

### 1. Suite overview cards and status cards

Evidence: `01-suite-overview.png`; targets: `renderSuiteOverview`, `renderSuiteTable`, `sourceBadge`, `suiteDeltaMeta`, `laneCards`, `suiteColumnGroups`, `suiteFieldGroups` in `frontend/suite.html`.

Symptoms:
- Service metrics in the top row use `.metric` cards with variable label height. Long service names, ports, and source text wrap unpredictably and make same-purpose cards look different.
- The Palimpsest parent status card mixes source lineage, mother table detail, row count, freshness, a progress bar, size, and narrative guidance in one visual block. This reads like a dashboard card, data contract card, and status card at the same time.
- Child table rows look like large progress rows but represent source-detail/internal tables. The progress bars imply completion or health even when they are only relative row-count bars.
- Counts such as `0 total rows` can be technically dynamic but visually overemphasized. Prior Suite feedback says visible normalized counts can mislead when they are internal rows or API limits, so counts need source context and an explicit "not product count" label where applicable.
- Sidebar stream counts are compact, but the same numbers compete with status cards and make the page feel count-heavy instead of Palimpsest-first.
- Menu cards in the Suite subnav use regular button/card treatment but do not have a compact selected/disabled/loading contract. They should be a navigation list, not content cards.

### 2. Annotation lane cards

Evidence: `03-annotation-kanban.png`; targets: `annotationKanban`, `annStageCard`, `annProgressHtml`, `annotationSkeleton`, `openRouterWalletDropdown`.

Symptoms:
- Lane cards use `.source-card`, which is also used for Suite rows and skeleton cards. The class name is too generic for annotation workflow cards.
- Metadata lane cards combine title, status, model, media mode, field count, prompt editor, preview controls, packet controls, and annotated-review CTA in one compact box. This makes the card height depend on whether the detail panel is open.
- Annotated lane cards place three `.metric` cards inside a lane card. On narrower widths, the metric cards become cramped and can overemphasize raw annotation counts without enough source contract context.
- Prompt/input/output details are real and useful, but they should not define the card's default height. They belong behind a fixed-height drawer or source-detail panel pattern.
- Drag/drop affordance is hidden in the title tooltip. Cards need clear fixed hit zones and state labels for ready, running, blocked, and complete.
- Spend and OpenRouter wallet display is dynamic, but it shares card styling with content cards. Wallet/balance should be a utility/status card with explicit "provider live" or "unavailable", never a static balance.

### 3. Annotation review cards and table snippets

Evidence: `04-annotation-review-page1.png`; targets: `showAnnViewer`, `annViewerControls`, `annTable`, `annCards`, `annRenderCell`, `annTextCell`, `annMediaHtml`, `bindAnnViewer`.

Symptoms:
- Review cards are better than raw giant table rows, but they still vary too much in height because each selected column renders as a full field block.
- Long values are clamped with `Read more`, but the card itself is not height-limited. A card with many selected columns can extend below the viewport and make the grid uneven.
- The first card shows media, entity, cost, tokens, model, gist, and more fields competing for vertical space. It needs a clear hierarchy: media strip, identity, key metrics, 2-3 snippets, then optional details.
- The table view has column picker support, but snippet cells are still tied to selected columns without per-column display modes. Some columns should be one-line chips, some 2-line snippets, some 5-line review fields.
- Media thumbnails are capped to four refs, but broken or blank images can leave uneven white/empty blocks in the card grid.
- Header text includes row count, query latency, media count, limit, cap, run id, and source label. This should be split into source badge, pagination, and compact latency pill.

### 4. Tool cards and tool menu cards

Evidence: `05-tools-media.png`, `06-tools-meeting-screenshots.png`, `07-tools-bots.png`; targets: `renderToolsShell`, `renderSelectedTool`, `metricGrid`, `renderToolAi`, `renderToolX`, `renderToolFinance`, `renderToolNotes`, `renderToolMedia`, `renderToolMeeting`, `renderToolAgentOps`, `renderToolBots`.

Symptoms:
- The tool menu uses card-like buttons with the same visual weight as content cards. It should read as a compact navigation rail with fixed button height and ellipsis labels.
- Tool pages each define their own card header pattern. Some use `h2` with a floating `.srctag`, some use `.card-head`, some use plain card body content. This creates inconsistent source-label placement.
- Placeholder tools such as Bots and Agent Ops are visually sparse but still use large content cards. Empty/reserved states should be compact and explicit about source status.
- Tool metric cards are generic `.metric`, but metrics differ: counts, source labels, live provider state, selected rows, and status are not the same card type.
- Action history is a table inside a card with unbounded output text. It needs table-snippet cell rules and column picker or fixed visible columns for small screens.

### 5. Newspaper cards

Evidence: `02-newspaper.png`; targets: `renderNewspaper`, `paperSlot`, `newspaperCard`, `newspaperCardSide`, `renderArticle`.

Symptoms:
- Fixed newspaper slots are working visually, but story cards still allow summaries to dominate the card. Lead card text especially can look like a dense paragraph instead of a news snippet.
- Section headers show counts such as `3 shown of 2,014`. This is dynamic, but it can read as product volume rather than section availability. The count needs a clearer label, e.g. "3 visible / 2,014 available from source".
- Source label appears in the masthead, but individual story cards do not show whether a story is Palimpsest father, a child/internal exception, or a linked external item.
- `Link`, `Thread`, and `Video` chips live in the thumbnail side column. This is useful, but chip overflow and missing thumbnails can leave a card with weak hierarchy.
- Article detail uses a definition list with long paths and media refs. Those are source-detail fields and need a source-detail card/table-snippet treatment rather than full-width raw path dumps.

### 6. Media cards

Evidence: `05-tools-media.png`; targets: `renderToolMedia`, `mediaCard`, `.media-grid`, `.media-card`.

Symptoms:
- The media grid has a good base thumbnail card, but titles can wrap to multiple lines and make card heights uneven.
- Metadata row and tags compete with summary text. The card should choose a primary snippet and move secondary metadata into compact chips.
- Some cards have useful thumbnails; others are dark or code-like previews. Thumb behavior should be explicit: top-left object position for screenshots and contained mode for document/code captures where cropping hides the real signal.
- The metric row hardcodes semantic labels like `media_library` and `palimpsest` in metric cards. Those should be source/status chips, not numeric metric cards.
- The ingest result can call `renderToolMedia()` immediately after setting result text, which risks clearing the visible result. The plan should preserve result feedback in a status card during implementation.

### 7. Meeting cards and meeting screenshot cards

Evidence: `06-tools-meeting-screenshots.png`; targets: `renderToolMeeting`, `selectMeeting`, `meetingScreenshotsHtml`, `meetingEmpty`.

Symptoms:
- Meeting list rows are compact enough, but each row's detail string includes video size, transcript chars, screenshots, and frames in one free-form line. This needs consistent chips and truncation.
- The meeting detail hero uses video plus four metric cards, which works, but source label is only in the meeting list header. The selected meeting detail should state Palimpsest father source and artifact validation state.
- Screenshot cards show image, time, transcript/OCR excerpt, score, and bytes. The excerpt is a good snippet but needs a fixed line limit, consistent read-more target, and no spill into the next screenshot row.
- Screenshot thumbnails all use the same crop behavior. For meeting screenshots, top/center object positioning is often better than generic cover, and the overlay should open the full resolved media path.
- Parallel Context and Artifacts use `.row` cards with long paths. They should become source-detail cards with path snippets and a copy/open action area.

### 8. Sidebars, menus, and small navigation cards

Evidence: all screenshots; targets: static sidebar markup, `renderRecentNav`, `renderStreams`, `renderToolsShell`, `renderSuite`.

Symptoms:
- The left sidebar stream rows are useful but use counts without explaining product vs internal source. The page header says Palimpsest, but child/internal exceptions are not visible beside individual stream counts.
- Recent/tool/suite nav buttons share card-like styles with content cards. They need a nav-item pattern: fixed height, selected state, icon slot, ellipsis label, optional small count/status slot.
- Collapsed menus currently hide labels but keep the same card rhythm. Collapsed state needs fixed square icon buttons with title tooltips, not compressed content cards.

## Unified Card Taxonomy

Use one set of reusable CSS/rendering primitives inside `suite.html`, not one-off per page cards. These can be plain functions that return HTML strings and classes; no framework change is needed.

### Compact card

Purpose: dense list item or workflow item.

Surfaces:
- Annotation lane cards.
- Tool menu rows.
- AI thread rows.
- Meeting list rows.
- X post rows.
- Suite child table rows when not showing detail.

Rules:
- Fixed min height and max height by variant: `compact-sm` 56-72px, `compact-md` 88-120px, `compact-lg` 132-160px.
- One title line by default, two lines max for content titles.
- Metadata uses chips or a single muted line, never unbounded prose.
- Card actions live in a bottom or right action slot, not mixed into paragraph text.

### Media card

Purpose: thumbnail-led item with one primary title/snippet and small metadata.

Surfaces:
- Media library cards.
- Meeting screenshot cards.
- Newspaper story cards with thumbnails.
- Annotation review media strip.

Rules:
- Stable thumbnail aspect ratio: 16:10 for screenshot/media grids, 4:3 for compact evidence strips, newspaper side thumb fixed to the existing small column.
- `object-fit: cover` only when crop is acceptable; use `object-fit: contain` or `object-position: top left` for screenshots, documents, code, tables, and UI captures.
- Image load failure removes only the image slot and preserves card layout with an explicit "media unavailable" chip if the API supplied a path.
- Title two lines max, snippet three lines max, metadata one line max.

### Metric card

Purpose: one number/date/status plus label.

Surfaces:
- Service uptime row.
- Finance counts.
- Meeting duration/video/screenshots/transcript metrics.
- Annotation annotated/left/coverage counts.
- AI usage totals.

Rules:
- Metric card must not contain source lineage, file paths, paragraphs, or multi-field explanations.
- Numeric values come from API payloads only. If a value is unavailable, show `-` with an unavailable reason in adjacent status text, not `0`.
- Do not use a metric card for static labels like `media_library` or `palimpsest`; those are source/status chips.
- Use tabular numbers and cap label to two lines.

### Review card

Purpose: human review of one annotated/source item.

Surfaces:
- Annotation review card mode.
- Future review pages for AI, media, and source-detail rows.

Rules:
- Fixed card height with internal scroll only for expanded detail, not default view.
- Required regions: media/evidence strip, identity, cost/tokens/status strip, primary snippet, secondary snippets, detail action.
- Default selected fields should be curated by lane, not every available column.
- Read-more opens an in-card expansion or side panel with the full field values.

### Table snippet cell

Purpose: table values that can contain long text, JSON, paths, model IDs, or source refs.

Surfaces:
- Annotation table.
- Action status table.
- Article source details.
- Suite table detail previews.

Rules:
- One-line cell for IDs, paths, status, model, cost, and dates.
- Three-line cell for summaries and snippets.
- Five-line max only for review-specific content.
- Long JSON should be collapsed with a label and row count/key count, then read-more.
- Column picker required for any table with more than six meaningful columns.

### Status card

Purpose: live state, blocked state, loading state, or unavailable state.

Surfaces:
- OpenRouter wallet.
- Annotation spend cap.
- Action status.
- Tool placeholders.
- Suite service health.
- Empty states.

Rules:
- Status card names the state first: `Live`, `Blocked`, `Unavailable`, `Reserved`, `Loading`, `Empty`.
- Include latency only when measured live in the current page/API response.
- Loading uses skeleton rows shaped like the final cards.
- Empty states state the source queried and the condition, e.g. "No media rows returned from child table/internal media".

### Source-detail card

Purpose: internal/source lineage detail that is not the primary product card.

Surfaces:
- Suite child table details.
- Article detail source refs and media refs.
- Meeting artifacts and parallel context.
- Annotation packet/preflight detail.
- Finance selected transaction source fields.

Rules:
- Always show source label: `source: Palimpsest father` or `source: child table/internal -> Palimpsest father` or named exception such as Switchboard.
- Long paths and refs are one-line snippets with open/copy action.
- Use grouped key/value rows, not paragraphs.
- Do not display these fields as if they are product-facing headlines.

## Reusable Rendering Rules

### Text and snippets

- Titles: one line by default, two lines max for story/review titles.
- Summaries: three lines max in cards, four lines max for lead newspaper stories.
- Review snippets: five lines max only in review cards and table cells.
- IDs, source refs, model IDs, run IDs, and paths: one line with ellipsis plus full value in title/expanded detail.
- Read-more appears only when text exceeds the visible contract. It must toggle to `Collapse` or open a detail panel with the exact full text.
- Avoid giant text blocks in cards. Full transcript, JSON, path lists, and article/source refs belong in source-detail panels.

### Fixed heights and responsive grids

- Define card variants in CSS, e.g. `.ui-card`, `.ui-card.compact`, `.ui-card.media`, `.ui-card.review`, `.ui-card.status`, `.ui-card.source-detail`.
- Use grid tracks that cannot be resized by content: `grid-template-rows: auto auto minmax(0,1fr) auto` for review cards.
- Set `min-width:0` and `overflow:hidden` on all card children that can contain user/source text.
- Desktop review/media grids should use `repeat(auto-fill, minmax(...))` with card max heights. Mobile should collapse to one column with the same snippet limits.
- Card interiors may scroll only when the user explicitly expands a detail area.

### Media thumbnails

- Media library and meeting screenshots: 16:10 thumbnail, fixed height through aspect ratio.
- Annotation media strip: max four thumbnails, fixed 112x78 or a responsive equivalent.
- Newspaper side media: keep small fixed side thumb, but missing images should not reserve awkward blank space.
- Use `loading="lazy"` and preserve click-to-overlay for full image.
- For screenshots/documents, prefer top-left or contain behavior where cropping would hide the important content.

### Loading, empty, blocked, and unavailable states

- Skeletons should match final card shape: metric skeleton for metrics, compact skeleton for rows, media skeleton for media grids, review skeleton for annotation cards.
- Empty cards name the source and table/endpoint queried.
- Blocked cards include the blocker and next useful action, but no fake rows.
- Unavailable provider cards show unavailable reason and latency/error if present.

### Counts and latency

- Counts must name their basis: `visible`, `available from source`, `father rows`, `child/internal rows`, `selected screenshots`, `provider tokens`, or `API limit`.
- Never show API limits as data counts.
- Never show `0` for unknown. Use `-` and an explanatory status if the API did not return a measured count.
- Latency belongs in a small status pill or detail line, not in content titles.

## Data-Contract Rules

### Source labels

Every card that represents source data must expose the source contract:
- Product-facing rows: `source: Palimpsest father`.
- Child/internal detail: `source: child table/internal -> Palimpsest father`.
- Named exception: `source: Switchboard ledger` or another explicit non-Palimpsest source.
- Provider/live utility: `source: provider live`, with provider name and latency/error if available.

Apply to:
- Newspaper masthead and each article/story detail.
- Annotation overview, lane cards, review viewer, and packet side panel.
- Media cards and media ingest status.
- Meeting list/detail/screenshot/artifact cards.
- Suite overview parent/child cards.
- Tool placeholders and tool metric headers.
- Sidebar stream counts where the count is child/internal or derived.

### Dynamic data only

- Do not hardcode wallet balances, news counts, stream counts, media counts, finance counts, token counts, or service counts.
- Static labels are allowed only as labels, never as measured values.
- If a count is intentionally compact or deferred, say so: `exact count deferred`, `shown from API page`, or `available from source`.
- For newspaper section counts, preserve API-provided `shown`, `total_available`, `has_more`, and `per_section_limit`; display them as visible/available, not as authoritative global product totals.

### Required API/display fields for later implementation

These are display-contract asks, not permission to edit backend in this planning task:
- Common: `source_label`, `source_contract`, `display_count_basis`, `has_more`, `latency`, `last_refreshed_at`.
- Cards with text: `title`, `summary_snippet`, `full_text_available`, `detail_ref`, `snippet_source_field`.
- Media: `media_kind`, `thumb_mode` (`cover`, `contain`, `top-left`), `thumb_path`, `full_media_path`, `media_available`, `media_error`.
- Review rows: `viewer_columns`, `default_view_columns`, `field_display_modes`, `row_source_label`, `telemetry_summary`.
- Status/provider: `state`, `state_reason`, `provider_live`, `provider_latency_ms`, `provider_error`.
- Counts: `visible_count`, `total_available`, `count_basis`, `limit`, `offset`.

## Implementation Phases

### Phase 1 - Add card primitives in `suite.html`

Targets:
- CSS block around existing `.card`, `.metric`, `.row`, `.source-card`, `.media-card`, `.shot-card`, `.paper-card`.
- JS helpers near `esc`, `bytes`, `usd`, `media`, `sourceBadge`, and `metricGrid`.

Work:
- Introduce reusable CSS classes for card variants without deleting existing class names immediately.
- Add helpers:
  - `cardShell(kind, attrs, body)`.
  - `sourceLabel(label, mode)`.
  - `snippet(text, lines, opts)`.
  - `metaChips(items, opts)`.
  - `metricCard(value, label, opts)`.
  - `mediaThumb(ref, opts)`.
- Move generic read-more behavior out of annotation-only code so media, screenshots, newspaper, action table cells, and review cards use the same mechanism.
- Keep existing API paths and event handlers.

### Phase 2 - Annotation review/table cleanup

Targets:
- `annTextCell`, `annRenderCell`, `annTable`, `annCards`, `annViewerControls`, `showAnnViewer`, `bindAnnViewer`.

Work:
- Split field rendering modes: one-line ID/status, three-line snippet, five-line review field, chip list, JSON summary, media strip.
- Keep column picker, but add curated defaults by lane when API supplies `default_view_columns`.
- Make review cards fixed-height by default with clear media, identity, telemetry, snippets, and detail action zones.
- Put full values behind read-more/detail panel, not in the default card.
- Keep `total_tokens` provider total semantics. Token details are components and must not be added on top of provider totals.

API fields useful later:
- `field_display_modes`, `default_view_columns`, `row_source_label`, `snippet_source_field`, `full_text_available`.

### Phase 3 - Annotation lane card cleanup

Targets:
- `annotationSkeleton`, `annotationKanban`, `annStageCard`, `annProgressHtml`, `annSideRender`, `annSideBody`.

Work:
- Convert lane cards to compact workflow cards with fixed height in default state.
- Move prompt editor and packet preview out of default card height into a detail drawer/side panel.
- Replace nested metric cards in lane cards with compact metric chips for annotated/left/coverage.
- Make ready/running/blocked/complete status explicit in the card header.
- Keep drag/drop, but add a visible run action area and blocked state.

API fields useful later:
- `status_label`, `blocked_reason`, `display_metrics`, `run_state`, `source_label`.

### Phase 4 - Tool and sidebar card normalization

Targets:
- `renderToolsShell`, `renderSelectedTool`, `metricGrid`, `renderRecentNav`, `renderStreams`, `actionHistory`.

Work:
- Convert tool menu and Suite menu buttons to a nav-item pattern with fixed height, icon slot, ellipsis label, selected state, optional count/status slot.
- Replace generic `metricGrid` with metric cards that require count basis and unavailable handling.
- Convert action history table cells to table snippets; truncate output and progress strings with read-more/detail.
- Ensure placeholder pages use status cards, not large empty content cards.

API fields useful later:
- Tool registry should expose `source_label`, `source_contract`, `status_label`, and optional `display_count`.

### Phase 5 - Newspaper card cleanup

Targets:
- `renderNewspaper`, `paperSlot`, `newspaperCard`, `newspaperCardSide`, `renderArticle`.

Work:
- Keep the current fixed newspaper layout, but enforce title/summary line limits by role: lead, normal, side-thumb.
- Display section counts as `visible / available from source`, with `section cap` in a small source/status chip.
- Add story-level source label in article detail and source-detail panel.
- Move raw refs/media paths in article detail into source-detail cards with path snippets and open buttons.
- Keep all story counts dynamic from `/api/newspaper` payload.

API fields useful later:
- `card.source_label`, `card.count_basis`, `card.summary_snippet`, `card.full_text_available`.

### Phase 6 - Media and meeting screenshot cleanup

Targets:
- `renderToolMedia`, `mediaCard`, `renderToolMeeting`, `selectMeeting`, `meetingScreenshotsHtml`.

Work:
- Make media cards fixed-height with title two lines, summary three lines, metadata chips one line, tags capped.
- Use thumbnail mode by media kind; screenshots/doc captures should avoid destructive cropping.
- Preserve ingest status in a status card after action starts/completes.
- Convert meeting screenshot cards to a fixed media-card variant with time, transcript/OCR snippet, score/size chips, and read-more/detail.
- Add source/validation state to selected meeting detail and artifact/source-detail cards.

API fields useful later:
- `thumb_mode`, `media_available`, `artifact_validation_state`, `source_label`, `snippet_source_field`.

### Phase 7 - Suite overview/source-detail cleanup

Targets:
- `renderSuiteOverview`, `renderSuiteTable`, `laneCards`, `suiteColumnGroups`, `suiteFieldGroups`, `suiteIdContract`, `sourceBadge`, `suiteDeltaMeta`.

Work:
- Split overview into service status cards, Palimpsest father card, and child/internal source-detail list.
- Remove progress-bar semantics from relative child row counts unless explicitly labeled as relative scale.
- Make parent vs child/internal source labels visually consistent.
- Convert column/data-point/lane cards into source-detail cards with fixed height and overflow rules.
- Keep warnings and violations visible as status cards.

API fields useful later:
- `display_count_basis`, `product_visibility`, `source_contract`, `status_reason`.

## QA Checklist

Required screenshots after implementation:
- Desktop 1600x1000:
  - Suite overview.
  - Suite child table detail.
  - Newspaper.
  - Newspaper article detail.
  - Annotation Kanban.
  - Annotation review cards.
  - Annotation review table with column picker open.
  - Tools media.
  - Tools meeting screenshots.
  - Tools AI threads with a selected thread.
  - Tools finance selected transaction.
  - Tools placeholder page.
- Mobile/narrow viewport:
  - Annotation review cards.
  - Newspaper.
  - Tools media.
  - Meeting screenshots.
  - Suite overview.

Visual assertions:
- No card text spills outside its border.
- No card title pushes controls out of view.
- Review/media grids keep stable card dimensions.
- Read-more appears only for truncated content and reveals exact full text.
- Column picker persists selected columns and never leaves the table with zero useful columns.
- Missing media does not collapse neighboring cards unpredictably.
- Source label is visible on source-backed surfaces.
- Child/internal exceptions are labeled as child/internal and do not look like Palimpsest father product cards.
- Counts show basis: visible, available, father rows, child/internal rows, provider tokens, API page, or limit.
- No static wallet/balance/news/finance/media counts.

Latency checks:
- Capture page-level load latency for Suite overview, annotation overview, annotation rows, media, meeting detail, and newspaper.
- For annotation review, verify row query latency stays visible but does not dominate the header.
- For provider/wallet status, verify live provider latency or unavailable reason is displayed.
- Verify skeleton/loading states appear for slow annotation and tool loads and match final card shape.
- Do not restart services for QA. Use the already running stack and existing screenshot harness.

Regression checks:
- Annotation drag/drop still starts only real runs after preflight and never starts paid annotation from a display-only action.
- OpenRouter wallet never shows a fake balance.
- Token display uses provider `total_tokens` as the total and does not add detail fields again.
- Newspaper story rotation still uses live payload cards and no hardcoded section data.
- Media overlay still opens full media.
- Meeting screenshot overlay still opens resolved media.
- Action history still auto-refreshes running actions without unbounded table text.

## Top 10 Highest Priority Card Fixes

1. Annotation review cards: enforce fixed review-card structure with media, identity, telemetry, snippets, and detail action; stop selected columns from making giant cards.
2. Annotation table cells: standardize snippet modes and keep column picker as the table escape hatch for wide data.
3. Annotation lane cards: move prompt/packet/editor content out of default card height and into the side/detail panel.
4. Source labels everywhere: make Palimpsest father vs child/internal vs named exception visible at card level where relevant.
5. Count basis: change every visible count to state whether it is visible, available, father rows, child/internal rows, provider tokens, API page, or limit.
6. Media cards: fix title/tag/summary line caps and choose thumbnail behavior by screenshot/document/image type.
7. Meeting screenshot cards: fixed media-card variant with transcript snippet, score/size chips, and read-more/detail.
8. Tool and Suite menus: convert card-like nav buttons into compact nav items with fixed dimensions and ellipsis.
9. Newspaper story cards: tighten snippets and story-level source/detail handling while keeping the fixed newspaper layout.
10. Action/source-detail tables: apply table-snippet cells and read-more to action output, article source refs, artifact paths, and source-detail rows.
