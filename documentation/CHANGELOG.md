# Suite Changelog

This is the central human-readable changelog for Suite. Older topic-specific
logs remain in `documentation/`; Agent Ops canonical ledgers remain the
append-only operational record.

## 2026-07-03 - Desktop defaults stopped and path policy centralized

- Added `backend/path_policy.py` as the central code policy for local roots:
  Suite root, Desktop, `main`, `work`, provider roots, and Suite-owned media
  and meeting inboxes.
- Stopped media screenshot batch ingest from defaulting to Desktop. The default
  root is now `data/children/media/inbox`; explicit roots are still accepted.
- Replaced the meeting "Scan Desktop" action with "Scan inbox" using
  `data/children/meetings/inbox`.
- Updated the meetings contract so the source lane and tool route name the
  Suite meeting inbox instead of Desktop.
- Removed hardcoded provider-root literals from active lane/tool code for
  PratikR public data, finance, X/Twit, XScrapin, annotation media refs, and
  legacy meeting MLX fallback.
- Made `Suite Control.command` derive its root from its own directory instead
  of hardcoding `/Users/p/Desktop/suite`.
- Cleaned Desktop to the intended top-level shape: `main`, `suite`, `work`,
  plus the Suite launcher app and macOS metadata.
- Moved local artifacts:
  - `google-photos-trips` -> `/Users/p/Desktop/main/google-photos-trips`
  - `insultbench-sidecar` -> `data/archive/desktop-cleanup-20260703/insultbench-sidecar`
  - `suite-backups/*` -> `data/backups/desktop-suite-backups-20260703/`
  - `Pratik_Reddy_Resume.pdf` -> `/Users/p/Desktop/main/pratik docs/Pratik_Reddy_Resume.pdf`
  - Removed the stale Desktop `Activity Monitor` alias and `commands.md`.
- Verification:
  - Python `py_compile` passed for the touched backend modules.
  - Active absolute Desktop scan now reports only `backend/path_policy.py`
    and one meeting test fixture path.
  - Final roundoff rechecked backend syntax, meetings contract validation,
    inline frontend JavaScript syntax, live `/api/health`, live status counts,
    mother registry verification, and Palimpsest projection verification.
  - Repo-local generated artifacts (`__pycache__`, `*.pyc`, `.DS_Store`) were
    removed outside `runtime/venv` after verification.

## Collected Prior Operational Entries

- 2026-06-18: Matrix/Element and meeting-bric hardcoded Agent Ops mirror audit
  recorded in `agent-ops/reports/2026-06-18-matrix-agent-ops-hardcode-audit.md`.
- 2026-06-29: Suite runtime/cache/telemetry work recorded cleanup archives and
  media proof ingestion in Agent Ops canonical records.
- 2026-06-30: System cleanup removed rebuildable cache/env/model bloat and
  recorded the resulting Desktop/work and Downloads footprint in Agent Ops.
- 2026-07-02: Multiple PratikR and Suite closeouts were recorded through the
  Agent Ops canonical writer; this central changelog is the human summary
  index, not a replacement for those canonical ledgers.
