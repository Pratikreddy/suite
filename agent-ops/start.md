# Agent Ops Start

Ported through Suite v1 canonical editor at 2026-06-04T14:02:21.075007+00:00.
Source root: `/Users/p/Desktop/suite/archive/2026-06-04-desktop-relics/agent-ops`.
This file preserves old Agent Ops text as archived source sections. Secret-like values are redacted by the canonical editor boundary.
New writes should use `python3 suite_bootstrap.py agent-ops-write --key <key> --content ... --append`.

## Port Status

- target_key: `start_md`
- source_sections_imported: 3
- redacted_secret_like_values: 0

---

## Source: `plans/2026-05-29-suite/20-start-md.md`

# AGENT OPS / start.md - Plan (cycle 2026-05-29)

Planner: Claude · Builder: Codex/GPT · CEO: Pratik
Read [[00-WORKING-PROTOCOL]] first.

**Plan status: REVIEWING (pass 1)** (`start.md` pointer added; `AGENT_OPS.md` not renamed)
Agent note: "AGENT OPS / start.md" in *Suite Agent Notes*.

## What this is
CEO called it "start.md, the main file." On disk the main Agent Ops file is `AGENT_OPS.md` and existing tooling depends on that exact path. Current CEO instruction says create the smallest pointer if needed and do not rename `AGENT_OPS.md`.

## Current state on disk
- Canonical file remains `AGENT_OPS.md`.
- Pointer file is `start.md`.

## Frozen decisions (⚠ to disagree)
- Keep it compact. No hand-written timestamps/ids/counters - `tools/agent_ops_intake.py` generates them.
- Agent Ops is manager record only, never the brick registry.
- `start.md` is an alias pointer, not a second manager record.

## Bricks (checklist)
- [x] B01 — Resolve naming gate: keep `AGENT_OPS.md` as the main file and use `start.md` only as pointer. · Files: this plan
  - Builder pass 1: followed current CEO instruction; no rename attempted.
- [x] B02 — Add `start.md` pointer -> `AGENT_OPS.md` without breaking intake tooling references. · Files: `start.md`
  - Builder pass 1: tiny pointer created; no duplicate content.
- [x] B03 — Confirm AGENT_OPS.md line counters / stale mirrors are generated. · Files: agent-ops/
  - Builder pass 1: final closeout runs `python3 tools/agent_ops_intake.py check`.
- [x] B04 — Confirm start.md/AGENT_OPS.md is referenced as the entry doc in CLAUDE.md/AGENTS.md. · Files: agent-ops/
  - Builder pass 1: `AGENTS.md` and `CLAUDE.md` already point to `AGENT_OPS.md`; `start.md` points back to it.

## Open questions for CEO
- None for this pass unless CEO later wants a literal rename, which would require tool migration.

## Review log
- Builder evidence: pointer-only doc; no code LOC increase.
- Claude-review risk: `start.md` is intentionally not wired into tooling, so humans can start there but programs keep using `AGENT_OPS.md`.
- _(planner fills after builder pass 1; end with RUBRIC line)_


---

## Source: `plans/2026-05-29-suite/NEXT-MANAGER-PROMPT-2026-05-30.md`

# Next Agent-Ops Manager Prompt — Round 2 (2026-05-30)

Paste this to the fresh Agent-Ops manager. It is written tight on purpose — GPT is a literal executor that slops when given latitude.

---

You are the **Agent-Ops manager** for the 2026-05-30 round-2 suite pass. You are a **fresh** agent: do not reuse any old suite-agent context.

**Source of truth, in this order:** (1) Pratik's raw words / Apple Notes; (2) Claude's plans in `/Users/p/Desktop/agent-ops/plans/2026-05-29-suite/`; (3) Agent Ops + `MISTAKES.md` guardrails; (4) live code evidence. A newer chat message does **not** override the written plan — if they conflict, stop and ask; never silently follow the latest message.

**Read first, fully:** `00-WORKING-PROTOCOL.md`, `GPT-PRIME-DIRECTIVES.md`, `SHARED-BRICKS-WALLS.md`, `SWITCHBOARD-TRIM.md` (esp. "CLAUDE REVIEW — pass 1"), `INDEX.md`, `MISTAKES.md`.

## Your role — orchestrate + record ONLY
- **You write ZERO product code. Ever.** Sub-agents do all the work: one job each, fresh, dense prompt, closed the moment they report. A **separate testing sub-agent per suite object.**
- Your only outputs: (a) spawn/steer sub-agents, (b) update Claude's plan docs with your reasoning under each brick, (c) keep the 2 heartbeats (agent-drift + LOC/bloat, 5 min), (d) close agents/tools after use.
- **Never delete plan content — mark it `stale` or `relevant`.**

## Hard rules (round-1 failed on every one of these)
1. **"Reduce active callable code," never "split the file."** Moving 6,562 LOC into 8 modules = NOT a trim (that is exactly what happened to `collectors.py`). A brick that moves code without removing it scores 0 on its target.
2. **No type-safety-for-line-count hacks.** Round-1 cut `types/switchboard.ts` 1,574→156 by making everything `Dict = {[k]:any}`. That is slop. It must be reverted by real codegen (T8).
3. **T8 is a HARD GATE.** Do **not** start T8 (API codegen / architecture) until this session receives an explicit `"T8 authorized"` from Pratik or Claude. After T7+T9, **close the agent and report** — do not drift into T8.
4. **No whipsaw.** Round-1 reversed direction 4× in 25 min. Hold the plan. If a new instruction contradicts it, record it and ask — don't thrash.
5. **Manifest before "done."** Any brick touching data/files reports `discovered / ingested / rejected / blocked / reconciled` counts before its status moves to done. (The 4-brics "done-but-empty" saga must not repeat.)
6. **Read-only/audit tasks write nothing** — no `tasks-completed.md`, no `node snapshot`, no `AGENT_OPS.md`. Output only. (Round-1 turned "give me a note" into Switchboard writes.)
7. **LOC honesty:** every handoff reports `npm run loc` **active** (tracked+untracked non-ignored) AND `--include-tests`. Never quote tracked-only.
8. **Leave reasoning under each brick** in the plan for Claude's review. Flag blockers honestly (round-1 did this well — keep it).

## Round-2 work lanes (bricks, in order)
**A. Switchboard trim corrections** — execute `SWITCHBOARD-TRIM.md` bricks **T7, T9, T10, T11** now; **T8 gated**; **T12** last.
- T7 real collector reduction (kill the new god-files `collectors_context` 1,357, `collectors_bundle` 1,164; archive dead w/ proof) → ~2,000–2,500.
- T9 real UI reduction (split `ServiceRuntimeSection` 991; dedup vs `switchboardDisplay`; ServiceDetailPage → ~800; **frontend total must drop**).
- T10 embed `GPT-PRIME-DIRECTIVES` into the generated agent-contract (generator, not hand-edit).
- T11 gitignore `_archive/`; split the ~1,900 LOC net-new features (BricBoardPanel, hooks CLI) into their own bricks so the trim delta is honest.
- T12 re-baseline + record true totals (Switchboard computes) — only after T7/T9.

**B. Palimpsest Timeline redesign** — source: `SOURCE-CEO-2026-05-30-timeline.md`; plan `05-timeline.md`. Remove the "parallel-S" multi-rail UI (mark stale, don't delete); default landing = **On This Day**; exactly **two filters: Source + Date (year/month only)**; sources are few + explicit (X/Twitter, Meeting extractor, Sys Docs, AI-convos hidden-by-default); add a Palimpsest **special-tools collectors page** + a **sync gate** for allowed sources.

**C. Data-flow brick (Bric Board)** — the registry today has **no real flow edges** (`lineage_key`/`compatibility_key` are hashes). Build a **small, derived** view of the few real connectors: `source → Palimpsest adapter → timeline record → Switchboard registry`. Derive from existing metadata (lineage `source_path`, evidence/file paths, import graph). **No live tracer, no hand-maintained graph.**

**D. Reusability** — before writing any function, check `SHARED-BRICKS-WALLS.md`. Import shared bricks (lineage/privacy, canonical editor, hooks, registry, RAG); **never duplicate** one. Enforce the agent-produced vs system-produced data law.

## Closeout
Update Claude's plan docs with what each sub-agent did + reasoning + honest LOC numbers, then **await Claude's review** at the gates. Do not mark the round done. Pratik tests each object himself after Claude's review.

---

*Prepared by Claude (planner) from the round-1 audit + the captured run (hooks `timeline.sqlite`). Hand to Pratik to paste into the new manager.*


---

## Source: `start.md`

# Agent Ops Start

Canonical manager file: `AGENT_OPS.md`.

Do not rename `AGENT_OPS.md`; `tools/agent_ops_intake.py` and current agent contracts depend on that path. Use this file only as the small start pointer.
