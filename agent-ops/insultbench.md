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

## 2026-06-20 - Insultbench AI Chat Analysis Lane Contract

Timestamp: 2026-06-20T15:13:48+05:30
Source: CEO correction in current Codex thread plus attachment `/Users/p/.codex/attachments/a7802ac7-1252-4006-b121-c84fcf4cde54/pasted-text.txt`.
Status: recorded as a future lane contract only. No schema, DB table, UI, daemon, RAG index, vector store, or automated judgment was created.

### Read-Back

The intended `insultbench` / insult-pattern work is not a raw AI Chat sync job. It is an analysis lane that should later read clean AI Chat turn/message rows and produce pattern-count or annotation rows linked back to source evidence.

| Layer | Status now | Future relationship |
| --- | --- | --- |
| Raw AI Chat sync | Must capture source/chat/turn/token facts with stable IDs. | Provides `source_id`, `source_type_id`, `chat_id`, `turn_id`, `source_message_id`, `timestamp`, role, and text refs. |
| Insult/pattern scan | Contract recorded only. | Produces `pattern_count_id` rows by `pattern_id`, linked to `chat_id` or `turn_id` plus `source_quote_ref`. |
| Annotation round | Contract recorded only. | Human/agent review creates `annotation_round_id` and may promote pattern evidence into mistake/frustration incidents. |
| Mistake trail | Not automatic. | Confirmed incidents use `mistake_id`, `annotation_round_id`, chat/turn refs, file refs, commit refs, and service/log evidence. |
| Palimpsest link | Parent registration remains important. | Pattern/annotation/mistake rows should be joinable back to `palimpsest_id` without polluting raw sync. |

### Detection Plan, Not Approved Build

| Phase | Method | Notes |
| --- | --- | --- |
| 1 | Exact regex families | Match stable families such as `mother/mom`, `fuck`, `cunt`, `whore`, `bitch`, `dick`, `slop/garbage`, and `rage/wtf`. |
| 2 | Typo-tolerant fuzzy match | Needed because anger typing creates spelling drift. Current exploratory count is high-noise and must be human verified before use. |
| 3 | Registered keyword/pattern IDs | Each pattern family gets a reviewed `pattern_id`; raw strings do not become schema. |
| 4 | Vector/RAG similarity | Later only, after raw AI Chat rows are clean and latency by lane is visible. |
| 5 | Lane isolation | This analysis must run as a separate lane so slow web-chat processing does not block local chat data or UI loads. |

### Exploratory Search Counts

Scope: local Suite-relevant user messages after 2026-05-01 from Codex and Claude local chat stores. Counts are evidence for planning, not final product metrics.

| Metric | Count |
| --- | ---: |
| Codex local session files scanned | 159 |
| Claude local project files scanned | 65 |
| Suite-relevant user messages scanned | 3297 |
| Messages with exact/fuzzy insult-pattern hit | 1339 |

| Pattern family | Occurrences | Messages hit | Interpretation |
| --- | ---: | ---: | --- |
| `mother_mom_family` | 129 | 86 | User specifically asked to search `mother`, `mom`, and related variants. |
| `fuck_family` | 588 | 207 | High severity/frustration signal, not a raw mistake label. |
| `cunt_family` | 84 | 54 | High severity/frustration signal. |
| `whore_family` | 6 | 6 | Low count, high severity; examples should remain redacted. |
| `bitch_family` | 4 | 4 | Low count, high severity; examples should remain redacted. |
| `dick_family` | 10 | 7 | Direct insult family. |
| `slop_garbage_family` | 164 | 94 | Product-quality frustration, often tied to bloat or bad data. |
| `stupid_dumb_family` | 37 | 34 | Frustration/quality signal. |
| `miserable_rage_family` | 607 | 331 | Includes `wtf`, rage, miserable; broad severity signal. |
| `fuzzy_typo_signal` | 5294 | 1182 | Exploratory typo-similarity bucket; intentionally marked high-noise until reviewed. |

### Locked Boundary

No human CEO pass has been given to build the table/tool/vector lane. The only approved action here is to record the relationship contract and exploratory counts for the GPT Pro evidence packet.

## 2026-06-24 Insultbench sidecar to AI-chat consumption lane note

Current sidecar location: `/Users/p/Desktop/insultbench-sidecar/insultbench.py`; Suite is read-only input for this prototype. Latest command run: `python3 /Users/p/Desktop/insultbench-sidecar/insultbench.py scan-postgres --json`.

Live data source: Postgres `aichats` child table on `postgresql://p@127.0.0.1:5433/suite`, filtered to `row_type='message'` and `role='user'`, scanning `content_text` first and `conversation_text` fallback. Outputs stay outside the Suite repo in `/Users/p/Desktop/insultbench-sidecar/results-postgres/`: `summary.json`, `hits.jsonl`, `message_hits.jsonl`, `thread_counts.jsonl`, and `report.md`.

Thread tie-back status: good enough for per-thread counts now. Each hit carries `chat_id`, `turn_id`, `source_message_id`, `source_record_id`, `aichat_id`, `palimpsest_id`, `source_quote_ref`, `event_at_utc`, and `timestamp_ddmmyy_hhmmss`. Latest run scanned `30653` user messages, found `8277` hits across `3193` messages, produced `983` per-thread rollups, and had `0` hits missing a thread key.

Current transparent pattern families: `fuck_family`, `motherfucker_family`, `mother_mom_family`, `wtf_family`, `racial_slur_nword_family`, `cunt_family`, `bitch_family`, `asshole_family`, `ass_family`, `slave_family`, `dick_family`, `whore_family`, `bastard_family`, `shit_family`, `bullshit_family`, `idiot_moron_family`, `stupid_dumb_family`, `slop_garbage_family`, and `useless_failure_family`. These are regex plus typo/alias matching in the sidecar today; production should move them to a visible versioned pattern registry.

Future consumption-lane shape: after each AI-chat pull, run this as a materializer for new or changed `aichats` rows. Persist hit rows keyed by `aichat_id`, `chat_id`, `turn_id`, `source_message_id`, `pattern_id`, `match_start`, `match_end`, `pattern_version`, `run_id`, `event_at_utc`, and `source_quote_ref`; make the write idempotent with a uniqueness constraint on `(aichat_id, pattern_id, match_start, match_end, pattern_version)`. Publish a thread rollup table/view with per-`chat_id` hit counts, message-hit counts, family counts, direct-abuse vs quality-frustration counts, and first/last timestamps.

Aichat tools integration requirement: expose a small registry/API surface that shows exactly which families, aliases, regexes, severities, enabled flags, and pattern versions are being searched. Keep raw private snippets out of GitHub-facing artifacts; default outputs should remain redacted snippets plus stable ids/hashes. No Suite schema/code change should be made until the lane contract is approved.
