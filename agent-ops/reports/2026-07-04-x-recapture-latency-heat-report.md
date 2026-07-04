# X/Twit recapture latency and heat incident report

Date: 2026-07-04  
Owner lane: Suite / X child pipeline / Agent Ops  
Primary repo files:
- `/Users/p/Desktop/suite/backend/children/x/twitter/backend/src/twit/scraper.py`
- `/Users/p/Desktop/suite/backend/children/x/twitter/backend/src/twit/cli.py`
- `/Users/p/Desktop/suite/data/children/x/runtime/db/twit.db`

## Executive summary

The first speed fix was real: batched browser extraction cut the original
per-page extraction path from many CDP round trips to one JavaScript page pass.
The 12-post benchmark at `twit-recapture-2026-07-04T042508.219942Z0000`
completed in about 52.1 seconds, or 4.34 seconds per post wall-clock with
4 workers, with 0 failures and 213 replies saved.

The later concurrency/fresh-Chrome rewrite regressed stability. The final
2-worker full run completed as a process, but only recaptured 373 of 1550
queued posts and marked 1176 as failures. The dominant failure was not normal
X unavailability; 1136 failures were `Page.goto: Target page, context or browser
has been closed`, meaning the browser/context died while the worker queue still
treated remaining rows as per-post failures.

The run also redid substantial work. The 4-worker run before the switch touched
449 distinct posts. The 2-worker relaunch touched 308 distinct posts, but 266 of
those overlapped the previous run. That is about 86% redo for the second run's
new post-version writes. The cause is code-level: `recapture_posts()` calls
`self.db.all_posts(...)` and queues every stored post; it has no resume filter
for already-recaptured posts in the current campaign.

## Timeline

| UTC time | Run / event | Result |
|---|---:|---|
| 04:25:08 to 04:26:00 | `twit-recapture-2026-07-04T042508.219942Z0000` | Good 12-post benchmark: 12/12 recaptured, 0 failures, 213 replies, 4.34s/post wall-clock. |
| 05:08:10 | `twit-recapture-2026-07-04T050810.528303Z0000` | Bad 8-post smoke: 2 recaptured, 6 failures, 14 replies, ~190s elapsed. |
| 05:13:13 | `twit-recapture-2026-07-04T051313.893857Z0000` | Bad 12-post smoke: 9 recaptured, 3 failures, 147 replies. |
| 05:18:40 to 07:22:47 | `twit-recapture-2026-07-04T051840.818483Z0000` | 4-worker full run stopped manually: 450 completed in run row, 38 recorded failed in run row, 12556 comments saved. |
| 07:22:59 to 10:36:02 | `twit-recapture-2026-07-04T072259.861273Z0000` | 2-worker relaunch completed as process: 373 recaptured, 1176 failures, 1 unavailable, 8349 replies saved. |

Total wall-clock from full-run start to final completion: about 5h17m22s.  
Actual combined run time: about 5h17m09s.

## Latency evidence

### Original slow path

The first diagnosis was correct: the old extraction path made many separate
browser/CDP calls for each article. Links, images, videos, stats, and text were
fetched separately. On X pages with many articles and repeated reply-scroll
extraction, that expanded into high per-post latency.

### Good benchmark after batched extraction

Run: `twit-recapture-2026-07-04T042508.219942Z0000`

- Workers: 4
- Posts: 12/12
- Failures: 0
- Replies saved: 213
- Elapsed: about 52.1s
- Wall-clock average: 4.34s/post

This is the speed target to preserve.

### 4-worker full run phase timing

Run: `twit-recapture-2026-07-04T051840.818483Z0000`

At 450 completed:

| Phase | Avg per successful post |
|---|---:|
| goto/page load | 24188.0 ms |
| extract | 9204.3 ms |
| scroll | 21449.0 ms |
| db | 1480.1 ms |

The dominant cost was browser/X network and scrolling, not SQLite.

### 2-worker full run final timing

Run: `twit-recapture-2026-07-04T072259.861273Z0000`

| Phase | Avg per successful post |
|---|---:|
| goto/page load | 21887.0 ms |
| extract | 9857.4 ms |
| scroll | 21075.5 ms |
| db | 993.7 ms |

Elapsed: 11582.7s, about 3h13m03s.  
The reported `avg_seconds_per_post` was 31.05 over successful recaptures only.

## Volume captured

These are raw references in written version rows during the two main windows,
not deduplicated durable media objects.

| Window | Post versions | Comment versions | Image refs | Video refs | Link refs | Rows with GitHub links |
|---|---:|---:|---:|---:|---:|---:|
| 4-worker window | 449 | 12942 | 2187 | 639 | 71474 | 220 |
| 2-worker window | 308 | 8349 | 1624 | 433 | 46603 | 191 |
| Combined version rows | 757 | 21291 | 3811 | 1072 | 118077 | 411 |

The X extractor is collecting text, stats, quoted-post structure, image refs,
video refs, and links. GitHub links are included as ordinary links; they are not
currently promoted into a separate GitHub-specific child lane by this recapture.

## Redo and coverage

The 4-worker run wrote versions for 449 distinct post IDs. The 2-worker relaunch
wrote versions for 308 distinct post IDs. Their overlap was 266 post IDs.

Combined distinct post coverage from both windows was 491 out of 1550 queued
posts, or about 31.7%.

The redo happened because the recapture function queues every stored post:

```text
rows = self.db.all_posts(newest_first=newest_first)
...
for row in rows:
    work.put(row)
```

There is no campaign checkpoint, no "skip already recaptured after timestamp",
and no failure-class-aware resume list. Stopping between runs therefore causes
the next run to begin from the full corpus again.

## Failure analysis

### 4-worker run

Observed failure event class:

- `no articles extracted after retry`: 43 event rows

The run row ended with 38 failed items, so event/run counters are not perfectly
aligned. The failure body was not captured, so these rows cannot distinguish
between X rate pressure, rendering failure, login/session degradation, or true
deleted/protected posts.

### 2-worker run

Observed failure event classes:

- `Page.goto: Target page, context or browser has been closed`: 1136
- `no articles extracted after retry`: 40
- unavailable: 1

The failure curve was not gradual. Progress was still plausible at 350
successful recaptures with 37 failures. The final run row jumped to 1176
failures after a browser/context-close wave. That should have been treated as a
run-level abort, not as 1136 independent post failures.

## Chrome renderer and heat explanation

Screenshot evidence:

- Raw proof: `/Users/p/Desktop/suite/agent-ops/proof/2026-07-04-x-recapture-latency-heat/activity-monitor-memory-raw.png`
- Annotated proof: `/Users/p/Desktop/suite/agent-ops/proof/2026-07-04-x-recapture-latency-heat/activity-monitor-memory-annotated.png`
- Media source fact ID: `34666ba8e27aed6f`
- Palimpsest father ID: `item:23638d8da9475eb988e94c305c39ba1e`
- Media child row ID: `item:4f3795f1dc3f5ad8b65fbf06d1e97119`

The screenshot showed an 8GB machine under pressure:

- Physical memory: 8.00 GB
- Memory used: 7.21 GB
- Compressed memory: 2.96 GB
- Chrome parent PID: 88104
- A Chrome helper process around 1.40 GB
- Multiple Chrome renderer helpers in the 300-755 MB range

The final run's browser close log listed 31 Chrome-related PIDs:

```text
88104, 88137, 88138, 88141, 88147, 88148, 88149, 88150, 88153, 88155, 88156,
88157, 88216, 88217, 88218, 88221, 88222, 88223, 88224, 88226, 88227, 88228,
88229, 88230, 88231, 88232, 88233, 88234, 88236, 88421, 88422
```

Chrome does not run one process per worker. It uses a multi-process model:
browser process, renderer processes, network/GPU/storage/utility helpers,
service workers, extension helpers, and site-isolated frames. X/Twitter is a
heavy app: infinite scroll, videos, image previews, link previews, service
workers, and many dynamically inserted article nodes. Even with 2 Playwright
workers, Chrome can legitimately create dozens of helpers/renderers.

The current implementation worsens this because each worker opens its own
Playwright sync instance and CDP connection, then drives a page through repeated
X navigations and scrolls. The CLI also forces a fresh Chrome for every recapture
run. On an 8GB laptop, this creates enough renderer churn and media allocation
to cause heat, compressed memory, and browser instability.

## Root causes

1. Good fix was mixed with an unsafe second rewrite. Commit `0a74814` delivered
   the important speedup. Commit `21cdd31` changed the concurrency and browser
   lifecycle under pressure and should have stayed behind a stricter smoke gate.

2. Bad smoke results were not treated as blockers. A 2/8 run and a 9/12 run
   both showed failures before the full run.

3. The code has no resume semantics. Restarting with 2 workers reprocessed a
   large slice of posts already touched by the 4-worker run.

4. Browser/context closure is counted as thousands of post failures. That is a
   systemic failure and should stop the run immediately.

5. Failure artifacts are too thin. `no articles extracted after retry` needs
   body text, URL, screenshot, HTML excerpt, login/session state, and browser
   process state to diagnose accurately.

6. Resource caps are missing. There is no max memory/renderer watchdog, no
   dynamic worker downshift, no failure-rate kill switch, and no periodic page
   recycle policy.

## Claude fix handoff

Immediate goals:

1. Revert or isolate the unstable `21cdd31` concurrency/lifecycle behavior.
   Preserve the batched extraction from `0a74814`; do not go back to
   per-element CDP calls.

2. Add true resume:
   - define a recapture campaign ID or `recapture_started_at`;
   - skip posts already successfully recaptured in that campaign;
   - keep a retry queue for failed/unavailable posts;
   - never restart from all 1550 unless explicitly requested.

3. Add a failure-rate kill switch:
   - abort if browser/context-close appears;
   - abort if failures exceed a small rolling threshold;
   - mark the run stopped/system-failed, not completed.

4. Treat `Page.goto: Target page, context or browser has been closed` as a
   run-level browser failure, not a post-level failure.

5. Add failure diagnostics:
   - screenshot on failure;
   - body text excerpt;
   - current URL;
   - page title;
   - Chrome PID count;
   - memory snapshot when available.

6. Reduce renderer pressure:
   - default laptop worker count to 1 or 2;
   - block images/video during recapture if media URLs are already visible from
     DOM attributes, or run a two-pass mode: text/stats first, media enrichment
     second;
   - recycle each page after N posts;
   - close pages explicitly and validate process count after close.

7. Separate accuracy and speed modes:
   - `--mode fast`: text/stats/links, minimal scroll, low media pressure;
   - `--mode full`: replies/media/deep scroll, lower concurrency;
   - `--mode failed-only`: retry only failed rows from a campaign.

8. Add progress accounting that reports:
   - attempted posts;
   - successful recaptures;
   - new versions;
   - skipped already done;
   - failed retryable;
   - failed terminal/unavailable;
   - browser/system aborts.

## Agent Ops and Media registration

The Activity Monitor screenshot was ingested into the Suite media lane and
synced successfully.

Media IDs:

- Source fact ID: `34666ba8e27aed6f`
- Palimpsest father ID: `item:23638d8da9475eb988e94c305c39ba1e`
- Media child row ID: `item:4f3795f1dc3f5ad8b65fbf06d1e97119`
- Row type mother ID: `reg_73553011f8eb87de6d5def9ade021f57`
- Source lane mother ID: `reg_56b711bb94164c4afb0673bf027e4d0b`
- Consumption lane mother ID: `reg_d4f72cc6a82994240141c8911d090dd1`

Stored files:

- Lossless WebP: `/Users/p/Desktop/suite/data/children/media/runtime/34666ba8e27aed6f.webp`
- Archived original PNG: `/Users/p/Desktop/suite/data/children/media/runtime/originals/screenshots/34666ba8e27aed6f.png`
- Agent Ops raw proof: `/Users/p/Desktop/suite/agent-ops/proof/2026-07-04-x-recapture-latency-heat/activity-monitor-memory-raw.png`
- Agent Ops annotated proof: `/Users/p/Desktop/suite/agent-ops/proof/2026-07-04-x-recapture-latency-heat/activity-monitor-memory-annotated.png`

Media sync result:

```text
media inserted: 1
duplicate_id_groups: 0
missing_required: 0
orphans: 0
status: ok
```
