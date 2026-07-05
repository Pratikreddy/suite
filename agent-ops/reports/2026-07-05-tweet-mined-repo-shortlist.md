# Tweet-mined repo shortlist — personal-data-OS building blocks

Date: 2026-07-05 (Claude, direct sweep)
Source: `x` child table, `row_type='github_repo'` — 277 rows, 245 distinct repos
captured from the operator's own tweets over the last ~4 months. Ranked by hand
against the actual problem: **a deep personal-data operating system** —
source lanes (pull boundaries) → child tables → palimpsest father → consumption
lanes (UI, RAG, Whis agent, planned Obsidian vault).

Rule applied (operator, verbatim intent): anything ≥75% close gets pulled
locally and investigated for the ONE part that solves our problem — we never
need the whole repo.

## Tier 1 — ≥75% match, pulled locally to `vendor/investigations/` (gitignored)

| Repo | Why it matches | The ONE part to take |
| --- | --- | --- |
| topoteretes/cognee | AI memory engine: entity/relationship graphs over personal data — this is exactly the "relationships later" stage of our Enrichment kanban | Their entity-relationship extraction pipeline shape (tasks → graph), not their storage |
| thomasjjj/Obsidian-OSINT-Entity-Extractor | Extracts entities from raw text into an Obsidian vault — directly the planned Obsidian consumption lane | Vault note format + entity→note linking convention |
| unclecode/crawl4ai | LLM-ready crawling with content extraction — hardens the x/web pull boundary | Their markdown-ification + content pruning of crawled pages |
| lwthiker/curl-impersonate | Browser-TLS-fingerprint HTTP — the X no-browser lite pull's biggest fragility is bot detection | Drop-in fetch layer for `x_discover_http.py` style pulls |
| microsoft/markitdown | Anything→markdown (docs, pptx, images w/ OCR) — universal ingestion normalizer for notes/media/gmail attachments | The converter registry pattern + individual converters |
| dineug/erd-editor | Interactive ERD editor — the diagram-first ask | Feed our live-data-snapshot.json into it for an interactive schema diagram |

## Tier 2 — strong partial match (50–75%), investigate before pulling

| Repo | Why | Part of interest |
| --- | --- | --- |
| DeusData/codebase-memory-mcp | MCP memory server — same shape as our palimpsest RAG MCP access lane | MCP tool surface design |
| memvid/claude-brain | Personal memory for Claude sessions | Retrieval/injection patterns for the aichats lane |
| rotki/rotki | Self-hosted personal finance data ownership | Bank-statement normalization patterns for finances lane |
| wendy7756/AI-Video-Transcriber | Video→transcript pipeline | Meetings lane alternate transcriber |
| rybbit-io/rybbit | Self-hosted analytics | The suite-wide activity-metrics ask (noted 0286e12) |
| openobserve/openobserve | Self-hosted observability | Telemetry ledger UI ideas; too heavy to adopt wholesale |
| D4Vinci/Scrapling | Adaptive anti-detection scraping | Fallback for x_scraper when recapture hits walls |
| firecrawl/firecrawl | Crawl+extract API | Compare against crawl4ai before choosing |
| browser-use/browser-use | LLM browser automation | Only if the no-browser X path dead-ends |
| oop7/YTSage | YouTube archiving UI | YouTube lane expansion beyond 8 rows |
| riddleling/iOS-OCR-Server | Phone-side OCR server | Notes lane (currently 0 rows) mobile capture path |
| tw93/Pake | Wrap web page as a native app | Ship suite.html as a phone app without a rewrite |
| yibie/skills-manager | Agent skills manager | Managing the new suite-sweep skill family |

## Tier 3 — captured but off-problem (recorded for completeness)

OSINT tooling (GeoIntel, SearchPhone, OSINT-Tools-Nigeria …), fingerprinting,
security research (obscura, PureMac), games/hardware (romm, scrcpy, librepods),
misc AI demos (brain2qwerty, fast-alpr, presenton …) — 200+ repos, no direct
part-to-take for the data OS. They stay queryable in the x table.

## Where things live

- Pulled code: `vendor/investigations/<repo>` — shallow clones, **gitignored**
  (never committed into this repo; they are other people's code under their
  own licenses, present locally for investigation only).
- This report is the durable record; re-derive the candidate list any time with:
  `SELECT title, summary FROM x WHERE row_type='github_repo'`.

## Next investigation step (not done in this sweep)

For each Tier-1 repo: 30-minute pass, identify the exact files implementing
the "ONE part", write findings + adopt/adapt/reject decision into a follow-up
agent-ops report. Do NOT wire anything in before that report exists.
