# Switchboard UI ↔ backend data-sync gap — TASK FOR CODEX

Generated: 2026-06-03 IST
Author: UI agent (Claude). Recorded here because this is where Codex reads project docs.
Severity: blocks the Switchboard UI from showing real companies/projects from the new backend.

## Finding (verified, not assumed)

Codex reported that old Switchboard data was already synced from the old backend into
the new (suite-v1) backend. **That is not true on disk.** I checked the entire
`suite-v1-build/switchboard` tree:

- Only materialized evidence in the new backend is `switchboard/switchboard/evidence/brick-registry.json` (32 bricks).
- There is **no** workspace / company / service / project / server data anywhere
  (no JSON, no adapter output, no fixtures). `grep` for `pesu|zapp|docgenerator|workspace_id|emailagent` across the new backend returns nothing outside tests.
- `suite/walls/project_tree/project_tree.py` exists as code but emits no data file.

So the new backend currently exposes **zero** companies/projects. The old switchboard
data was **not** transferred.

## What the OLD switchboard actually holds (source of truth right now)

From `/Users/p/Desktop/dashboard/src/data/` (dated 2026-04-01, "seed"):

- **2 seed companies only: PESU, ZAPP.** The richer old Switchboard manifests also
  contain standalone `P` as Pratik's personal workspace and `excelcare` as a hold-classification workspace.
- PESU → servers `local_mac`, `pesu_dev_47` (display label ".47", VPN manual) ·
  services `e` (emailagent), `aichat`.
- ZAPP → servers `local_mac`, `zapp_test_114` (".114"), `zapp_prod_253` (".253") ·
  services `docgenerator`, `lambdalogger`, `zapplambda` (lambdascripts).
- The newer `switchboard/node.manifest.json` / `manager.manifest.json` mention more
  service names (financedash, X Collector, Union Bank Service, Tiled Poster Printer,
  Palimpsest, Agent Ops, Adaptive Testing, sys_docs) but **not** mapped to PESU/ZAPP
  as companies — they need classification before they become company projects.

## Tasks for Codex

1. **Actually sync** old Switchboard companies/projects/servers into the new backend
   and emit a materialized, redacted projection JSON the UI can read
   (ids, names, company→services, server dot + vpn flag — no hosts/secrets/.47).
2. Confirm intent on standalone **"P"** company — it exists in
   `dashboard/switchboard/manifests/workspaces.json` as workspace `1` and represents Pratik's personal work bucket.
3. Decide which of the extra `node.manifest` services are real company projects vs
   infra, and assign them to a company.

## UI status meanwhile

Current correction (2026-06-03): the Switchboard UI should read old project/company
data only through a Suite v1 redacted projection, not directly from the seed files.
Bric Board remains live suite-v1 `brick-registry.json` only. Sync/Pull remain
intentional dummy buttons until Codex wires approved local runner lanes. Remote
hosts are label-only and human-gated.
