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

---

## 2026-06-17 — Date-less resumes (Syed edge case) + Bitbucket sync

### What surfaced
Syed test-generated a record (`37fe3127`, test DB) that rendered "DevOps Engineer Experience" with no year and "Working Duration: Unknown" on every role. Root cause: the structured `resumes` records store experience as numbers (`totalExperience`, per-job `duration`), NOT as date ranges — `workingPeriod` is null on 100% of records in both DBs. Dates only exist in raw `resume_text`. So any resume WITHOUT a `resume_text` falls back to the dateless structured doc and the generator (which only read dates) showed "Unknown".

### Scale (read-only audit, both DBs)
- Prod: 34,145 resumes; 5,506 (~16%) have no `resume_text` -> would render "Unknown"; 4,857 of those have a `totalExperience` number that was being ignored.
- Test: 310 resumes; 128 (~41%) no text.

### Fix (2 files: main.py, prompts.py)
- `compute_total_experience`: fallback ladder — dates -> sum of per-role `duration_months` -> `total_experience.years`. Dates always win.
- `normalize_durations` (new): fills each Work Experience row's duration from `duration_months`, or from the per-job duration captured from the source record (positional, only when counts match). No more "Duration not specified" when the length is known.
- `_structured_resume_to_text` (new): no-text fallback now hands the model clean labeled text (Total Experience, per-role durations, etc.) instead of raw JSON.
- `get_resume_text`: captures `fallback_job_years` from the structured doc for the row fallback.
- prompts.py: tell the model to copy explicit duration/total numbers into `duration_months` / `total_experience.years` when dates are absent (extraction, not guessing).

### Verified live (test .114)
Syed `37fe3127` -> header "13 years", rows 1y/4y/2y/6y. FT samples + dated controls all correct. 17/17 regression tests pass (added 3 for the fallback ladder, row normalization, structured text).

### Bitbucket (zapp-resume-parser, branch master)
Committed + pushed: HEAD `c0dd6e3`. Added CHANGELOG.md, updated README.md + api.md. Emoji-scan gate in place (no emojis in tracked files).
- NOTE: commit `71cea81` briefly contained emoji log prints in main.py; `c0dd6e3` stripped them. Live tree is clean; the emoji commit remains in history (forward-only). Purge via history rewrite only if required.
- Local source of truth: `/Users/p/Desktop/work/zapp/docgenerator` (kept in sync, emoji-free).

### Still open
- Deploy the latest `main.py` to PROD `.253` (the row-fix was verified on test only).
- `.env` with live secrets is still committed on Bitbucket master — rotate + purge from history.
- Upstream: ask the parsing team why `workingPeriod` is null on 100% of structured records; populating it at parse time closes the gap at the source.
