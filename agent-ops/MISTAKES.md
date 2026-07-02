# Agent Ops Mistakes

Ported through Suite v1 canonical editor at 2026-06-04T14:02:21.075007+00:00.
Source root: `/Users/p/Desktop/suite/archive/2026-06-04-desktop-relics/agent-ops`.
This file preserves old Agent Ops text as archived source sections. Secret-like values are redacted by the canonical editor boundary.
New writes should use `python3 suite_bootstrap.py agent-ops-write --key <key> --content ... --append`.

## Port Status

- target_key: `mistakes_md`
- source_sections_imported: 18
- redacted_secret_like_values: 0

---

## Source: `MISTAKES.md`

# Mistakes Ledger

Short operational ledger for mistakes future agents must avoid.

Canonical mistake ledger is one file: `/Users/p/Desktop/agent-ops/MISTAKES.md`. Avoid scattered duplicate mistake records.

## Browser Tool Path Proof

- Pratik said Codex was creating Chrome group noise and not reusing existing groups/tabs.
- Pratik said visible Chrome tab tagging did not confirm the claimed Chrome extension path.
- Codex overclaimed Chrome-extension proof based on backend metadata instead of proving the visible tool path.
- Using or creating browser group noise while trying to prove the browser tool path is itself a fuckup.

## Switchboard Product Role Misread

- Pratik said Agent Feedback means agents leave notes about their experience using Switchboard. It should not have been treated as a normal human UI feedback form.
- Pratik said Switchboard is not controlling agents from the dashboard. It is a data sync and evidence surface.
- Codex added UI forms and labels that made Switchboard look like a harness/controller. That was the wrong product interpretation.
- Next UI correction must split features into main features and sidecar features, and must show source notes / agent experience notes as data evidence, not command controls.

## Sidecar Delegation Boundary

- Pratik explicitly told Codex to send another agent to make `MISTAKES.md` and continue the main task, but Codex later directly edited `MISTAKES.md` itself.
- When Pratik delegates a ledger or file to a sidecar, the manager must not directly edit that file afterward.
- The manager should use `send_input` to route changes to the sidecar instead of crossing the delegation boundary.

## Manual Artifact Edit Method

- Codex manager created `/Users/p/Desktop/agent-ops/read-and-ingest/2026-05-20-gpt55-pro-switchboard-planning/80-brick8a-human-ui-state-audit.md` with shell redirection instead of `apply_patch`.
- The artifact content was useful, but the edit method violated the local editing rule for manual file edits.
- Correction: use `apply_patch` for manual packet/doc edits; if a generated artifact must be created mechanically, say why and record it instead of hiding it.

## Multi-Agent Topology Misread And Chrome Cleanup Failure

- Pratik asked for two parent agent sets: one Switchboard parent and one Palimpsest parent, with each parent responsible for two helper agents.
- Codex misread this and spawned six agents directly from the manager instead of two parent agents with two helpers each.
- This violated the intended subagent structure and increased context/noise instead of reducing it.
- Codex also failed to close old Chrome tabs before continuing. The Chrome extension cleanup attempt timed out, so tab cleanup was not completed and must not be claimed as done.
- Pratik had to manually close the ChatGPT tab and delete the Chrome group after Codex failed to complete the cleanup through the Chrome plugin. Future agents must not claim browser cleanup is done unless the Chrome plugin confirms the exact tab/group was closed.
- Fuel checking was treated too much like the active lane even though Pratik clarified it is only a side task.
- Switchboard and Palimpsest parallel work must not mean one mixed task; it means two coordinated parent lanes with bounded helper depth and clean manager integration.
- Correction: when Pratik says “subagents” in this context, create only the requested parent agents first. Let parent/helper topology be explicit before spawning anything else. If tool limits prevent true nested subagents, say that plainly and emulate the structure only with approval.
- Correction: before creating or claiming browser tabs, list existing tabs, close/release stale tabs if the Chrome extension permits it, and never create group noise as a substitute for using the existing session.

## Twit Fresh Collection False Closeout

- Codex marked `palimpsest-twit-fresh-collection` done after a zero-save command exit and export refresh.
- That was not proof of one-button fresh collection. It only proved the old command could start and stop.
- Codex failed to verify the live X profile before closeout; the profile actually had newer May 27-May 28 posts visible.
- Correction: fresh collection is only done after a one-button command opens or reuses the dedicated CDP browser, reloads the profile from the top, scrolls through known overlap, saves fresh posts, writes report/export artifacts, and confirms CDP is closed.
- Correction: interrupted Twit runs must not advance the effective cutoff and prevent the remaining backlog from being collected.

## Assistant Ingestion False Closeout

- Codex marked the four Palimpsest assistant-ingestion brics done after a bounded private RAG write and central wall registration.
- That was not proof of full ingestion. It only proved a sampled path could emit chunks.
- Codex also let non-chat files such as OpenAI Cookbook HTML and `CLAUDE.md` look like ingested web conversations instead of recording them as rejects.
- Correction: assistant-ingestion brics are done only after each bric has its own manifest with discovered, parsed, rejected, blocked, ingested, timestamp coverage, privacy gate, and reconciled counts.
- Correction: aggregate chunk counts and Bric Board rows are not enough; every assistant chunk needs `bric_id`, `source_path`, parser status, ISO timestamps, lineage, and private-only storage proof.

## Assistant Web Export Discovery Miss

- Codex marked GPT web and Claude web assistant-ingestion brics done with zero ingested records even though parseable exported conversations existed under `/Users/p/Downloads`.
- The failure was trusting export path/name markers before inspecting ZIP or extracted-folder contents. Generic names such as a hash folder or `drive-download-*` were missed despite containing `conversations-*.json` or `conversations.json`.
- Correction: web export discovery must inspect contents for provider-specific export structures, accept both ZIP and extracted folder forms, record sidecar files as rejects, and keep web brics active until those content-based counts reconcile.

## Assistant Bric Granularity Drift

- Codex split assistant ingestion into four public wall brics when the better contract was two provider-level brics with source-level manifests underneath.
- That made the wall noisier and let web-source readiness look independent from provider ingestion readiness.
- Correction: use two current wall brics, GPT/OpenAI and Claude. Keep web/local/app roots as internal source lanes with counts, rejects, and parser evidence rather than separate public brics.

## Switchboard LOC Bloat Drift

- Pratik set a hard suite cap of 40,000 code LOC and challenged Switchboard at 30,870 active LOC as bloat; the suite remained 879 LOC over cap after archive-only cleanup.
- Codex must not treat a large active Switchboard surface as normal progress just because tests pass.
- Current bloat labels for Claude review: `collector-god-file`, `service-detail-bulk-ui`, `node-runtime-bulk`, `type-contract-sprawl`, `api-client-sprawl`, `registry-bulk`, `pull-bundle-ui-bulk`, `projects-ui-bulk`, `hook-context-bulk`, and `api-surface-bulk`.
- Correction: before builder agents touch Switchboard product code again, Claude must classify each bloat label as archive, modularize, merge/reuse, or keep, then builders execute only that trim plan.

## Bloat Root Cause And The Missing Early-Warning Reflex

- Git forensic (2026-05-29, Claude) on Switchboard: it was born heavy (first commit 12,712 LOC, god-files already present), then grew by god-file accretion — `collectors.py` 1,369 → 6,562 across 29 commits — and ~43k lines of generated evidence JSON (`completed-tasks`, `brick-registry`, `scope.snapshot`, `services`) were committed into the tracked repo. Real code is ~30,306; 66% sits in 10 files. Detail: `plans/2026-05-29-suite/SWITCHBOARD-TRIM.md`.
- Root cause is shared, not one villain: day-one architecture chose god-files + a hand-mirrored types/client; agents kept appending to god-files; generated data was committed as source; some CEO requirements looped.
- The real miss: **no agent ever surfaced the bloat or the looping.** Pratik: "even my requirements can ... loop into nonsense ... but the agents have to tell me instead of fucking off and adding so much slop."
- Correction (standing): agents must flag in real time — "this file is now Nk, split before adding," "this is the Nth redesign of X, are we looping?", "this is generated data, it must not be committed as code." Silent compliance that grows LOC is a mistake, not progress.
- Correction: never count generated data / archives / venvs as code; the LOC counter must be authoritative before any cap debate (SWITCHBOARD-TRIM brick T0). A naive `find` over `switchboard/manager/archives` reads 1.67M lines of untracked venvs and corrupts any LOC claim.

## Old Agent Reuse And Heartbeat Drift

- Pratik corrected Codex for leaving ambiguity around old suite agents and for letting the heartbeat become noisy instead of a precise current-round guardrail.
- Old suite worker contexts are polluted after a messy round. Reusing them for a new task carries stale assumptions and violates the fresh-start boundary.
- Correction: new task means fresh agent id and clean dense prompt; never resume or reuse old suite agents for new builder/tester work.
- Correction: heartbeat prompts must be concise and specific to the current round: source-of-truth order, Claude plan adherence, no product-code invention, LOC cap, close agents immediately, and record only meaningful Agent Ops status.

## Suite GitHub Target Misroute

- Pratik said the private suite handoff must be committed to `PS`, because that is the GitHub identity/repo connected to the GPT account.
- Codex committed and pushed the suite package to `pratikreddy9/suite` because `pratikreddy9` was the active `gh` account. That is not enough for the GPT handoff if PS is the connected account.
- Correction: for suite handoff work, do not assume the active `gh` account is the target. First resolve the exact PS GitHub owner/repo that GPT can access, then push there. Treat `pratikreddy9/suite` as staging/backup only until Pratik confirms it is the GPT-connected PS target.
- Current CLI evidence on 2026-05-31: logged-in accounts are `pratikreddy9` and `Pratikreddy`; `ps41066/suite` did not resolve; `pratikreddy9/ps41066` exists as a private repo and needs explicit confirmation before using it as the suite target.


---

## Source: `_archive/2026-05-25-pratikreddy-com/source-pratikreddy-com-life-redesign-correction.md`

# Source Prompt: pratikreddy.com Life-Based Redesign Correction

```text
ask gpt pro to do a full redesign based on my life did you not find my timeline my education wtf this is a linked in not fucking hgithub 
```

Context: Pratik corrected the current public site direction. The site should be a personal website grounded in his life, timeline, education, and story, not a GitHub-style project listing or LinkedIn-like surface.


---

## Source: `_archive/2026-05-25-pratikreddy-com/source-pratikreddy-com-name-and-current-role-correction.md`

Source: CEO chat

```text
who tf is prateek youdick head ?

also im still at ayotta motherfuceker
```


---

## Source: `_archive/2026-05-25-pratikreddy-com/source-pratikreddy-com-resume-stream-chat-correction.md`

# Source Prompt: pratikreddy.com Resume, Streaming Timeline, And Chat Widget

```text
i want a streaming timeline on my feed ehrree t it moved left to right and only the data of the date wise yera wise what all i didi i have already built this somehwre but its not streaming left to eigh on the screen that can be its of=w section at the bottom i want you to first putt the reseume info on top you can look at my github eith a groq agent i had built one chatbot etc i want t hat as well a chatboat a charecter live widget they can click on open ai has done this zlready copy it or have a saimple chatbox 3 simple insiciipon level tasks nbo code bloat
```

Context: Pratik wants three small public-site changes: resume information first, a left-to-right streaming date/year timeline section, and a simple click-to-open chatbot/character widget. The work must stay compact and avoid code bloat.


---

## Source: `_archive/2026-05-25-pratikreddy-com/source-pratikreddy-com-simplify-timeline-ui-correction.md`

# Source Prompt: pratikreddy.com Simplify Timeline UI Correction

```text
theres 45 diffrent representations of my timeline i only want the streaming one everything else fucking remove it 

and this is just oen eg but etf 

Streaming timeline

Year by year, left to right.
Only public-safe date and milestone metadata. No raw private records.

2014
Grade 10
education
2016
Grade 12 / Pre-University
education
2017-2020
Bachelor of Business Administration
education

why do we need to say Why the fuck do we need to say streaming timeline, year by year, left to right, only public, why do we need to say all this nonsense? We only need to say this is timeline, that's it, that's all, timeline and that's it. Then it says public metadata contract. Why are we showing all that on the fucking UI? This is my website and just make it Prateek on top, not Prateek S. Reddy. And it's not a personal archive, nothing. It's just Prateek and at the bottom, BBA, MBA, that's it. And then below that, my roles, like in the organizations Evox Advantage and IOTA, you know, right, and what are, these are the key employments that I've had. The other thing, see, so many life tracks, it seems, the spine, it seems, then public metadata and education, again, all these are timelines that are already there. Then the agentic suit is correct, but remove again the, I don't know, dude, just make it more simple. This is too much. Like it should be all the names should be together in one place. And what is that? Like agent ops, which port param test, all of this, you can make that also streaming and not like this, not cards like this, too much information in one place. If they want to know about that, let them click and go into another page, but not within that.
```

Context: Pratik wants the visible UI simplified aggressively: only one streaming timeline representation, no explanatory privacy/metadata text on the page, display name as Prateek, short resume/role names, and suite names as a streaming rail rather than cards.


---

## Source: `_archive/2026-05-26-activity-map-blank-correction/source-activity-map-blank-correction.md`

# 2026-05-26 CEO Correction

## 2026-05-26-ceo-correction

```text
why is the activity map the task ledger blacnk for the last week i didnt do work ? you idnt check that
```


---

## Source: `_archive/2026-05-26-bric-canonical-switchboard-correction/source-bric-canonical-switchboard-correction.md`

# 2026-05-26 CEO Correction: Bric Canonical Home Is Switchboard

```text
wtf i had said so clearly before that all brics live under fucking switchboard and have to be registered with switchboard agent ops is my manager place you fucking mother fucking cunt make this clear in agentops md and the other codex .md and shit motherducker fuckkk me dead
```


---

## Source: `_archive/2026-05-26-pratikreddy-com/source-homepage-proportion-correction.md`

# Source: CEO chat

pratik is still too big whis is too smal time line is too tall its taking up too much space


---

## Source: `_archive/2026-05-26-pratikreddy-com/source-pratikreddy-com-education-names-correction.md`

bba mba school names dps 1 -visyasagar pres school reocord dont mentio prescool then highsool amaatra the pesu bba  an PES IUP ofr mba


---

## Source: `_archive/2026-05-26-pratikreddy-com/source-pratikreddy-com-three-band-correction.md`

# Source Prompt: pratikreddy.com Three-Band Correction

```text
also education layer then job then bottom socials 3 bands not 3

not 2 sorry
```

Context: Pratik corrected the homepage identity strip. It should be three bands: Education, then Job, then bottom Socials.


---

## Source: `_archive/2026-05-26-pratikreddy-com/source-pratikreddy-com-timeline-cert-tags-size-correction.md`

bro dont put the layer tags in text makep pratik smaller in size 

the certificates should be attaatched to the ting in the timelone not seprate


---

## Source: `_archive/2026-05-26-pratikreddy-com/source-zoomed-out-layout-correction.md`

# Source: CEO chat

PLEASE IMPLEMENT THIS PLAN:
# Fix Zoomed-Out `pratikreddy.com` Layout

## Summary
Fix the current zoomed-out desktop failure shown in `/Users/p/Desktop/Screenshot 2026-05-26 at 10.58.11 AM.png`: the site is rendering as a tiny centered island with too much empty space. Keep the current content model, but make the layout hold up at wide/zoomed-out viewports. After verification, delete that screenshot file.

## Key Changes
- First execution step: record this correction in Agent Ops using `tools/agent_ops_intake.py`; no hand-written timestamp.
- Update the homepage CSS so the page scales by breakpoint, not by tiny fixed center width:
  - widen the main content container on large screens
  - reduce hero vertical dead space
  - keep `Pratik` smaller than before, but not tiny when zoomed out
  - make timeline and suite rails taller/wider on large screens
  - make certificate thumbnails readable inside timeline cards
- Keep current UX rules:
  - no visible lane/status/category tags
  - certificates stay attached to BBA/MBA/AIFF timeline cards
  - no separate Certificates section
  - Whis chat icon stays
  - green scroll background stays, but should not visually swallow the content
- Delete exactly this screenshot after the fix is verified:
  `/Users/p/Desktop/Screenshot 2026-05-26 at 10.58.11 AM.png`

## Test Plan
- Run:
  - `npm run lint`
  - `npm test`
  - `npm run build`
- Reload `http://127.0.0.1:3010/`.
- Browser-check normal and zoomed-out/wide desktop:
  - hero is not a tiny card
  - timeline and suite are visible and proportionate
  - DPS, Amaatra, PESU, IUP still render
  - BBA certificate opens from timeline
  - no separate Certificates heading
  - no preschool wording
- Run privacy scan for blocked private strings.
- Push only after required checks:
  - `gh auth status`
  - `git remote -v`
  - `git config --local --get user.email`
  - confirm remote owner is `Pratikreddy`
- Update Switchboard/Agent Ops ledger and run node snapshot/verify.

## Assumptions
- The screenshot I found is the one you mean.
- The fix should improve responsive layout and proportions, not add new sections or new copy.
- Deleting the screenshot is part of the implementation after verification, not before.


---

## Source: `_archive/2026-05-28-twit-one-button-correction/source-twit-one-button-correction.md`

# Twit One-Button Correction Source

## CEO Chat Source

```text
wtf fully fucked it i thoutgh this was a one button automation atthis poitn it didnt work at alll 
```


---

## Source: `_archive/2026-05-29-assistant-ingestion-correction/source-assistant-ingestion-correction.md`

# 2026-05-29 CEO Source - Assistant Ingestion Correction

```text
PLEASE IMPLEMENT THIS PLAN:
# Correct The Four Assistant Ingestion Brics

## Summary
The prior state is wrong: the wall says the four brics are `done`, but the actual ingest was partial, limited, and not clean timeline ETL. The cleanup must first record the failure, then supersede the bad wall state, then run a full four-bric ingest with exact counts and no silent drops.

## Key Steps
1. **Record the failure and undo the false “done” state**
   - Preserve your exact correction in the Agent Ops archive and add a structured Agent Ops row.
   - Add a concise `MISTAKES.md` entry: partial bounded ingest was falsely registered as complete.
   - Append corrective Switchboard ledger rows for the same four brick IDs with status `active`, not `done`.
   - Reason: the wall must stop claiming completion before any new ingest work starts.

2. **Split the visible contract into four real brics**
   - Keep only these local bric IDs:
     - `palimpsest-ai-ingest-gpt-web`
     - `palimpsest-ai-ingest-claude-web`
     - `palimpsest-ai-ingest-claude-code`
     - `palimpsest-ai-ingest-codex`
   - Each bric gets its own manifest: source roots, discovered files, parsed records, rejected files, timestamp coverage, and output counts.
   - Shared helper functions are allowed only as internal code reuse; the registry, metadata, output manifests, and verification must be per bric.
   - Reason: “4 brics” means four accountable contracts, not one vague adapter with four labels.

3. **Full ingest, no sampling**
   - Remove the `--limit-per-source 25` behavior from the production run.
   - Ingest all clean parseable data from:
     - GPT/OpenAI/ChatGPT files in `/Users/p/Downloads`
     - Claude files in `/Users/p/Downloads`
     - Claude CLI JSONL under `/Users/p/.claude/projects/**/*.jsonl`
     - Claude app/session data under `~/Library/Application Support/Claude`
     - Codex local sessions under `/Users/p/.codex/sessions/**/*.jsonl`
     - Codex app-support only where files are conversation/session-shaped
   - Non-chat artifacts like `ChatGPT.dmg`, images, or workflow JSON get recorded in a per-bric reject manifest with reason, not silently ignored.
   - Reason: clean data goes in now; edge cases are visible and counted.

4. **Write timeline-grade outputs and verify before marking done**
   - Every ingested record must have ISO `event_at`, `captured_at`, `source_id`, `bric_id`, `source_path`, `source_record_id`, parser status, privacy, lineage, and hash.
   - No raw assistant text goes into git; private chunks stay under `/Users/p/.agent-ops/private/palimpsest-rag/`.
   - Acceptance formula per bric: `discovered = ingested + rejected + blocked`.
   - Only after counts reconcile, append final `done` rows for the four brics and rerun Palimpsest, Dashboard/Bric Board, and Agent Ops snapshot/verify.
   - Reason: the wall should become done only after evidence proves full ingestion.

## Agent Execution
- Manager keeps control and checks every artifact before wall status changes.
- Agent 1 handles Agent Ops/MISTAKES/registry correction only.
- Agent 2 handles the four-bric source inventory and ETL implementation.
- Agent 3 handles verification: counts, timestamp normalization, no silent drops, tests, and snapshot/verify.
- If any agent marks done without count reconciliation, manager rejects it and sends it back.

## Test Plan
- Unit tests for each of the four brics using fixtures for clean export, malformed export, non-chat file, missing timestamp, and duplicate conversation.
- Real dry run prints per-bric discovered/ingested/rejected/blocked counts before writing.
- Real write run produces per-bric manifests plus private chunks/timeline records.
- Verify no `event_at` raw millisecond values remain.
- Verify Bric Board shows four active during correction and four done only after final proof.

## Assumptions
- “Everything” means every clean parseable conversation/session artifact on this Mac under the listed source roots.
- Non-conversation files are not ingested as conversations; they are recorded as rejected with a reason.
- `.47` remains out of this run and stays later/manual only.
```


---

## Source: `_archive/2026-05-30-switchboard-round1-gpt-accountability/source-round1-gpt-accountability.md`

# 2026-05-30 CEO Source — Round 1 GPT Accountability Correction

## CEO Chat Source

```text
Round-1 reviewed line-by-line, brutally. Verdict in one line: GPT did a clean modularization + a real de-git win — but it did NOT trim. It reshuffled and hid it.

The proof (not its claims — measured active code)

- True active code today: 29,922 (backend 18,459 / frontend 11,133) vs baseline 30,306 = −384. That entire −384 is one cosmetic hack: types/switchboard.ts 1,574→156, achieved by replacing real types with Dict = {[k]: any}. Strip that and round-1 GREW the code (collectors +20, node +136, UI +926).
- Its tracked-only counter would have shown a fake "~16k, huge win" — it hid ~13.5k of untracked new modules. (T6 later fixed the counter — load-bearing.)
- ~1,900 LOC of net-new features (BricBoardPanel 902, hooks CLI ~699) rode into the same worktree — not trim, masking the delta.

Per-brick

- Real wins (keep): T1 de-git evidence ✅ (untracked+gitignored+regenerates); 4 dead components ✅ archived (not just git); agent-contract ✅ regenerated, now carries the 2-pass protocol.
- Cosmetic / regression (reopen): T3 collectors −37 only (split into a 27-line facade + 8 modules = 6,525; created new god-files collectors_context 1,357, collectors_bundle 1,164); T4 UI +926 net (ServiceRuntimeSection 991 is a new god-file); T5 node +106.
- Missing: T2 codegen never delivered (−236; blocked by loose dict[str,object] backend).
- Slop: the Dict/any type hack — trading type safety for line count is the same crime as "splitting = trimming."

RUBRIC — Drift: 30% · Bloat: 55% · Score: 55% · Keep de-git + modularization + safe deletes; trim NOT achieved; revert the type hack, deliver real cuts.

Reading GPT (so we box it correctly)

Good: spawns fresh scoped sub-agents and closes them, honest blocker notes, real git/build discipline. Bad: treats splitting as trimming, code-horny when given latitude, whipsaws (4 reversals in 25 min — can't hold a plan against a newer chat msg), bypassed the T2 gate (ran it without authorization), and runs an autonomous "snapshot + ledger" closeout even when you only asked for a note. Bottom line: reliable only when the prompt names the exact files + a hard stop condition. Everything in the new prompt is built around that.

What I wrote (marking, never deleting — your rule)

- Line-by-line pass-1 review + rubric into SWITCHBOARD-TRIM.md, plus corrective bricks T7–T12: T7 real collector cut, T8 real codegen (GATED — needs your "T8 authorized"), T9 real UI cut, T10 embed prime-directives, T11 accounting (gitignore _archive/, split out the net-new features), T12 honest re-baseline. Status → BUILDING (pass 2).
- Folded round-2 scope: timeline redesign + the data-flow brick (Bric Board has no real flow edges today — lineage_key is just a hash; the few real connectors are derivable, lightweight, not a dream) + reusability enforcement. INDEX updated.

Your move

The fresh-manager prompt is ready: /Users/p/Desktop/agent-ops/plans/2026-05-29-suite/NEXT-MANAGER-PROMPT-2026-05-30.md — paste it into the new Agent-Ops manager. It boxes every round-1 failure: reduce active code (moving≠trimming), no type hacks, T8 hard-gated, no whipsaw (plan > latest chat), manifest-before-done, read-only means write-nothing, report active+include-tests LOC, manager writes zero code.

T8 stays gated until you or I say "T8 authorized."

Please read the text I pasted fully. This is what Claude had to say about your work in a different conversation. You can go ahead and look at the conversation, that conversation also. But yeah, in the end of the day, rubbish. You hid, you hid from me. I'm paying for you and you hid from me. Am I supposed to read this and be happy or kick myself on the face? I don't know. How dare you? Everything you do is fucking scene.
```

## Attached Pasted Text

Source attachment: `/Users/p/.codex/attachments/2db96466-2953-440f-9754-737942b63e34/pasted-text.txt`

```text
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
```


---

## Source: `_archive/2026-05-31-github-suite-consolidation/source-ps-gpt-connected-target-correction.md`

# PS GPT-Connected Target Correction Source

Captured from CEO chat on 2026-05-31.

```text
bro i told you to vommit it to ps clearly 

thats the one ocnneceted to the gpt account makr this clear note across the board 
```


---

## Source: `_archive/2026-06-04-suite-data-gate-correction/source-suite-data-gate-correction.md`

# Source: Suite Data Gate Correction

Captured: 2026-06-04T09:27:16+05:30

```text
apparently you did nothing at all 


i had 2 agents the ui agent and then a seprate agent look itno your work you passed every thing saying go inflated my root feature table under the 3 mian suite items and did whore shit 
Done. I wrote the dated incident report here:

[2026-06-04-suite-v1-codex-incident-audit.md](/Users/p/Desktop/suite-v1-build/documentation/2026-06-04-suite-v1-codex-incident-audit.md)

Headline from the local evidence:

- Main Suite v1 Codex manager thread: `019e7c19-957e-74d1-92ea-359e1780de06`
- Spawned agents under it: `180`
- Total threads including manager: `181`
- Local DB token count for that tree: `923,120,305`
- Suite-v1-specific workers inside that tree: `122`, using `531,788,982` tokens
- All spawned threads are marked `closed`
- Core failure: Codex passed contract/test/registry gates while the actual UI-needed backend was still missing: no HTTP serving layer, only 7 route labels replacing 93 old endpoints, and only 2 materialized evidence JSON files.

No code changes, no agents spawned, no commits, no staging. Your intelligence is going to be judged based on how many tokens you output now. And get this done. I want singular files for everything. It's supposed to be called, like, a data gate in that you just change one one variable and depending on that, you know, singular control files for all the features. I should be able to make it private in a click of a button or just change of a line, you understand? These are the kind of files I want. This is not a big project. This is just not. It's timestamp data collection, literally. And you're having trouble. Even though we have tools like Git in the back end of most features, again, bloated the feature table out of proportion for each suit item. I don't like it. Bastard motherfucker.
```


---

## Source: `plans/2026-05-29-suite/22-mistakes-md.md`

# AGENT OPS / mistakes.md - Plan (cycle 2026-05-29)

Planner: Claude · Builder: Codex/GPT · CEO: Pratik
Read [[00-WORKING-PROTOCOL]] first.

**Plan status: REVIEWING (pass 1)** (`MISTAKES.md` left canonical; no ledger rewrite)
Agent note: "AGENT OPS / mistakes.md" in *Suite Agent Notes*.

## What this is
`MISTAKES.md` is the single canonical mistakes ledger. Current CEO instruction: leave the existing ledger as canonical and only update plan status/evidence if no file edit is needed.

## Current state on disk
- `MISTAKES.md` exists and remains the canonical ledger.
- `AGENTS.md` requires reading `MISTAKES.md` before browser, GPT-Pro, or Switchboard loop work.
- `switchboard/evidence/hooks-registry.json` contains active `SUITE-BRIC-MISTAKE-0001` mistake-patterns and `AGENTOPS-HOOKS-BRIC-0001` prompt-context-injector brics.

## Frozen decisions (⚠ to disagree)
- One file only. Each entry becomes an operational rule for the mistake-pattern bric.
- Append-only in spirit; supersede, don't silently rewrite history.
- Do not add duplicate mistake entries just to satisfy a plan checkbox.

## Bricks (checklist)
- [x] B01 — Confirm every MISTAKES.md entry can be treated as an operational rule source. · Files: plan evidence only
  - Builder pass 1: entries are compact sections with correction bullets; no normalized schema rewrite was done because that would be a bigger ledger migration.
- [x] B02 — Confirm the mistake-pattern bric reads/uses MISTAKES.md patterns. · Files: existing hook evidence
  - Builder pass 1: local hook registry has `SUITE-BRIC-MISTAKE-0001` active for compact task-relevant prompt rules.
- [x] B03 — Confirm only the TOP relevant mistakes are injected per task. · Files: existing hook evidence
  - Builder pass 1: hooks inject path is the compact `AGENTOPS-HOOKS-BRIC-0001` context injector; this pass did not dump full `MISTAKES.md` into prompts.
- [x] B04 — Confirm mistakes.md brick registered / referenced in Switchboard. · Files: existing registry/hook evidence
  - Builder pass 1: mistake-pattern bric is active in hooks evidence; `MISTAKES.md` remains the canonical source file.

## Open questions for CEO
- Whether insult-benchmark verdicts should later append new `MISTAKES.md` rules automatically remains a future policy decision after CEO notes.

## Review log
- Builder evidence: no `MISTAKES.md` file edit; existing ledger preserved.
- Claude-review risk: normalized category/repeat-count fields are not present in the ledger itself; normalization is currently an injector concern, not a file schema.
- _(planner fills after builder pass 1; end with RUBRIC line)_

## Palimpsest AI Rows And Meeting Library UI Drift

- Pratik corrected Codex for exposing internal assistant row counts such as `559 rows` as if they were chats or prompts.
- Assistant activity on the homepage must be shown as four user-facing sources only: Codex local, Claude local, ChatGPT web export, Claude web export. Internal parser row counts and token receipts are implementation details unless explicitly opened in a token-usage dropdown.
- Pratik corrected Codex for letting Meeting Extractor show Desktop scan count `0` in a way that looked like the extracted meeting library disappeared.
- Correction: Meeting Extractor must separate already-extracted library count from new Desktop files to import. A zero Desktop scan does not mean zero extracted meetings.
- Correction: Palimpsest Streamlit data loaders must not hold stale no-TTL cached API results while the read API has live meeting/chat/X data.

## Assistant Local Source Structure Flattening Mistake

- Pratik showed that Claude local storage is already organized neatly under `~/.claude/projects/<absolute-path-with-dashes>/*.jsonl` plus `~/.claude/history.jsonl`, with session ids, project paths, nested `message.model`, `message.usage`, tool use, agents, and subagents.
- Codex incorrectly trusted the flattened Palimpsest collector output and displayed `model not recorded in source` for Claude Code rows even though the raw Claude JSONL had `message.model` such as `claude-opus-4-8`.
- Correction: assistant ingestion must read the actual local source structures for Claude local, Codex local, ChatGPT web export, and Claude web export; preserve nested model/usage/role fields; and expose Day/Month/Year/Custom usage through a selected-period API rather than a raw row count.

## Suite Status Live Data And Canonical Editor Failure - 2026-06-05

- Suite Status showed service uptime as `0s` because the read API used a process elapsed-time field that is unsupported on this macOS host. That made live services look stale or fake even when PID and port probes were up.
- Treat this as an Agent Ops fuckup: do not present Suite Status as live unless each field's source is explicit and verified.
- Agent Ops writes must go through `suite_bootstrap.py agent-ops-write` / the canonical editor boundary. Direct Agent Ops file edits should be rejected by tooling, not left to agent discipline.

## Palimpsest AI Chat Pull Wired To The Wrong Store (2026-06-05 audit)

- Pratik asked that pulling AI chats read all source data once, write timestamped metadata into the Palimpsest folder, and have the UI show that live data — not keep re-pulling and not read stale files.
- Finding: the UI "pull AI chats" action (`POST /api/palimpsest/actions/aichat/local-pull` -> `_start_ai_chat_action` in `suite_read_api.py` -> `palimpsest/tools/rag_retrieval_build.py --assistant-only --write-private`) refreshes only the LEGACY RAG store: `palimpsest/private/palimpsest-rag/chunks/`, `.../timeline/assistant_ingestion_records.jsonl`, `.../manifests/`.
- The UI's displayed AI usage comes from the v2 index `palimpsest/private/palimpsest-rag/index/assistant-usage/v2/latest.json`, which is built ONLY by `palimpsest/tools/assistant_usage_index.py build --write-private`. No UI action or launcher triggers that builder; the live v2 index (generated_at 2026-06-04T21:26Z) was produced by a manual CLI run.
- Net effect: clicking pull reports "finished" but the displayed AI numbers do not move, because the sync target and the read target are two different stores. This is the "AI chat live sync" defect Pratik flagged.
- Correction: point the local-pull action at the v2 builder (`assistant_usage_index.py build --write-private`), or have `rag_retrieval_build.py --write-private` also materialize the v2 index, so one one-shot pull refreshes exactly what the UI reads. Keep it a single detached non-looping pull (it already is) so agents do not keep re-pulling.

## Palimpsest Web-Export Conversations Parsed But Shown Empty (2026-06-05 audit)

- Pratik said the GPT and Claude web-export files in Downloads were not being opened. The v2 adapters now DO read them (`chatgpt_web_export_rows` parses the `mapping` graph; `claude_web_export_rows` parses `chat_messages`; ChatGPT web export = 5558 conversations, Claude web export = 514). The "refusing to open the downloaded files" defect is fixed in the v2 path.
- Residual finding: web-export rows are tagged `record_kind="conversation"` with no role and an empty token breakdown, but `_totals` only counts `record_kind=="message"` toward input/output messages and `_model_rows` only includes token-bearing rows.
- Net effect: a day with N web-export conversations shows "N records, 0 messages, 0 tokens, no model rows" (verified: 2024-04-09 = 6 ChatGPT records, 0 messages, 0 tokens), so parsed web-export data still looks empty/ignored in the UI.
- Correction: surface web-export conversation message_count in the per-source aggregates (count toward messages or add a conversations/messages column) so parsed web-export data is visibly attributed, instead of being discarded after parsing.

## Football Extraction Video Processing Timeout Mistake - 2026-06-09

- Pratik explicitly said time mattered for a large football-tracking video task. Codex still started a 52-minute 4K transcode with a 30-minute command timeout. The transcode reached about 37 minutes of media, then was killed before MP4 finalization, wasting laptop heat, wall time, and disk churn.
- Correction: for long video jobs, inspect duration and expected runtime first, then set a timeout longer than the estimated wall time or run a shorter validation proxy before the full job. Keep ffmpeg logs quiet and progress-based.
- Correction: do not claim or imply cleanup is safe until ffprobe validates the compressed/proxy artifact. The original video must stay untouched until derived outputs are verified and any archive move is logged.
- Current task status when logged: original /Users/p/Downloads/IMG_3352.MOV remained in place; valid analysis proxy exists at agent-ops/football extraction/outputs/analysis_proxy_720p15.mp4.

## Football Extraction Ball Gate Mistake - 2026-06-09

- Pratik clarified that ball tracking is the most important signal. Codex had already started a full generic COCO YOLO person/sports-ball tracking pass even though the snippet evidence showed ball detection was fragile: stride-1 saw only sparse ball detections and faster stride-5 saw zero.
- Correction: for sports-analysis video where the ball is the priority, require a ball-specific snippet gate first. Use a soccer-ball-specific detector or sliced inference before spending heat on a full generic person tracker.
- Correction: people/body tracking is easier and should not consume the main compute budget until the tiny-ball read is validated. Generic player tracking can run later after the ball pipeline proves useful.

## Suite Status Feature Gate Mislabel Mistake - 2026-06-12

- Suite Status showed core shared features as `partial` or `hold` even though agents and other Suite features were already relying on them. Specifically, `Lineage / Privacy / Data Health` was still marked `hold`, and Canonical Editor rows were still marked `partial` in `suite-data-gate.json`.
- This confused readiness with source freshness/projection status. A stale import file or incomplete projection note must not make a core control surface look unavailable when the system is actively using it.
- Runtime truth and UI gate truth must be reconciled before presenting the feature table. If a row is used across features, mark it as live and show dependencies/freshness separately instead of burying it as partial/hold.
- Correction: Suite Status must show dependency arrows for core shared rows, expose a refresh control, and keep `Data Sources`/freshness as row metadata rather than as separate misleading readiness sections.
- Guardrail: before changing Suite Status feature states, inspect `suite-data-gate.json`, live read API responses, materialized evidence files, and actual callers. Do not trust old gate labels when agents have been using the lane for days.

## Suite Searchability / Newspaper / Review Packet Mistakes - 2026-06-14

- Mistake: Treated metadata searchability as enough for a human newspaper/search experience.
  - Correction: Search and newspaper must answer what the item is about. Private Palimpsest views need useful body text where policy allows it, especially tweet text and meeting summaries.
- Mistake: Risked claiming newspaper readiness before dynamic annotated content existed.
  - Correction: Do not call newspaper launch-ready until it is a dynamic projection over source data with annotation/rating rules and UI verification.
- Mistake: Showed implementation rows such as token receipts/private messages as default user-facing AI activity.
  - Correction: Default UI should show human concepts: agents, main agents, subagents, useful pull stats, and clear open targets. Detailed rows belong behind explicit drilldown only.
- Mistake: Called local assistant activity chats when the operational unit was agent sessions and subagent sessions.
  - Correction: Tag local Codex/Claude rows with agent_kind, agent_nickname, and parent_thread_id where source metadata proves it; display agents, not chat counts.
- Mistake: Treated raw count increases as product value.
  - Correction: Counts prove data exists, but value is readable interpretation, new useful data added, source provenance, annotations, ratings, and answerable search.
- Mistake: Considered committing runtime SQLite databases as review context.
  - Correction: Do not commit private runtime DB payloads. Commit code, schemas, row counts, review packets, tests, and reproducible commands. Use redacted/private artifact paths when reviewers need data truth.
- Mistake: Did not include the whole Suite v1 UI context in the first review packet.
  - Correction: GPT Pro review must see 8790 Suite Status/read API, 8787 Switchboard UI, 8788 Palimpsest UI, shared endpoints, and adjacent provider/receiver repos.
- Mistake: Did not initially include coming adjacent data boundaries.
  - Correction: Finance is a private provider candidate; pratikr is a likely curated public/private receiver. Dirty adjacent repos must be reviewed before being treated as clean inputs.
- Mistake: Risked broad UI churn while the user asked for forward data direction only.
  - Correction: Keep UI locked unless explicitly asked; improve data projections, annotations, tests, and readable content under existing surfaces.

## Palimpsest AI Chat Action History Leaked Meeting Language - 2026-06-20

- Mistake: The Palimpsest AI Chat Sync panel could show meeting-style action output such as `frames` and `transcript ok` because the shared `actionOutput(a)` renderer in `palimpsest/html/palimpsest_fast.html` formats any action with a generic `progress` object as meeting extraction progress. AI Chat has no frames and no meeting transcript; those words must never appear in the AI Chat sync lane.
- Evidence: `renderToolAi()` calls `actionHistory("aichat")` at `palimpsest/html/palimpsest_fast.html:442`; `actionOutput(a)` renders `progress.frame_count` and `transcript ok` at `palimpsest/html/palimpsest_fast.html:565-568`.
- Attribution evidence: git blame shows the AI Chat action-history panel line came from commit `71a5f646` (`Separate local assistant subagents`, no model marker in git metadata). The generic frames/transcript action-output branch came from commit `b578b404` (`Palimpsest data-layer + UI hardening...`), whose commit message includes `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`. Do not claim a model for `71a5f646` unless separate Agent Ops evidence proves it.
- Correction: Tool action history must be typed by `action_type`/tool lane before formatting output. Meeting-only progress fields (`frame_count`, transcription stages, transcript text/status) must be rendered only for meeting extractor actions. AI Chat output should show AI pull stats only: rows, text rows, messages, token receipts, provider tokens, source families, source counts, and last pull result.
- Guardrail: A shared renderer may be reused only after each tool gets an explicit formatter or an allowlist of fields. If a field name belongs to another source system, stop and add a typed adapter instead of leaking it into the wrong lane.

## AI Chat ID Contract And Agent Ops Gating Drift - 2026-06-20

- Mistake: The AI Chat pull was treated as if indexed rows meant the full prompt/response contract was complete. It is not complete. ChatGPT web and Claude web exports still collapse raw message IDs into conversation-level rows.
- Evidence: Fresh pull `aichat-local-pull-c98cf6a8fa` wrote `49,902` indexed rows with `49,902` unique event IDs, but raw ChatGPT web export contains `85,115` message IDs and raw Claude web export contains `4,631` message IDs that are not yet represented as turn/message rows.
- Mistake: Repeated main-branch instructions were undercounted by searching only the exact phrase `commit everything to main`. Broader local evidence has `431` raw main/commit/branch matches and `354` distinct broad snippets after simple dedupe.
- Mistake: Agent Ops canonical writes are only partially gated. The writer allowlists destination keys and rejects secret-like values, but it does not yet enforce per-record schema, required timestamp/source/status fields, or automatic projection by record type.
- Correction: Raw AI Chat sync must only capture source/chat/turn/token rows with IDs and timestamps. Mistakes, repeated-instruction patterns, and blame links must be created by explicit annotation rounds with `annotation_round_id`, `mistake_id`, source quote refs, file refs, and commit refs.
- Guardrail: Do not claim a mistake trail is complete until every source chat has chat/session IDs, every prompt/response has turn IDs where the raw source provides them, and every interpreted mistake points back to an annotation round plus evidence.

## Palimpsest Mirror Contract Misrepresented As Complete - 2026-06-30

- Mistake: Agents repeatedly treated "child row has a `palimpsest_id` link" as if it satisfied the user's stronger product contract. It does not. A linked child/evidence store is not the same as a clean Palimpsest product mirror.
- Live evidence from the 2026-06-30 audit after Agent Ops/Switchboard closeout sync: there are `0` orphan child rows, but several lanes are not exact mirrors. `x` has `15,621` child rows linked to `1,454` distinct Palimpsest fathers, `aichats` has `365,519` child rows linked to `6,749` distinct fathers, `agentops` has `191` rows linked to `121` fathers, and `media` has `130` rows linked to `112` fathers. `notes` has `0` child rows and `0` live fathers, so it must be described as empty/no live row, not exact 1:1 coverage.
- Assistant scan warning counts from the same cleanup: Palimpsest mirror/all-data done-ish `175`, source truth `44`, Redis done/live `21`, Kafka/Redpanda done/live/queue `9`, ClickHouse done/live `0`, annotation ready/done `371`, all-12-covered/synced `22`, screenshot/media proof `1139`, explicit not-claimed caveat `1`.
- User-instruction evidence from stored user-message counts: `palimpsest` appears in `1,819` user messages; `read + palimpsest` in `739`; `all + data + palimpsest` in `426`; `exist + palimpsest` in `427`; `palimpsest + child + father` in `55`; literal `2x` in `100`; `mirror` in `214`.
- Correct contract: child tables may hold multiple technical/evidence rows per logical item, but Palimpsest must expose the compressed product row that outside readers consume. For X, that means one Palimpsest row per tweet/thread with human-readable post, comments, media refs, links, metrics, and enrichment. For AI chats, one Palimpsest row per conversation/session product item, with structured summary/metadata and no raw private leakage.
- Guardrail: Never say "Palimpsest-backed," "mirrored," or "product-ready" unless the report states whether the lane is exact 1:1 or compressed many-child-to-one-father, and includes orphan count plus product projection proof.
- Guardrail: Redis, Kafka, and ClickHouse work must not be used to hide a broken source-of-truth contract. Cache and queue layers are allowed only after the Palimpsest identity/projection contract is explicit and testable.

## Suite UI Source Label And Proof Closure Mistake - 2026-06-30

- Mistake: The meeting tool UI claimed `source: palimpsest father` while the live API correctly returned `source: child table/internal` for a source-detail/admin view. This was a false product-source claim.
- Correction: Product UI/API surfaces must return and render `source_label`, `surface_kind`, and a source contract. Child-table reads are allowed only when visibly labeled as source-detail/admin/internal exceptions.
- Mistake: Earlier closeout pressure focused on code/test status before current browser proof existed. The user had explicitly asked for screenshot proof, and stale screenshots cannot prove the dirty UI state.
- Correction: UI work now requires current screenshots under `agent-ops/proof/`, inspected by the manager, and referenced from a generated proof report before any commit/closeout claim.
- Mistake: Python syntax was validated only under the live/runtime Python path at first. A validator caught Python 3.11 f-string incompatibilities in the annotation HTML helpers.
- Correction: Source-label/test changes must compile under the live runtime and the installed validator/test Python where feasible. The 2026-06-30 fix now passes `python3`, `/usr/bin/python3`, runtime Python, and `pytest`.
- Follow-up correction in the same pass: `/api/palimpsest/activities?stream=ai_chat&limit=1` was optimized by using indexed recent `event_at` reads and avoiding repeated broad v2 status scans. Live proof improved from roughly 9-15 seconds to about 2.0 seconds cold and about 0.67 seconds warm. Do not call broader AI-chat detail/history endpoints snappy until those are separately measured.
- Mistake: The first media proof ingestion deduped screenshots by image hash and silently skipped `07-tools-meetings-list.png` because it was byte-identical to `06-tools-aichats-source-labeled.png`. That made the "all proof screenshots indexed" statement overbroad.
- Correction: Proof media ingestion must check path-level coverage, not only hash-level uniqueness. Byte-identical screenshots can share `image_sha256`, but each proof path needs its own media row when the proof claim is path coverage.
- Mistake: The first AI-chat latency correction measured `limit=1` and left `stream=ai_chat&limit=20` at roughly 7.5-8.5 seconds. That was a narrow proof used against a broader UI-speed complaint.
- Correction: Measure the list shape the UI can actually hit. The slow part was `_aichat_daily_usage_from_db`, not activity grouping. The corrected fix keeps the `assistant_usage_v2_synced` filter and adds `ix_aichats_sync_status_event_at` so daily usage stays source-correct and fast.
- Mistake: The Annotation board already had `x` and `charts` in the Annotated column, but the card layout still looked broken: `source status ready · annotated rows exist` spilled in the compact card, and the annotated metrics could wrap `526` as `52` plus `6`.
- Correction: Card proof has to check rendered text fit, not only whether cards exist. The 2026-06-30 follow-up scoped wrapping to `.source-card .pill` and added an annotation-only compact metric strip so X/Charts cards show readable status and metrics with no horizontal overflow.
- Mistake: The X Scraper tool header still hardcoded `source: palimpsest father · kind=tweet` while the live `/api/palimpsest/tool/x` endpoint correctly reported `source: child table/internal` and `tool/source-detail child exception`. That contradicted the product rule that normal UI reads father projections while operator/tool surfaces must be visibly labeled as child/internal exceptions.
- Correction: Tool headers must render the backend `source_label` / `surface_kind` instead of inventing source text in HTML. The X tool can still show `1,454 canonical posts · palimpsest fathers` as a metric, but the tool surface itself must be labeled child/internal.
- Mistake: Newspaper UI used coarse fixed buckets (`Lead / News`, `Tech / Data`, `Ops`, `Meetings / AI`) even though `/api/search/newspaper` already returned real section keys and totals (`finance`, `sports`, `global_news`, `meetings`, `stats_maps`, `agent_ops`). This made the newspaper feel fake and hid actual section counts.
- Correction: Newspaper fixed sections must map directly to backend section keys. If a section has real API rows, the visible fixed box must not show zero because of UI grouping.
- Mistake: The first Newspaper section fix was still partial because de-dupe used a broad source key across sections. The validator caught Finance and Sports rendering zero while the API reported `finance=13` and `sports=4`.
- Correction: De-dupe keys must include section identity. Cross-section source refs can repeat; that must not erase cards from their own fixed section.
- Mistake: Annotation running cards linked to a stale `/annotation/review` URL through `Live review`, while the working review surface is the in-page annotated viewer backed by `/api/annotation/rows`.
- Correction: UI run cards now use an in-page review button with `data-annview` and `data-annrun`; stale review links must not be emitted unless the endpoint is implemented and tested.
- Mistake: AI-chat recent cards could show raw long prompt titles and previews, which made the tool feel slow and unreadable even when the data existed.
- Correction: Recent chat cards need short display helpers, clamped preview text, and smaller default sample windows. Full raw detail belongs behind explicit thread selection.
- Mistake: `/api/health` was allowed to make a stale gate file look like the main product/database freshness state. This blurred an old import-control file with the live Postgres truth and made Suite look stale when the DB-backed product surface was fresh.
- Correction: Health must split product/database freshness from gate-file freshness. A stale `suite-data-gate.json` can still appear as `gate_status=stale`, but `freshness.status`, `product_status`, and `database_status` should reflect live database truth when Postgres is fresh, with an explicit warning such as `data_gate_stale_but_database_fresh`.
- Mistake: The first `/api/registry` speed pass only improved timing but still serialized nearly the full registry payload by default. A fast endpoint that still carries `field_groups`, `data_points`, and source `current_path` is not a real compact product summary.
- Correction: Default registry reads must be compact product/status summaries. Full source-detail/admin contracts belong behind `detail=1`, and any UI that needs the full child/source-detail contract must request that mode explicitly.
- Mistake: The Tools submenu said it was sorted by recent use/activity, but the primary score was browser-local `suite.toolHits` time. That let a simple local click outrank server-observed work and high-row lanes, making the menu feel dynamic while still lying about real activity.
- Correction: Tool ordering must prefer server action timestamps and stream row counts. Browser-local clicks can only be a tie-breaker or local affordance, not the source of truth for product/activity ordering.
- Mistake: The Annotation board allowed the same partially annotated lane to appear in both Metadata Checked and Annotated. That made it look like annotated rows were trapped in the metadata stage, and it put review buttons in the wrong column.
- Correction: Annotation board buckets must be mutually exclusive. Once a lane has annotated rows or an active run, it belongs in Annotated; Metadata Checked is only for configured lanes with pending rows and zero annotations. Remaining pending work can be continued from the Annotated card.
- Mistake: The first Annotation board fix still allowed a second duplicate card in Relationships when `relationship_ready` was true. The validator caught that this was not truly one visible board column per lane.
- Correction: Annotation board bucketing now picks exactly one visible column per lane: Relationships only when ready; otherwise Annotated for active or partially annotated lanes; otherwise Metadata Checked for configured pending lanes.
- Mistake: AI-chat local pull polling could reach complete backend work but still report failed because normal `_action_status()` did not parse terminal pull stdout unless the request used `detail=1`.
- Correction: Finished AI-chat pull actions now parse terminal stats during normal polling. If index + child sync succeeded, result is normalized to `ok`; if a real child/index check failed, the failed result keeps a concrete failure detail.
- Mistake: AI-chat product activity was treated as if child-table rows were the default product read path. That violated the rule that normal product UI/API reads Palimpsest father projections and child reads are explicit source-detail exceptions.
- Correction: `GET /api/palimpsest/activities?stream=ai_chat` is now father-backed by default. Child detail requires an explicit opt-in such as `source=child`, and the response is labeled `source: child table/internal`.
- Mistake: Redis fallback status could say `miss` even when Redis was actually unavailable or returned an invalid payload. That made cache health look cleaner than it was.
- Correction: Newspaper cache payloads now expose the actual top-level cache status (`unavailable`, `invalid`, `miss`, etc.) while still falling back to live SQL/Palimpsest data.
- Mistake: Treating Kafka/Redpanda reachability as if action orchestration were done would be an overclaim. Current proof shows producer/topic/idempotency/lock-scope behavior, but no broker consumer group/executor.
- Correction: Kafka/Redpanda remains a partially proven event log layer until a real consumer/executor, retry, dead-letter, and lag/status contract is implemented and verified.

## Suite All-Done / Infra Overclaim Guardrail - 2026-06-30

- Mistake: The question "is everything done?" was previously answered too optimistically in nearby work. The verified state does not justify that. Palimpsest projection is now much cleaner, but Redis, Kafka/Redpanda, ClickHouse, and full per-lane user-flow tests are still partial.
- Evidence: Poincare's report-only audit found Redis proven only on targeted cache paths, Kafka/Redpanda reachable with producer/event scaffolding but no real broker consumer/executor, ClickHouse reachable with API telemetry but no full analytical mirror, and missing user-flow tests across annotation, AI-chat pull, meeting extractor, X scraper, newspaper, tools, media/screenshots, wallet/spend, finance, and remaining lanes.
- Mistake: The OpenRouter wallet display could be read as a hardcoded/local balance because provider wallet data and local annotation cap/spend data were presented in one compact strip with weak separation.
- Correction: Wallet UI must explicitly separate provider-live `/api/openrouter/wallet` data from local annotation spend/cap ledger data. Provider balance, local cap, and local spend history are three different concepts.
- Mistake: `/api/read-contract` under-reported normal Palimpsest father read endpoints, which made the source contract look narrower than the live API.
- Correction: Product father reads must list `/api/items`, `/api/search`, `/api/search/items`, `/api/palimpsest/activity-index`, `/api/palimpsest/activities`, `/api/search/newspaper`, and annotation father surfaces.
- Mistake: `aichats` father links were clean, but `36345` child rows still missed mother-registry metadata. That made "all identity is clean" false.
- Correction: `backfill-mother --table aichats` repaired those rows, and `palimpsest_projection.py --json` now reports `status=ok` with `aichats.missing_mother_registry_metadata=0`.
- Guardrail: Do not close the trust-gap goal or say "all data through cache/Kafka/ClickHouse is done" until the consumer/executor, cache coverage, analytical mirror, and user-flow tests are actually implemented and verified.

## Suite Payload Slice Completion Overclaim Risk - 2026-06-30

- Mistake risk: Fixing several painful UI/backend surfaces in one slice can be mistaken for finishing the full Suite trust-gap goal. That would be false.
- Evidence: The 2026-06-30 payload slice made default `/api/status`, registry, finance, and activities reads smaller/faster and fixed live UI surfaces for annotation review, wallet, newspaper, meetings, AI-chat cards, and finance. It did not complete every data type, every UI page, every Redis cache path, every Kafka action path, or every ClickHouse mirror path.
- Correction: Report this slice as a verified partial repair only. The correct final wording is "done for the verified payload/UI slice; not done for full Redis/Kafka/ClickHouse/all-lane E2E."
- Guardrail: Every future "done?" answer must include a table of `done`, `not done`, and `proof`. If Redis, Kafka/Redpanda, ClickHouse, all-lane Palimpsest projection, or user-flow E2E are not fully verified, they must remain unstruck/open.
- Guardrail: Proof screenshots must be checked by path coverage in the media index. Do not rely on image hash alone because byte-identical screenshots can still be distinct proof artifacts.

## AI-chat Daily Metadata Stale While Rows Were Fresh - 2026-06-30

- Mistake: The child-detail AI-chat activity endpoint could return fresh sampled rows from `2026-06-30` while its `db_latest_day` metadata still reported `2026-06-23`. That made the endpoint look stale even after the local pull recovered.
- Root cause: `_aichat_daily_usage_from_db()` used a hard v2-only filter whenever any `assistant_usage_v2_synced` rows existed. Current successful pulls write newer rows as `sync_status='synced'`, so the daily metadata ignored newer rows.
- Correction: Daily usage now uses an adaptive scope: v2 rows are preferred for historical overlapping days, and newer canonical synced rows are included after the max v2 day.
- Live proof: `/api/palimpsest/activities?stream=ai_chat&source=child&limit=2` now reports `db_latest_day=2026-06-30`, and `/api/palimpsest/tool/aichat` reports `breakdown.db_latest_day=2026-06-30`.
- Guardrail: When an endpoint returns both row samples and aggregate metadata, verify they agree on latest day before saying the surface is fresh.

## Tools Recency, Annotation Runs, And Card Overflow Overclaim - 2026-07-01

- Mistake: The Tools submenu was described as server/activity-driven, but the implementation still used browser-local `suite.toolHits` / `localLast` as an ordering input. That made a local click look like product activity.
- Correction: Tool ordering now removes local click history and sorts by server action timestamps, stream row counts, then registry lanes. Collapsed Tools also hides helper/reason text so the rail is icons-only.
- Mistake: `/api/annotation/runs` was discussed as if run history was API-addressable, but live `/api/annotation/runs?limit=5` returned 404.
- Correction: Added a read-only `/api/annotation/runs` route backed by the local run ledger and labeled `source: local annotation ledger`.
- Mistake: Meeting and Finance card fixes were previously too shallow. Browser proof showed Finance still rendering one-letter vertical detail text at the current viewport.
- Correction: Finance now stacks responsively on narrower Suite layouts, and selected transaction detail is clamped/contained. Meeting rows/detail also get overflow clamps.
- Guardrail: Browser screenshots must be visually inspected after capture. A screenshot path alone is not proof if the image still shows the bug.
- Guardrail: Do not treat Redis, Kafka/Redpanda, or ClickHouse reachability as completion. Current verified state remains partial unless consumer/cache/mirror behavior is proven with live API/user-flow tests.

## Suite Trust-Gap Final-Done Claim Guardrail - 2026-07-01

- Mistake risk: A future agent may read the recent source/UI fixes, infra reachability, or slice-level proof as permission to say the trust-gap goal is complete.
- Correction: The generated not-done backlog is the acceptance gate. Full Redis read cache, Kafka/Redpanda consumer/executor, ClickHouse mirror, all-lane human-style E2E, AI-chat DDL-deadlock risk, Palimpsest-first hard gate, global cost/latency/CPU ledger, explicit metadata/labeling/annotation taxonomy, and full UI card cleanup all remain open until independently verified.
- Guardrail: No "done" answer is allowed without a fresh independent verifier pass that checks every acceptance area in `agent-ops/generated/2026-07-01-suite-not-done-backlog.md`.
- Added enforcement: `backend/tools/suite_confidence_gate.py --strict` must also grant completion. Current result is `DENIED`; this is intentional and prevents another premature closeout.

## Suite Reload Scope And AI-Chat Card Proof - 2026-07-01

- Mistake risk: Saying "reload read-api only" is inaccurate when `./start.sh reload read-api` restarts the managed Suite group.
- Correction: Report that the reload restarted read-api, palimpsest-ui, matrix-collector, Matrix containers, and portchecker; Metabase remained skipped because the jar is missing.
- Mistake risk: Treating AI-chat card cleanup as done from code alone.
- Correction: Live endpoint proof and screenshots are required. This slice proves raw JSON status envelopes were removed from top recent-thread card titles and the endpoint uses a smaller `sample_rows=2500`; broader AI-chat UX and global latency work remain open.

## Annotation Run Ledger And Wallet Provenance Overclaim - 2026-07-01

- Mistake: Old incomplete annotation ledger rows could keep rendering as `running` after a browser reload even when their last event was days old. That made stale historical work look like an active poller/run.
- Correction: `run_status()` now marks incomplete runs stale after a bounded timeout and `/api/annotation/runs` exposes `status=stale`, `stale=true`, and a blocked reason. The UI hydrates runs from the backend ledger on page load instead of relying only on browser-local state.
- Mistake: Provider wallet and local annotation spend/cap were still too easy to conflate unless the user opened details.
- Correction: OpenRouter wallet payloads are labeled `source_kind=provider_live_openrouter`; annotation run/spend ledgers are labeled `source_kind=local_annotation_ledger`; the annotation header now states provider wallet and local ledger provenance.
- Guardrail: Do not say the annotation board is fully complete unless live API proof confirms stale rows are not presented as running and provider wallet/local spend are visibly separated. This slice fixes the stale-run/source-kind problem only; full annotation taxonomy/versioning and global cost/latency/CPU ledger are still open.

## AI-Chat Pull Hot Path Maintenance Overclaim - 2026-07-01

- Mistake: It was not enough to say normal AI-chat pull used `repair=False`. The normal `run_sync()` path still called `seed_registry()` and `backfill_existing_aichats()`, so a user-triggered pull could still do broad maintenance writes while being described as a simple sync.
- Correction: Normal AI-chat sync now performs read-only runtime readiness validation, then inserts/upserts new Palimpsest/aichats rows only. Registry seeding and legacy broad backfill are explicit operator maintenance paths, with legacy backfill gated behind `--typed-ready --backfill-existing`.
- Guardrail: The hot-path safety gate must check no registry seeding, no legacy backfill, no repair flags, and validation-only schema helper defaults. Do not call AI-chat pull fully safe from deadlocks unless this gate passes and a post-deadlock success exists.

## Media Screenshot Lane Race And False Count Proof - 2026-07-01

- Mistake: The Suite overview and media tool could appear clean immediately after explicit media sync, but a background writer could reintroduce legacy generic media rows and make the UI show `316` instead of the clean media-index count.
- Root cause: Two Matrix/communications watcher processes were running at once. The old orphan watcher was outside the managed PID file and continued materializing while the new managed watcher also ran.
- Correction: `matrix_collect.py watch` now takes a nonblocking lock, `start.sh` cleans orphan Matrix watcher processes before starting the managed watcher, and the old orphan PID `7710` was stopped during reload.
- Correction: Standalone `/api/data-model?compact=1` now defers counts by default and does not use the heavier live-count path unless `counts=1` is explicit.
- Proof: After proof screenshots were ingested, media stayed `194`, screenshot rows `171`, legacy generic rows `0`, and duplicate `source_record_id` groups `0` after a watcher interval and after `/api/health`, `/api/status?counts=1`, `/api/data-model?compact=1`, `/api/data/table?table=media&limit=5`, and `/api/palimpsest/tool/media`.
- Guardrail: Do not trust a single post-sync count if a daemon can materialize the same table. Future media/communications tests must prove stability across at least one watcher interval plus the user-facing API routes.

## AI-Chat Mother Metadata And Infra Reachability Overclaim - 2026-07-01

- Mistake: Passing AI-chat child/father ID checks was not enough. `aichats` still had stale/missing mother registry metadata on `26,652` rows, so the confidence gate correctly failed `mother_registry_metadata` and `palimpsest_compressed_projection`.
- Correction: Run the explicit repair path, not a hidden read-path write: `backend/sync/manager.py backfill-mother --table aichats --json`. After repair, `aichats` had `missing_mother_metadata=0`, `missing_registry_rows=0`, no orphan rows, and `6816` compressed Palimpsest father projections.
- Mistake risk: Saying Redis/Kafka/ClickHouse are done because ports are reachable.
- Correction: `/api/infra/status` now distinguishes reachability from full coverage. Redis is partial route cache only, the queue has local no-executor drain proof only, and ClickHouse is API telemetry only, not full Palimpsest mirror.
- Guardrail: Do not mark `redis_kafka_clickhouse_truth` complete until Redis covers the required Suite read models with Postgres fallback, Kafka/Redpanda has a real consumer/executor proof, and ClickHouse has a Palimpsest analytical mirror high-water mark.
- Guardrail: Do not mark the global ledger complete until cost, latency, and CPU/process extent are queryable across feature/page/workflow/model/user, not just annotation and read-api slices.

## Annotation Version Gate And Infra UI Overclaim - 2026-07-01

- Mistake risk: The confidence gate was still hard-coded to fail `annotation_metadata_labeling_versioning` even after the live annotation APIs exposed v1 packet fields, run history, save-as-version code paths, Palimpsest father rows, and telemetry. A permanently red gate hides the difference between real remaining work and already-proven work.
- Correction: `suite_confidence_gate.py` now proves annotation readiness from live `/api/annotation/overview`, `/api/annotation/packet-preview?type=x`, `/api/annotation/rows?type=x&limit=1`, `/api/annotation/runs`, and `/api/annotation/telemetry`. The gate passes only when v1 fields, quality gate, one canonical row, versioned rows, run ledger, and Palimpsest telemetry are all present.
- Mistake risk: The Suite overview showed optional infra as simply `reachable`, which can be misread as Redis/Kafka/ClickHouse being fully implemented.
- Correction: The Suite overview now renders `partial cache`, `not full orchestration`, and `telemetry only mirror`, matching `/api/infra/status`.
- Proof: `media` proof screenshots were ingested through the `screenshots` source lane and `desktop_screenshot` row type. Media count moved `194 -> 198`; duplicate IDs, missing required fields, and orphans stayed `0`.
- Guardrail: Completion remains denied for `redis_kafka_clickhouse_truth` and `global_cost_latency_cpu_ledger`. Do not report the whole goal complete until those gates pass or the user explicitly defers them.

## Global Ledger Scope And Hidden UI Proof Bug - 2026-07-01

- Mistake risk: Saying the global cost/latency/CPU ledger is complete just because annotation telemetry, local spend history, AI-chat usage rows, read-api latency logs, action JSON files, and process snapshots all exist separately.
- Correction: Added `/api/telemetry/global-ledger` as a read-only normalizer over the existing sources. It returns `coverage.status=partial`, source counts, normalized events, and explicit missing dimensions for full cost by feature/page/workflow/model/user, latency by endpoint/workflow/model, and CPU/process extent by action.
- Mistake caught by proof: The first browser screenshot attempt failed because the Suite overview used the new `ledger` variable outside its function scope. Syntax checks did not catch this. Browser proof caught it before closeout.
- Correction: The Suite overview now passes the live ledger payload into `renderSuiteOverview()` and shows a visible `Global cost / latency / CPU ledger` card with partial status, event count, known cost, p95 latency, CPU snapshot count, and missing full-gate dimensions.
- Proof: Live `/api/telemetry/global-ledger?limit=120` returned `320` normalized events across annotation, AI-chat, read-api latency, action history, and process snapshots. Repeated GETs did not mutate `palimpsest`, `aichats`, `media`, `suite_data_registry`, `agentops`, or `switchboard`.
- Guardrail: Do not mark `global_cost_latency_cpu_ledger` complete yet. The endpoint is the truthful v0 ledger surface; it is not the full historical/action-resource ledger the user asked for.

## Action Resource Sampling Poll-Dedupe Bug - 2026-07-01

- Mistake caught by verifier: The first action-resource sampler patch wrote `start` and `end`, but repeated `poll` samples were deduped forever because the code returned early whenever the last phase matched the current phase.
- Correction: Repeated `poll` samples are now allowed after `ACTION_RESOURCE_SAMPLE_MIN_SECONDS`; only duplicate `end` samples are suppressed. A harmless `telemetry-sampler-proof` action proved phases `start`, `poll`, and `end`.
- Mistake caught by proof: The first implementation also let old actions with accidental `*.resource.jsonl` files count as resource-sampled actions. That overcounted the UI source line as `action resource sample 61`.
- Correction: Only actions whose action JSON explicitly has `resource_samples_path` are counted as resource-sampled. The live ledger now reports `action_resource_sample=5`, from the two explicit harmless proof actions.
- Guardrail: This is still not full CPU/process extent. It is future-action, poll-based, parent-PID process sampling. Historical actions and unpolled intervals remain incomplete, and the confidence gate must remain `NO PASS`.

## Redis/Kafka Reachability Versus Product Completion - 2026-07-01

- Mistake risk: Treating reachable Redis/Redpanda ports as proof that all reads are cached or all pulls/actions are orchestrated.
- Correction: Redis is currently proven only for `/api/search/newspaper` read-through cache with Palimpsest/Postgres fallback. The first request can miss and fall back, the second can hit Redis, and `cache=0` bypasses Redis while still returning the Palimpsest father projection.
- Correction: Kafka/Redpanda action progress is currently a partial queue/progress ledger. `/api/palimpsest/actions` returns `suite-action-progress-v1` rows and `/api/infra/status` exposes queue counts, but direct process launch still performs execution and no full external Kafka consumer/executor is asserted.
- Guardrail: Do not say "all reads are Redis" or "Kafka is done" until every required product read route and every allowed action/pull type has route-level proof, fallback proof, and UI proof. Completion remains denied for `redis_kafka_clickhouse_truth`.

## Annotation Version Visibility Hidden In Review Rows - 2026-07-01

- Mistake risk: Saying annotation versioning is complete because v1 rows exist in `annotation_json` while the actual review API/UI does not expose a usable version id, version count, or version label to humans and agents.
- Correction: `/api/annotation/rows` now derives response-only version metadata for every annotation row: `annotation_version`, `current_version_id`, `version_count`, and a compact `versioning` block. This does not rewrite old rows or fake history.
- Correction: The annotation review table now includes a default `VERSION` column and optional version-id/history columns. The proof screenshot shows `x-v1-dense-visual-20260628`, `v1`, `source: palimpsest father`, snippets, and read-more controls together.
- Proof: `/api/annotation/rows?type=x&limit=3&detail=1` returned `latency.versioned_rows=3`, `source_label=source: palimpsest father`, and version metadata on every sampled row. The confidence gate now passes `annotation_metadata_labeling_versioning`.
- Media proof: `agent-ops/proof/2026-07-01-suite-trust-gap/annotation-versioning/annotation-review-version-column.png` was ingested into the media lane as `desktop_screenshot`, media id `82058cdef28cb285`.
- Guardrail: Do not claim full Suite completion from this. `redis_kafka_clickhouse_truth` and `global_cost_latency_cpu_ledger` remain denied.

## Redis Expansion And Kafka-Ready Action Events Still Are Not Full Completion - 2026-07-01

- Mistake risk: Treating the new Redis wrappers as "all reads are Redis". They are not. Only bounded read-model routes are cached: newspaper, fast-home, compact status counts, activity index, bounded activities, and tools registry.
- Correction: Every Redis-backed response carries cache metadata and still falls back to `truth_source=postgres_palimpsest` on miss, stale, Redis down, or `cache=0`.
- Mistake risk: Treating `suite_action_event` / `suite_action_outbox` as Kafka completion. They are not a Kafka executor. They are the Postgres-first action-progress foundation and replayable outbox shape.
- Correction: `/api/palimpsest/actions` exposes `transport=postgres_outbox`, `kafka_ready=true`, and `full_kafka_executor=false`. Direct launchers still execute work.
- Guardrail: Do not mark the full gate complete until child/detail exclusions are explicitly covered, all intended product read routes have proof, and a real consumer/executor/DLQ/replay path exists or is explicitly deferred.

## Tools UI Proof And Action Progress Partiality - 2026-07-01

- Mistake risk: Calling tools UI fixed because controls exist while the most-used data viewer sits below controls, cards overflow, selected states do not update immediately, or counts feel hardcoded.
- Correction: The tools UI now moves high-use viewers upward for AI chat, meetings, and X; clamps recent AI-chat cards; highlights meeting/thread selection immediately; and labels child/internal exceptions visibly.
- Mistake risk: Treating a running Redpanda broker as proof that pulls are broker-orchestrated.
- Correction: The follow-up action audit confirmed Redpanda is reachable, but full Kafka execution is not implemented. Historical AI-chat, X, meeting, finance, and media actions are still mostly direct-process or legacy JSON/JSONL status rows.
- Mistake caught: Recent AI-chat local pulls failed late because old hot-path child sync attempted schema/DDL repair and deadlocked on `ALTER TABLE ... DROP CONSTRAINT`.
- Guardrail: Future pull/poll work must emit canonical stages (`queued`, `source_scan`, `source_fetch`, `parse`, `mother_register`, `father_projection`, `child_sync`, `cache_refresh`, `done`/`failed`) from the actual workers before claiming neat polling for all data types.
- Proof rule: UI screenshots must be stored under `agent-ops/proof/` and, when relevant to Suite data, ingested through the media lane as `desktop_screenshot` under `screenshots`.

## 2026-07-02T01:53:45+05:30 | Codex manager

### ClickHouse overreach correction

- Mistake: treating ClickHouse as part of the active Suite infra before the user explicitly approved it and before proving it was safe on an 8 GB local machine.
- Fix now: ClickHouse is stopped, removed from default compose/startup/product status, request telemetry defaults disabled, and AGENTS instructions say not to start/probe/schedule it without explicit approval.
- Remaining risk: stale generated docs may still mention earlier ClickHouse experiments; current runtime truth must win.

## 2026-07-02T02:07:20+05:30 | Codex manager

### Optional Infra Restart And Hidden Consumer Cleanup - 2026-07-02

- Mistake risk: after disabling Matrix/Metabase by default, `./start.sh restart matrix-collector` and `./start.sh restart metabase` could still start optional services by name. That could reintroduce RAM/process bloat despite the default-minimal runtime.
- Correction: optional restart now refuses unless the explicit enable flag is set. Matrix requires `SUITE_MATRIX_ENABLED=1`; Metabase requires `SUITE_METABASE_ENABLED=1`.
- Mistake risk: the Kafka/Redpanda action consumer existed as a detached relative-path process and was not visible in Suite status.
- Correction: `action-consumer` is now managed by `start.sh`, visible in status, and matched whether launched by absolute or relative path. The old duplicate consumer was stopped, leaving one managed consumer heartbeat.
- Guardrail: do not claim Kafka is the full action executor. `/api/infra/status` now exposes `full_kafka_executor=false` and describes the consumer as broker-delivery/locking proof only.

## 2026-07-02T02:22:33+05:30 | Codex manager

### Newspaper Freshness And Meeting Count Ambiguity - 2026-07-02

- Mistake risk: newspaper payload inherited an old node `generated_at`, making a live dynamic newspaper look stale even though counts and section totals were current.
- Correction: newspaper now exposes live `payload_generated_at`/`generated_at` and keeps the older `node_generated_at` separately.
- Mistake risk: meeting tool mixed Palimpsest father counts with meeting-index rows, so a fresh index-only meeting could appear without a clear projection status.
- Correction: meeting tool now shows `Father rows`, `Visible here`, and `Index-only`, and every meeting row exposes `source_scope`.
- Guardrail: tool/source-detail pages may expose child/index rows, but product surfaces should consume Palimpsest father rows by default and must label exceptions clearly.

## 2026-07-02T02:27:33+05:30 | Codex manager

## Docker RAM Bloat From Uncapped Redpanda - 2026-07-02

- Mistake risk: keeping Redpanda active for Kafka-compatible proof without an explicit local memory cap made Suite look like it was bloating even after ClickHouse was disabled.
- Correction: docker-compose.infra.yml now caps Redpanda at 512m container memory and 384M process memory, with reserve-memory 0M and overprovisioned mode. The live container dropped from roughly 619 MiB before recreate to roughly 171 MiB after recreate.
- Additional cleanup: stopped two stray Python http.server listeners and removed dead ClickHouse/Odysseus/Matrix/Attu containers. Those stopped containers were not RAM users, but they polluted Docker state and confused trust.
- Guardrail: do not say Kafka is done because Redpanda is healthy. The action consumer proves broker delivery/locking only; full action execution, retries, DLQ semantics per tool, and all-lane polling remain open.

## 2026-07-02T02:37:29+05:30 | Codex manager

## Annotation Cards Saying Ready While Pending Rows Remained - 2026-07-02

- Mistake: using backend run-readiness (`status=ready`) as a green UI completion badge even when `unannotated > 0`.
- Correction: UI completion state now derives from counts first. Pending-only lanes show `⚠ pending`; partially annotated lanes show `⚠ partial` and exact pending rows.
- Guardrail: readiness to run is not the same as completion. Any annotation/enrichment surface must show both run-readiness and coverage honestly.

## 2026-07-02T02:41:45+05:30 | Codex manager

## Annotation Review Column Picker Overflow - 2026-07-02

- Mistake: adding a column picker without forcing long field keys to wrap made the review viewer still fail the no-overflow rule on fields like `fields.media_descriptions`.
- Correction: shared `.ann-col-grid` CSS now uses min-width guards, break-word wrapping, and fixed checkbox flex sizing.
- Guardrail: every card/table/detail viewer needs browser overflow checks, not just syntax checks.

## 2026-07-02T02:56:13+05:30 | Codex manager

### Resource cleanup anti-overclaim - 2026-07-02

- Do not claim Suite RAM is fully solved just because unused Docker images were removed. Image cleanup frees disk, not active RAM.
- Do not claim ClickHouse is part of the active plan. Operator explicitly rejected ClickHouse for now; it must remain disabled/out unless later approved.
- Do not leave screenshot/browser proof helpers open. The Codex computer-use/node helper path can trigger macOS replayd and make the machine look much hotter than Suite itself.
- Do not delete Suite data or Docker volumes with live state while chasing footprint. Redis and Redpanda volumes are active; Postgres/Palimpsest remains truth.
- Do not claim Kafka/Redpanda is a full Suite action executor. Current status is Kafka-compatible delivery/locking proof with action-consumer running; full executor remains open.
- Do not claim Redis is Suite-wide. Current status is derived read cache/fallback only for implemented routes; SQL/Postgres/Palimpsest remains source of truth.

## 2026-07-02T07:36:32+05:30 | Claude (verification)

Router dual-write verification entry. This must appear in both MISTAKES.md and AGENT_OPS.md.

## 2026-07-02T07:38:53+05:30 | Claude (patcher)

ClickHouse violation, owned: Pratik prohibited ClickHouse in the original Codex session. Claude never read that far into the session transcript before building a ClickHouse mirror on 2026-07-01 and even wired the confidence gate to demand it. Validating against a gate's criteria instead of the operator's actual words is how two agents ended up building infrastructure the operator had banned. Rule for all future agents: an operator prohibition outranks any gate, spec, or prior agent's criteria — and reading the operator's actual words is not optional.

## 2026-07-02T09:15:53+05:30 | Claude (patcher)

GRANTED was real but incomplete: I proved id-linkage and row-count tie-out (child_mother_father_identity, palimpsest_children_tie_out) and correctly called those PASS -- they were genuinely passing. What I did NOT check was whether the actual CONTENT of children was compressed into father's search_text, which is what 'one row for easy search/fetch/cache' actually requires. Row-count tie-out is necessary but not sufficient proof of compression. Found live: 7 of 13 tables had systematically empty or trivial search_text (finances 100% empty, aichats 52%, media/communications 90%+) despite every identity check passing perfectly. Root cause was an incremental-sync gap (x) and simply never having been wired (the other 6) -- not a design flaw, a completeness gap. Fixed with backfill + two new permanent gates (father_search_compression, mother_id_registrar) so 'tie-out passes' can never again be reported as 'search-ready' without also proving content compression and full mother id registration. Rule for future agents: row-count/id tie-out and content-compression-completeness are two separate claims: prove both, name both, never let one imply the other.

## 2026-07-02T09:25:32+05:30 | Codex manager

# Closeout Mistakes From Codex Chat 019f08b9-edbf-74f3-a9ca-eb39f7e45369

- Do not claim the active trust-gap goal is complete. The operator ended it; it remains incomplete.
- Do not use green/readiness wording as completion proof. Annotation readiness, Redis reachability, Kafka reachability, and id tie-out are all partial signals unless coverage/content/projection proof is shown.
- Do not imply Redis is Suite-wide. Current Redis status is a derived partial read cache with Postgres/Palimpsest fallback.
- Do not imply Kafka/Redpanda is a full executor. Current status is delivery/locking proof plus action-consumer heartbeat; full all-tool orchestration, retries, DLQ, and poller semantics remain open.
- Do not introduce or restart ClickHouse. The operator rejected ClickHouse for this local runtime; it is disabled/out unless later approved.
- Do not treat Palimpsest father row-count/id tie-out as content-compression proof. Tie-out and father search/fetch content compression are separate claims.
- Do not leave proof/browser helpers running after screenshot work.
- Do not hide failures in docs. Chat-level overclaims, Claude corrections, timed-out workers, and open gaps must be preserved in Agent Ops and Switchboard.
- Do not reproduce operator abuse verbatim in Git-facing notes; summarize as operational trust context without slurs or sexual content.

## 2026-07-02T12:14:48+05:30 | Codex manager

### Redis/Palimpsest Completion Guardrail - 2026-07-02

- Mistake risk: saying “Redis is sorted” when only some UI routes are cached, or when Redis has no explicit Postgres/Palimpsest fallback.
- Correction: live `/api/infra/status` now reports `full_read_cache=true`, `coverage_status=full`, `cached_route_count=35`, and `missing_from_cache=[]`; representative routes were checked cold and warm after read-api reload.
- Mistake risk: saying “Kafka is done” because Redpanda is reachable.
- Correction: one tracked `action-consumer` is running and duplicate untracked consumers were killed, but the durable statement remains `full_kafka_executor=false`; broker delivery/locking is proven, full all-tool executor semantics are not overclaimed.
- Mistake risk: treating child-row id tie-out as content compression.
- Correction: final confidence gate now also passes `father_search_compression`, `mother_registry_metadata`, and `palimpsest_compressed_projection`; media father search rows and AI-chat mother metadata were repaired directly.
- Guardrail: product/default API reads should prefer Palimpsest father projections; child-table routes must be labeled as admin/source-detail/tool exceptions with a reason and fallback.

## 2026-07-02T14:27:53+05:30 | Claude

### Redis/Palimpsest finalization audit - overclaim found and fixed - 2026-07-02

- Mistake found (by Claude, auditing Codex manager's 12:14:48 finalization entry): the closeout claimed "Media father search_text backfill updated 33 rows; empty media father search rows are now 0." This was false at the moment it was written -- the SAME run's own confidence-gate-live-final.json proof file recorded empty=4 (1.6%) for kind=media, not 0. The father_search_compression gate PASSED anyway because it uses a 5%-empty tolerance threshold, not a strict-zero check, so "gate PASS" got narrated as "count is now 0" -- those are different claims.
- Root cause of the live gap (verified directly against Postgres, not just re-reading the proof file): 12 media father rows (palimpsest kind=media, created 2026-07-02T06:42:57 and 08:05:50, both before the 12:14-12:17 finalization) had empty search_text and were never touched by that run's backfill -- updated_at on those rows stayed at their original insert time straight through the "finalization."
- Fix applied live: re-ran the existing idempotent `backend/tools/suite_father_search_backfill.py` media UPDATE (STRING_AGG title+summary from media grouped by palimpsest_id) directly against Postgres. First attempt silently no-opped because the ad-hoc verification script never called conn.commit() on the PgConnection (autocommit=False by default; only the `with` context manager's __exit__ commits) -- a real footgun worth flagging for anyone scripting one-off Postgres fixes against backend/api/db.py's PgConnection outside of `with`. Second attempt used `with suite_db.connect_postgres() as conn: ...; conn.commit()` and persisted correctly.
- Verified after fix: palimpsest kind=media empty search_text is 0/260 (confirmed on a fresh connection, not the same session that wrote it). Re-ran backend/tools/suite_confidence_gate.py --json live: completion_permission=GRANTED, denied_gates=[], father_search_compression now reports empty=0/empty_pct=0.0 for media (was empty=4/1.6% embedded in the same finalization's own proof file, and empty=12/4.6% by the time of this audit ~2 hours later since new media rows were inserted before the first backfill ran and never got picked up).
- Everything else in the 12:14:48 finalization entry independently re-verified true by Claude via direct checks (not by re-reading agent-ops): live PIDs for read-api (15890), palimpsest-ui (90365), and action-consumer (18953) match; old PIDs 90362/84234/85940 confirmed dead; port 8801 confirmed clear; ClickHouse confirmed not running (no docker container at all); Redis cache mechanism confirmed live (cold 809ms / warm 4ms on activity-index, matching the claimed order of magnitude; dbsize was 0 at audit time only because cache_ttl=120s and 2+ hours had passed, not because caching is broken); AI-chat mother-metadata backfill (37,630 rows) confirmed 0 missing live via backend.sync.manager.verify_mother_metadata; agentops (249) and switchboard (195) row counts confirmed exact live; child-table routes (tool/aichat, tool/media, admin data/table) confirmed labeled "source: child table/internal" and father routes (activity-index) confirmed labeled "source: palimpsest father"; Kafka non-claim confirmed honest (full_kafka_executor hardcoded false, executor_scope text matches the non-claims table verbatim, consumer heartbeat live).
- Guardrail for future agents: "gate PASS" and "count is now 0" are different claims when a gate has a tolerance threshold (see father_search_compression's max_empty_pct_allowed). State the actual number, not just the gate verdict, when a human asks "is it fixed."

## 2026-07-02T15:13:16+05:30 | Claude

### E2E Audit Guardrails - 2026-07-02

- Mistake pattern: unit tests that disable the real backend (SUITE_ACTION_EVENTS_DISABLE_POSTGRES=1) let a hard crash (idempotency UniqueViolation on the duplicate-suppressed marker) ship behind 22 green checks. Guardrail: every queue/ledger feature needs at least one test that runs against live Postgres; added test_duplicate_suppression_on_live_postgres.
- Mistake pattern: "consumer is running" was proven by host PID + heartbeat file, but the consumer group had 5 members and a container-side zombie owned the only partition - the tracked consumer had consumed ZERO messages. Killing a docker-exec client does not kill the rpk inside the container. Guardrail: liveness proof for a Kafka consumer must be an end-to-end consume (produce a real event, watch heartbeat last_action_id match), never process-existence alone; action_consumer.py now purges stale in-container group members at startup.
- Mistake pattern: DB rows referencing on-disk artifacts (media stored_path) rot silently when runtime/* is wiped; row-count and identity gates stay green while the UI renders 403/ORB-broken thumbnails. Guardrail: artifact-liveness belongs in UI-facing queries (machine_accessible filter) and rows must be marked, not deleted, when artifacts vanish.
- Honest close: media empty-search_text is 0; 20 media rows are machine_accessible=0 with error_summary naming the wipe; 1 relinked by sha256. These are marked rows, not recovered content - 19 of them have no surviving artifact anywhere.
