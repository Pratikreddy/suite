# Matrix Ingest And Agent Ops Hardcode Audit

Timestamp: 2026-06-18T19:44:42+05:30
Owner: Codex
Scope: Suite local worktree at `/Users/p/Desktop/suite`

## User Request

Pratik wanted Matrix/Element running quickly so phone messages, voice notes, images, and videos can land in Palimpsest. He then called out that an extra `/Users/p/Desktop/agent-ops` folder was being recreated outside Suite and asked for a report of where hardcoded paths remain.

## What Was Done In This Chat

- Moved Matrix work back under Suite runtime ownership; removed the earlier stray `/Users/p/Desktop/agent-ops/matrix` runtime folder.
- Set Matrix/Synapse runtime under `/Users/p/Desktop/suite/runtime/matrix`.
- Configured Matrix/Synapse for Tailscale access at `http://100.81.48.106:8008`.
- Created and used Matrix room `Palimpsest Inbox`.
- Registered the Matrix/Element source as `source_palimpsest_matrix_element_001`.
- Added the Palimpsest communications lane to `suite-data-gate.json`.
- Added the communications child table contract in `runtime/services/suite_palimpsest_schema.py`.
- Added communications stream/read materialization support in `runtime/services/suite_read_api.py`.
- Added Matrix collector script at `palimpsest/tools/matrix_collect.py`.
- Materialized Matrix text and audio events to the Palimpsest database path.
- Downloaded the test voice note attachment into Suite communications media storage.
- Transcribed the test voice note and updated the communication item summary/body from the transcript.
- Appended Matrix media metadata into the Suite media index.
- Verified the voice note landed as a `communications` child item with media count and transcription status complete.
- Found the cause of the outside `/Users/p/Desktop/agent-ops/read-and-ingest/meeting-extraction-bric` folder.
- Disabled the default outside Agent Ops mirror in `palimpsest/meeting-extractor/scripts/meeting_bric.py`.
- Removed a second executable fallback to `/Users/p/Desktop/agent-ops/canonical-edits/suite-edit-log.jsonl` from `palimpsest/suite/walls/timeline_import_trees.py`.

Secrets were not written into this report. Matrix credentials remain in the private runtime `.env` file.

## Root Cause Found

The outside folder was created by Suite code, not by Matrix.

Before the fix, `palimpsest/meeting-extractor/scripts/meeting_bric.py` had:

```python
AGENT_OPS_MIRROR_DIR = Path("/Users/p/Desktop/agent-ops/read-and-ingest/meeting-extraction-bric")
```

That default was passed into `--agent-ops-mirror-dir`, and `write_outputs()` wrote duplicate JSON summaries into both:

- canonical Suite state: `/Users/p/Desktop/suite/palimpsest/meeting-extractor/state/bric_runs`
- outside mirror: `/Users/p/Desktop/agent-ops/read-and-ingest/meeting-extraction-bric`

The fix changed the default mirror to `None`. An explicit `--agent-ops-mirror-dir` can still be passed by a caller, but the script no longer creates the outside Agent Ops mirror by default.

## Hardcoded Path Audit

### Active outside-Agent-Ops write risks fixed

- `palimpsest/meeting-extractor/scripts/meeting_bric.py`
  - Fixed: default outside mirror removed.
  - Verification: `python3 -m py_compile palimpsest/meeting-extractor/scripts/meeting_bric.py`.

- `palimpsest/suite/walls/timeline_import_trees.py`
  - Fixed: fallback to `/Users/p/Desktop/agent-ops/canonical-edits/suite-edit-log.jsonl` removed.
  - Verification: `python3 -m py_compile palimpsest/suite/walls/timeline_import_trees.py`.

### Remaining `/Users/p/Desktop/agent-ops` hits after code fix

After excluding runtime, logs, docs, imported generated ledgers, and meeting state, the active executable scan found no remaining `/Users/p/Desktop/agent-ops` path hits.

Remaining hits are historical/source-reference data:

- `documentation/2026-06-01-suite-v1-local-source-ref-index.json`
  - Old source refs to prior Agent Ops files.
  - Not an active writer.

- `palimpsest/meeting-extractor/state/latest*.json`
- `palimpsest/meeting-extractor/state/bric_runs/latest*.json`
  - Stale generated payload fields named `agent_ops_mirror_path`.
  - Not code, but should be regenerated or scrubbed if the UI/reporting layer displays them.

- `agent-ops/AGENT_OPS.md`, `agent-ops/MISTAKES.md`, `agent-ops/research.md`, `agent-ops/generated/*`
  - Imported historical Agent Ops content and source references.
  - No evidence from this pass that these create outside folders.

### Other absolute Desktop paths still in executable/config surfaces

These are not outside-Agent-Ops write mirrors, but they are hardcoded and should be reviewed in a cleanup pass:

- `palimpsest/suite/walls/timeline_import_trees.py`
  - `Path("/Users/p/Desktop/dashboard/switchboard")`
  - Fallback source for old Switchboard project-tree imports.

- `palimpsest/suite/walls/timeline_import_x.py`
  - `Path("/Users/p/Desktop/main/twit/runtime/exports/palimpsest/manifest.json")`
  - External provider source path for X/Twitter import.

- `palimpsest/tools/twitter/backend/src/twit/config.py`
  - `/Users/p/Desktop/main/xscrapin/data/manual-scroll`
  - External provider/manual-scroll source path.

- `palimpsest/meeting-extractor/scripts/meeting_bric.py`
  - `DESKTOP = Path("/Users/p/Desktop")`
  - `KNOWN_RAW_SOURCES` contains specific Desktop screen-recording paths.
  - These are source-discovery paths, not mirror output paths.

- `palimpsest/meeting-extractor/scripts/process_meeting.py`
  - Default output path references `/Users/p/Desktop/work/zappextraction/meeting_analysis_2026-05-05/`.
  - Needs review because this may write outside Suite depending on invocation.

- `switchboard/ui/app.py`
  - Commented run command references `/Users/p/Desktop/suite/runtime/venv/bin/python`.
  - Not a write path.

- `agent-ops/proof/culprit-map.command`
  - Defaults Suite root to `/Users/p/Desktop/suite`.
  - Not an outside write path by itself.

## Verification Commands Run

```bash
python3 -m py_compile palimpsest/meeting-extractor/scripts/meeting_bric.py palimpsest/suite/walls/timeline_import_trees.py
rg -n --hidden --glob '!runtime/**' --glob '!node_modules/**' --glob '!.git/**' --glob '!logs/**' --glob '!agent-ops/AGENT_OPS.md' --glob '!agent-ops/research.md' --glob '!agent-ops/generated/**' --glob '!documentation/**' --glob '!palimpsest/meeting-extractor/state/**' '/Users/p/Desktop/agent-ops' -g '*.py' -g '*.sh' -g '*.command' -g '*.js' -g '*.ts' -g '*.tsx' -g '*.json' .
cmp -s /Users/p/Desktop/agent-ops/read-and-ingest/meeting-extraction-bric/latest.json palimpsest/meeting-extractor/state/bric_runs/latest.json
cmp -s /Users/p/Desktop/agent-ops/read-and-ingest/meeting-extraction-bric/latest-doctor.json palimpsest/meeting-extractor/state/bric_runs/latest-doctor.json
cmp -s /Users/p/Desktop/agent-ops/read-and-ingest/meeting-extraction-bric/latest-archive-raw.json palimpsest/meeting-extractor/state/bric_runs/latest-archive-raw.json
```

The three compare checks returned equal for the latest outside mirror files checked, meaning the current outside `meeting-extraction-bric` files are duplicate generated summaries for those latest files.

## Recommended Next Steps

1. Regenerate or scrub stale `agent_ops_mirror_path` fields from meeting bric state JSON so the old outside path stops appearing in reports.
2. Review `process_meeting.py` default output path because it can plausibly write outside Suite.
3. Decide whether `/Users/p/Desktop/agent-ops/read-and-ingest/meeting-extraction-bric` can be archived or deleted after comparing all files against Suite canonical state.
4. Convert remaining legitimate provider source paths to config entries in `suite-data-gate.json` or another single Suite config surface.
5. Keep Matrix/Synapse runtime private under `/Users/p/Desktop/suite/runtime/matrix`; keep collected Matrix events under `/Users/p/Desktop/suite/runtime/communications`.
