# Annotation all-lanes readiness proof - 2026-06-28

## Scope

- Annotation packet builder is live on `127.0.0.1:8790`.
- UI is live on `127.0.0.1:8788`.
- No paid annotation run was started by Codex during this proof pass.
- Existing OpenRouter spend shown by the API was `0.3925 / 1.0`; this came from earlier user-started annotation work.

## Screenshot proof

- Board with 13 lanes: `/Users/p/Desktop/suite/agent-ops/proof/2026-06-28-annotation-all-lanes-ready-board.png`
- X canonical packet: `/Users/p/Desktop/suite/agent-ops/proof/2026-06-28-annotation-x-canonical-packet-panel.png`
- Charts visual extraction packet: `/Users/p/Desktop/suite/agent-ops/proof/2026-06-28-annotation-charts-visual-extraction-panel.png`
- Meetings transcript packet: `/Users/p/Desktop/suite/agent-ops/proof/2026-06-28-annotation-meetings-transcript-panel.png`

## Live packet readiness

- Ready for drag/drop annotation: `x`, `charts`, `maps`, `aichats`, `meetings`, `communications`, `finances`, `media`, `articles`, `youtube`, `switchboard`, `agentops`.
- Blocked because no source rows exist: `notes`.
- Every ready lane returns one canonical logical item in packet preview.
- X packet carries nested comments/links/provenance, not separate annotation product rows.
- Charts packet carries image refs and fields for visible text, axes, legend, units, data points, source text and visual description.
- Meetings packet uses transcript/artifacts metadata and explicitly does not require or send raw video.

## Browser proof

- Browser loaded 13 annotation cards.
- X side panel preflight: `10/10 ready`; image loaded with natural size `720x900`.
- Charts side panel preflight: `10/10 ready`; two chart images loaded.
- Meetings side panel preflight: `10/10 ready`; prompt states transcript/artifact-only, no raw video.
- Browser console errors during proof: `0`.

## Storage diagnostics

- `x`: `1432` logical rows, `15237` child evidence rows, avg `10.64`, max `73`, missing type id `0`.
- `aichats`: `6735` logical rows, `351780` child evidence rows, avg `52.23`, max `8868`, missing type id `0`.
- Clean one-child-ish lanes: charts, maps, meetings, communications, finances, articles, youtube, switchboard.
- `notes` remains blocked until a real OCR/source lane exists.
