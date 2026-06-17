# Doc Generator — Prod (.253) Deploy Notes

_Reviewer note, 2026-06-15. Subject: deploying the new build (currently on test **.114**) to prod **.253**._

## Environments
- **Test .114** (`148.66.152.114:8000`) = new build. Local source: `/Users/p/Downloads/docgenjune2026`. Verified working (Febrian → 4 yrs, Eko → 15 yrs; 24 random resumes, headline==summary every time).
- **Prod .253** = current live build. Local snapshot: `/Users/p/Downloads/docgenjuneprod2026`.
- Local canonical repo / backup target: `/Users/p/Desktop/work/zapp/docgenerator` (git repo → `pratikreddy9` per work-folder routing).

## What differs: prod (.253) → new build

| File | Prod | New | Change |
|---|---:|---:|---|
| main.py | 947 | 1543 | +596 lines, ~29 new functions |
| prompts.py | 180 | 248 | reporting-manager rule, duration examples, total_experience, structured summary fields |
| docx_generator.py | 681 | 682 | headline year now computed (not regex) |
| requirements.txt | 32 | 33 | **+ opencv-python-headless>=4.10.0.84** (face detection) |
| config.py | — | — | unchanged |

### Functional areas added in the new build
1. **Candidate photo** — accepts URL / single base64 / base64 list; opencv face detection picks the best photo; if no face, skips image and returns `X-DocGen-Warning: candidate_photo_no_face_detected` (PDF still streams). (`save_best_candidate_photo_base64`, `_candidate_photo_*`, `attach_docgen_warning_headers`.)
2. **Reporting manager** — `normalize_reporting_details` + prompt rule: never infer; "-" unless explicitly stated.
3. **Work experience / years** — `compute_total_experience` computes total from extracted dates (Present/Now = current date, both words supported); `validate_total_experience` + `validate_duration_flags` cross-check the model and log mismatches; `build_professional_summary` server-constructs the summary so the model never writes the years number. Headline + summary draw from the one computed value.
4. **File hygiene** (see below).
5. **Observability** — `log_docgen_event`, `estimate_openai_cost_usd`, structured `DOCGEN_*` log lines.

## The junk-files issue (the ~1000 dirs / ~7000 images on .253)

**Root cause in prod:**
- `generated_docs/` accumulates — prod **saves every generated doc to disk** (`GENERATED_DOCS_PATH`, served via `FileResponse` + `GET /download/{filename}`).
- `temp_images/` accumulates — prod writes client/candidate images and **never cleans them up** (~7000 "client image …" files).

**New build fixes both — going forward:**
- Generated docs are **no longer written to disk** — streamed only (`StreamingResponse`). `GENERATED_DOCS_PATH`/`FileResponse` removed; `GET /download/{filename}` now returns **410 Gone**.
- `cleanup_temp_image_paths()` runs after **every** request (both PDF and DOCX branches), deleting the temp image + its `_resized` variant.

**⚠️ Manual cleanup still required:** the existing junk already on .253 is NOT deleted retroactively. After deploy, archive then clear `generated_docs/*` and `temp_images/*` on .253.

## ⚠️ Behavior change to verify BEFORE deploy
The old flow `POST /generate-cv → filename → GET /download/{filename}` is **gone** (410). New build returns the PDF/DOCX **stream directly** from `/generate-cv`. Confirm the zapp frontend / Indonesia integration consumes the stream and does **not** call `/download`, or it will break. (Test-server logs show direct streaming, so likely fine — but verify.)

## Backup plan (do before deploying to .253)
1. **Pull the *running* .253 code off the server** (scp/tar) — the live box may have drifted from `docgenjuneprod2026`. Keep this tar as the rollback artifact.
2. **Local git backup** in `zapp/docgenerator`:
   - commit/tag current prod baseline as `prod-pre-deploy-2026-06-15` (rollback point),
   - bring in the new build on a deploy branch, commit, **push to `pratikreddy9`** (run `gh auth status` + `git remote -v` first per routing rules).
3. DB: no schema change — Mongo (`resumes_database` @ notify.pesuacademy.com) untouched; no migration needed.

## Deploy + cleanup runbook for .253 (operator)
1. Backup (above).
2. `pip install -r requirements.txt` (adds opencv-python-headless).
3. Deploy `main.py`, `prompts.py`, `docx_generator.py`, `requirements.txt`. (config.py unchanged.)
4. Restart service; `GET /health` → 200.
5. Smoke test: Febrian `0002c333-74db-11ef-b940-00ff24373787` → "4 years"; Eko `e41fdfb0-dcc8-47e9-a6c1-f08c6b783a93` → "15 years"; headline == summary.
6. Manual junk cleanup: archive then `rm` old `generated_docs/*` and `temp_images/*`.
7. Re-test a handful of random resumes from .253; confirm no new files accumulate in `temp_images`/`generated_docs`.

## Rollback
Restore the tar from step 1 (or `git checkout prod-pre-deploy-2026-06-15`), `pip install` old requirements, restart. No data to revert.
