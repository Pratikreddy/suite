# X V1 Controlled Backend Test - 2026-06-28

## Verdict

V1 is materially better than V0 for dense visual annotation. The model is now
using the full canonical packet and extracting visible/OCR text from media
instead of only summarising the post. Bulk annotation is still not recommended
until the UI review/dynamic packet panel is fixed, but the backend V1 contract is
now usable for controlled exact-row batches.

## Runs

| run_id | purpose | written | failed | spend |
|---|---|---:|---:|---:|
| `ann-x-v1-controlled-10-20260628` | first exact-row V1 sample | 8 | 2 | `$0.010177` |
| `ann-x-v1-schema-retry-2-20260628` | schema-only retry of the two failures | 0 | 2 | `$0.000000` |
| `ann-x-v1-healed-retry-2-20260628` | schema + response-healing + larger output budget | 2 | 0 | `$0.004520` |

## Backend Fixes Proven

| area | result |
|---|---|
| Existing annotation safety | exact annotated retries require `save_as_version=true` |
| Version preservation | successful rows have v1 as current annotation and previous annotation in `versions[]` |
| JSON reliability | schema-only was not enough; response healing plus 5000 X output tokens fixed the two hard rows |
| Live API reload | read API restarted on `8790` only; UI, Matrix, Metabase stayed running |
| Review endpoint | `/api/annotation/rows?type=x&limit=205` returns all 205 rows and 212 media refs |

## Controlled Row Quality

| row | topic | media/OCR behavior | judgment |
|---|---|---|---|
| `@danielhanchen` | DeepSeek DSpark paper/benchmark | 2 images, 64 OCR strings, 4 media descriptions | good after healed retry |
| `@thisguyknowsai` | MemPalace local memory tool | README-like screenshot OCR captured | good |
| `@sharbel` | Open Notebook / NotebookLM alternative | dense UI text extraction | good |
| `@DavidOndrej1` | tmux title card | simple visible title extracted | good |
| `@ryanvogel` | OpenCode card/repo | topic correct, label may be `tool` rather than `thread` | usable; label cleanup later |
| `@IlirAliu_` | real-time 3D reconstruction | visual scene described; little OCR expected | good |
| `@stats_feed` | wealth pyramid | chart OCR improved, but source image is partially cropped | usable with source-quality caution |
| `@Market_Mind_` | fashion companies pyramid | 64 OCR strings and entity-rich extraction | good after healed retry |
| `@VisualCap` | innovation clusters infographic | dense infographic OCR | good |
| `@MelihKarakelle` | phone + Raspberry Pi automation | correctly marks limited visual proof | good behavior; old pre-normalizer row has weak boolean typing |

## Remaining Risks

| risk | meaning | action |
|---|---|---|
| UI packet panel not dynamic enough | operator cannot trust the animation to show the active row packet | fix UI before bulk |
| review table usability | backend returns 205 rows, but UI must show them in a fixed scrollable review box | fix UI before bulk |
| old V1 field types | 8 rows written before boolean/number normalization have string scores/booleans | optional no-model normalization pass or leave as historical v1 sample |
| source image quality | cropped/blank images still limit extraction quality | route poor media to retry/source-repair queue |
| large-row JSON | dense rows need high output budget and response healing | keep 5000 X output tokens and healing on |

## Current Rule

Use exact-row V1 batches with `save_as_version=true`. Do not run blind bulk X
annotation until the UI review/dynamic packet defects are fixed and another
controlled backend batch remains stable.
