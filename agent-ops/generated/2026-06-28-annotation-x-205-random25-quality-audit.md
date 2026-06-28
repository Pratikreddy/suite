# X Annotation Quality Audit - Random 25 Media Rows

Date: 2026-06-28
Scope: X annotations currently visible through `/api/annotation/rows?type=x&limit=205`
Sample: 25 random media-backed rows from 205 annotated X rows
Seed: `20260628`
Contact sheet: `/Users/p/Desktop/suite/agent-ops/proof/2026-06-28-annotation-x-205-random25-contact.png`

## Executive Verdict

The current X annotation output is useful as a first-pass topic/gist layer, but it is not yet production-grade for visual/data understanding.

The model often identifies the topic correctly and usually extracts decent tags/entities. The failure is density and enforcement: visual rows do not consistently include `media_descriptions`, `media_ocr`, `extracted_text`, and `evidence_summary`, even when the image is the main evidence. Confidence is also over-calibrated: nearly everything is marked `1.0`, including rows with missing visual extraction.

Do not continue large paid X annotation until the prompt/output contract and validation gate are tightened.

## Aggregate Checks

| Metric | Value |
|---|---:|
| Annotated X rows checked by endpoint | 205 |
| Rows with media | 163 |
| Random media-backed rows manually audited | 25 |
| Sample rows with all 4 dense visual fields | 19 / 25 |
| Sample rows missing `media_descriptions` | 6 / 25 |
| Sample rows missing `media_ocr` | 9 / 25 |
| Sample rows missing `extracted_text` | 6 / 25 |
| Sample rows missing `evidence_summary` | 6 / 25 |

| Full 205 field coverage | Missing rows |
|---|---:|
| `media_descriptions` | 101 / 205 |
| `media_ocr` | 118 / 205 |
| `extracted_text` | 65 / 205 |
| `evidence_summary` | 65 / 205 |
| `claim` | 9 / 205 |
| `repos` | 147 / 205 |
| `domains` | 81 / 205 |

| Full 205 confidence distribution | Rows |
|---|---:|
| `1.0` | 198 |
| `0.99` | 1 |
| `0.98` | 4 |
| `0.96` | 1 |
| `0.95` | 1 |

## Manual Visual Audit

Score scale: 5 = dense and accurate; 4 = useful with minor gaps; 3 = topic right but incomplete; 2 = weak/shallow; 1 = wrong or unusable.

| sample | visual evidence | model output check | score | verdict |
|---|---|---|---:|---|
| A01 `@HowToPrompt__` | Monty README screenshot with visible title and feature text. | Correctly identifies Pydantic/Monty and extracts meaningful README text. Minor OCR truncation only. | 4.0 | Good enough. |
| A02 `@thisguyknowsai` | MemPalace screenshot with visible page/card text. | Topic is right, but no media description/OCR/extracted text. This is not dense visual annotation. | 2.5 | Retry required. |
| A03 `@Will_Yang_` | Computer screen with Jerry image and hand/video frame. | Captures AI-generated Jerry demo and discussion. Label `personal` is too weak; media OCR is low quality. | 3.5 | Useful, but relabel and improve visual detail. |
| A04 `@thecontrarian` | Line chart of Bangalore trip duration over time. | Extracts chart meaning and tooltip values well. Type `personal` is wrong; should be chart/data/opinion. | 3.5 | Keep content, fix label. |
| A05 `@ryanvogel` | OpenCode logo/title image. | Topic and repo are right, but no media/OCR fields. For a logo/card image this still should extract visible text. | 2.5 | Retry required. |
| A06 `@IndianTechGuide` | Indian passport, US cash, US flag. | Captures H-1B topic and visual theme. Good enough, though generic image does not prove the claim. | 4.0 | Good with source caveat. |
| A07 `@EconomyApp` | FIFA Sankey diagram with revenue/spend values. | Extracts the main figures and categories, including `$13B`, `$5.3B`, `$3.3B`, `$7.6B`. OCR itself is sparse, but summary is dense. | 4.0 | Good, but chart OCR should list all values. |
| A08 `@DavidOndrej1` | tmux title slide/video thumbnail. | Topic is right, but no media description/OCR despite visible large text. | 2.5 | Retry required. |
| A09 `@HowToPrompt__` | LEANN GitHub/trending screenshot with text-heavy page. | Main claim is right. Media description is useful, but OCR is too sparse for a text-heavy screenshot. | 3.5 | Acceptable, but OCR weak. |
| A10 `@skalskip92` | Football tactical overlay/video frame. | Captures DeepMind/Palmeiras/TacticAI and visual overlay. OCR noisy but not central. | 4.0 | Good. |
| A11 `@bearlyai` | MacBook Touch Bar close-up with Codex/Claude usage text. | Correctly identifies Touch Bar tracker and GitHub repo. OCR is noisy but captures enough. | 3.5 | Useful, but OCR cleanup needed. |
| A12 `@danielhanchen` | Text-heavy DSpark paper screenshot. | Topic is right, but no media/OCR/extracted text. This is a major miss because the image is the evidence. | 2.0 | Retry required. |
| A13 `@tom_doerr` | GitHub/tutorial screenshot: senior devs/system architect. | Correctly extracts repo, title text, tech stack hints, and purpose. | 4.0 | Good. |
| A14 `@theo` | X page/relevant-people screenshot with small post text. | Extracts `/goal` discussion from packet and image. Visual content is low-value, but output is reasonable. | 3.0 | Acceptable but not rich. |
| A15 `@mattshumer_` | WorldHopper 3D game screenshot. | Correctly describes 3D game, Fable, ThreeJS, GPT-Realtime context. | 4.0 | Good. |
| A16 `@sharbel` | Open Notebook product/page screenshot. | Topic is right, but no media/OCR fields on a screenshot that visibly contains product UI text. | 2.5 | Retry required. |
| A17 `@mustafasuleyman` | Slide with seven Microsoft AI models. | Correctly extracts seven-model announcement and names visible model cards. | 4.0 | Good. |
| A18 `@bluntbrain` | Token problem diagram with before/after token counts. | Strong extraction: captures graph idea, token counts, 71.4x, impact recall, Tree-sitter/SQLite details. | 4.5 | Best sample. |
| A19 `@DataChaz` | Object detection/sorting line video frame. | Correct topic and visual description. Empty OCR is acceptable because image has little readable text. | 4.0 | Good. |
| A20 `@MengTo` | Codex/iOS simulator plugin video screenshot. | Topic is right and visual description exists, but no OCR and type `thread` is less useful than `tool`. | 3.5 | Useful, minor retry/label fix. |
| A21 `@Michael_J_Black` | FAB/Unreal marketplace screenshot. | Correctly identifies MetaHuman Animator MCC plugin and visual context. | 4.0 | Good. |
| A22 `@ruben_kostard` | Electric toothbrush CAD/video image. | Correctly describes CAD/toothbrush and discussion. Type `personal` is too weak; evidence row count is high. | 3.5 | Useful, relabel. |
| A23 `@IlirAliu_` | 3D reconstruction video frame. | Topic is right, but no visual fields; misses detailed scene description and visible geometry. | 2.5 | Retry required. |
| A24 `@OpenAIDevs` | Build iOS apps graphic. | Correctly extracts plugin purpose, repos, and visible graphic text. | 4.0 | Good. |
| A25 `@MelihKarakelle` | Old phone connected to Raspberry Pi/USB/Ethernet. | Correctly explains ADB/Raspberry Pi automation and describes the image. Empty OCR is fine here. | 4.0 | Good. |

## Quality Pattern

| Area | Current behavior | Audit judgment |
|---|---|---|
| Topic/gist | Usually correct. | Acceptable first pass. |
| Tags/entities | Often useful, sometimes too broad. | Acceptable with cleanup. |
| Visual description | Present on many rows, absent on too many. | Not reliable enough. |
| OCR/data extraction | Inconsistent; missing on text-heavy screenshots. | Fails the requirement. |
| Chart/diagram extraction | Good when present, but not enforced. | Needs hard validation. |
| Type labels | `personal` overused for tools/data/chart/video demos. | Needs label guard. |
| Confidence | Almost always `1.0`. | Untrustworthy. |
| Packet coverage | Some rows summarize comments/repos well; others only summarize the post. | Needs scoring and retries. |

## Required Fix Before More Paid Annotation

1. For any row with media, require non-empty `media_descriptions` and `extracted_text`.
2. For text-heavy screenshots, diagrams, charts, slides, docs, or UI screenshots, require non-empty `media_ocr`.
3. For charts/diagrams, require a structured `visual_data` field with visible labels, axes, values, series, categories, and units.
4. For every row, require `evidence_summary` that explicitly says what came from post text, comments, image/media, links/repos, and metrics.
5. Reject or retry rows that return only `claim`, `key_points`, `repos`, and `domains` when media exists.
6. Confidence must be capped below `0.85` if required media/OCR fields are missing.
7. Add QA fields: `visual_detail_score`, `ocr_present`, `packet_coverage_score`, `needs_retry`, `retry_reason`.
8. Add review UI columns for `media_descriptions`, `media_ocr`, `extracted_text`, and `evidence_summary`; gist/type/tags/entities are not enough.
9. Consider a two-pass path for expensive rows: cheap VLM dense extraction first, then DeepSeek/text model summarization/classification over the extracted packet.

## Pass/Fail Decision

| Question | Answer |
|---|---|
| Is the current annotation good enough for rough search/topic grouping? | Yes. |
| Is it good enough for the final dense visual annotation layer? | No. |
| Should the existing 205 be discarded? | No, keep them as first-pass annotations. |
| Should media-backed weak rows be retried after prompt/validation fixes? | Yes. |
| Should another large paid X run start before validation is enforced? | No. |
