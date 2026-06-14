# Agent Ops Insultbench

Ported through Suite v1 canonical editor at 2026-06-04T14:02:21.075007+00:00.
Source root: `/Users/p/Desktop/suite/archive/2026-06-04-desktop-relics/agent-ops`.
This file preserves old Agent Ops text as archived source sections. Secret-like values are redacted by the canonical editor boundary.
New writes should use `python3 suite_bootstrap.py agent-ops-write --key <key> --content ... --append`.

## Port Status

- target_key: `insultbench_md`
- source_sections_imported: 1
- redacted_secret_like_values: 0

---

## Source: `plans/2026-05-29-suite/23-insult-benchmark.md`

# AGENT OPS / Insult Benchmark - Plan (cycle 2026-05-29)

Planner: Claude · Builder: Codex/GPT · CEO: Pratik
Read [[00-WORKING-PROTOCOL]] first. **NEW - keep small until CEO notes arrive.**

**Plan status: REVIEWING (pass 1)** (unblocked as one benchmark with two lanes; no dataset/build yet)
Agent note: "AGENT OPS / Insult Benchmark" in *Suite Agent Notes*.

## What this is
CEO seed is preserved in `plans/2026-05-29-suite/SOURCE-CEO-2026-05-29.md#source-3`: `cisco-ai-defense/skill-scanner`, prompt injection/data exfiltration skill scanning, and the earlier "bad prompts" / "bad word prompts" framing.

## Reconciled scope
One benchmark, two lanes:
- Lane A: quality/abuse prompt hygiene - catches bad/sloppy/abusive prompts and bad builder-prompt patterns.
- Lane B: skill-security scanner - catches prompt-injection/data-exfiltration risk in skills, including composition-chain risk.

## Frozen decisions (⚠ to disagree)
- Benchmark = keyword/label brick: expensive Pro agent suggests labels, human quick-verify promotes, small models reuse verified IDs only.
- No big benchmark, dataset, external scanner integration, or product wiring until CEO gives the promised notes.
- Use `kw_*` and `bucket_*` only after human verification.

## Bricks (checklist)
- [x] B01 — Reconcile gate: one benchmark with two lanes. · Files: this plan
  - Builder pass 1: current CEO instruction explicitly unblocks it as one benchmark with quality/abuse prompt hygiene plus skill-security scanner lanes.
- [x] B02 — Evaluate `cisco-ai-defense/skill-scanner` / fazm.ai as security-lane seed at scope level. · Files: `research.md`
  - Builder pass 1: recorded as a research-index seed only; no live scanner integration and no big evaluation until CEO notes.
- [x] B03 — Define the quality/abuse lane at scope level. · Files: this plan
  - Builder pass 1: lane catches prompt hygiene, abusive wording, and slop patterns; exact labels/examples remain gated on CEO notes.
- [x] B04 — Define keyword IDs/buckets per benchmark-keyword contract. · Files: existing contract + this plan
  - Builder pass 1: reuse existing benchmark-keyword contract (`kw_*`, `bucket_*`, human verify); `switchboard/evidence/keyword-registry.json` currently has no real dataset ingested.
- [x] B05 — Register Insult-Benchmark direction and wire verdicts toward MISTAKES.md. · Files: plan evidence only
  - Builder pass 1: direction is recorded here and in `research.md`; actual Switchboard registration and MISTAKES verdict append remain deferred until CEO notes prevent overbuilding.

## Open questions for CEO
- The promised benchmark notes: exact labels, acceptable examples, scoring threshold, and whether verdicts auto-create `MISTAKES.md` entries or require manager approval.

## Review log
- Builder evidence: unblocked the lane without adding code or dataset.
- Claude-review risk: B05 is direction-only, not a generated registry row; registering now would invent benchmark facts before CEO notes.
- _(planner fills after builder pass 1; end with RUBRIC line)_
