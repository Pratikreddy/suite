import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import test from "node:test";

const indexPath = resolve(import.meta.dirname, "../index.html");

test("the familiar Palimpsest UI is the single production implementation", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /<title>Palimpsest<\/title>/);
  assert.doesNotMatch(html, /src\/main\.js/);
  assert.match(html, /\/v2\/ui\/registry/);
});

test("unapproved legacy mutations fail closed while approved actions use v2", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /deniedLegacyPaths/);
  assert.match(html, /This legacy write is disabled/);
  for (const selector of ["#scanInbox", "#startMeeting"])
    assert.doesNotMatch(html, new RegExp(`DENIED_LEGACY_CONTROL_SELECTORS=\\[[^\\]]*${selector}`));
  assert.doesNotMatch(html, /DENIED_LEGACY_CONTROL_SELECTORS=\[[^\]]*#financeExtract/);
  assert.match(html, /\/v2\/finances\/document-jobs/);
  assert.match(html, /finances\.document\.extract/);
  assert.doesNotMatch(html, /DENIED_LEGACY_CONTROL_SELECTORS=\[[^\]]*#websPull/);
  assert.match(html, /\/v2\/website-events\/overview/);
  assert.match(html, /\/v2\/website-events\/pulls/);
  assert.match(html, /\/v2\/communications\/overview/);
  assert.match(html, /\/v2\/communications\/syncs/);
  assert.doesNotMatch(html, /deniedLegacySelectors=\[[^\]]*#xSync/);
  assert.match(html, /\/v2\/x\/source-actions/);
  assert.match(html, /\/v2\/x\/posts\?limit=100/);
  assert.match(html, /\/v2\/x\/pull-status/);
  assert.doesNotMatch(html, /id="localPull"/);
  assert.match(html, /id="aiImportStart"/);
  assert.match(html, /\/v2\/aichats\/historical-imports/);
});

test("active navigation is loaded from the enforced PostgreSQL UI registry", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /loadUiContract/);
  assert.match(html, /navigation=contract\.rows\.filter/);
  assert.match(html, /Website Events/);
});

test("Calendar Day uses exact Father rows without invented midnight times", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /\/v2\/father\/calendar-day/);
  assert.match(html, /repositories:\{icon:"⌘",label:"Repositories",tool:"",show:false/);
  assert.doesNotMatch(html, /streams:\["switchboard","agentops","notes","communications","repositories"/);
  assert.doesNotMatch(html, /st\.timelineSummaryLoaded\?exactTimelineRows\(\):st\.activities/);
  assert.match(html, /source: palimpsest father/);
  assert.match(html, /Time unknown/);
  assert.match(html, /calendar-time-note/);
  assert.match(html, /Kept on its pull date at 00:00/);
  assert.match(html, /calendarFatherRows/);
  assert.doesNotMatch(html, /row\.event_at \|\| row\.collected_at \|\| `\$\{row\.date\}T00:00:00`/);
  assert.match(html, /\.hour-chip-icon\{font-size:21px/);
  assert.match(html, /@media\(max-width:700px\)[\s\S]*\.hour-chip\{height:40px/);
  assert.match(html, /if\(a==="unknown"\) return 1/);
  assert.match(html, /\^\\d\{4\}/);
  assert.match(html, /\/v2\/father\/timeline-items/);
  assert.match(html, /rowMatchesDrillFather/);
  assert.match(html, /loadedRows\.filter\(row=>row\._media_stream===drillStream/);
  assert.match(html, /flex-basis:76px/);
});

test("Wallet reads provider-neutral model servants without Mother model IDs", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /json\("\/v2\/models"\)/);
  assert.match(html, /json\("\/v2\/models\/assignments"\)/);
  assert.match(html, /json\("\/v2\/models\/receipts"\)/);
  assert.match(html, /servant tables only/);
  assert.match(html, /Models do not have Mother, Father, or Child IDs/);
  assert.match(html, /function motherIdBadge\(modelId\)\{\s*return "";/);
  assert.match(html, /\/v2\/wallet\/openrouter/);
  assert.match(html, /\/v2\/models\/assignments/);
  assert.match(html, /function bindMinimalWallet/);
  assert.match(html, /function annotationEligibleModels/);
  assert.match(html, /function annotationCatalogueModels/);
  assert.match(html, /Visual \(VLM\)/);
  assert.match(html, /data-ann-model-picker-open/);
  assert.match(html, /data-ann-model-picker-search/);
  assert.match(html, /company-locked/);
  assert.match(html, /data-wallet-model-category/);
  assert.match(html, /data-wallet-refresh-models/);
  assert.match(html, /\/v2\/models\/refresh\/openrouter/);
  assert.match(html, /Company approval controls visibility/);
  assert.match(html, /data-ann-card-model-mode/);
  assert.match(html, /Model company/);
  assert.match(html, /data-wallet-maker/);
  assert.match(html, /\/v2\/models\/maker-approvals/);
  assert.match(html, /Approval makes matching models selectable/);
  assert.match(html, /function annotationModelMaker/);
  assert.match(html, /Image generator/);
  assert.match(html, /Audio \/ video/);
  assert.match(html, /\/v2\/annotations\/model-choices/);
  assert.match(html, /Text and VLM are separate/);
  assert.match(html, /\{id:"annotation-v1",label:"V1 · Annotation"\}/);
  assert.match(html, /\{id:"annotation-v2",label:"V2 · Dense relational"\}/);
  assert.match(html, /\{id:"annotation-v3",label:"V3 · Dense extraction"\}/);
  assert.doesNotMatch(html, /\{id:"annotation-v4"/);
  assert.doesNotMatch(html, /Suggested V3 visual models/);
  assert.doesNotMatch(html, /<strong>Annotation models<\/strong>/);
  assert.doesNotMatch(html, /data-wallet-assign/);
  assert.match(html, /function walletUsageDashboard/);
  assert.match(html, /data-wallet-usage-dashboard/);
  assert.match(html, /data-wallet-usage-range/);
  assert.match(html, /data-wallet-usage-metric/);
  assert.match(html, /data-chart-bar/);
  assert.match(html, /Top models by spend/);
  assert.match(html, /wallet\.suite_activity/);
  assert.match(html, /Live OpenRouter SDK/);
  assert.match(html, /Suite PostgreSQL receipts/);
  assert.match(html, /No fake model ranking shown/);
  assert.doesNotMatch(html, /if\(scope==="account"&&!accountReady\)\{scope="suite"/);
  assert.match(html, /OpenRouter management key/);
  assert.match(html, /save_management/);
});

test("Annotation is minimal, prompt-versioned, gated, and shows prior media", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /function annotationMinimalBoard/);
  assert.match(html, /data-ann-edit-prompt/);
  assert.match(html, /1\. System prompt/);
  assert.match(html, /2\. General prompt/);
  assert.match(html, /Save new prompt version/);
  assert.match(html, /\/v2\/annotations\/prompts/);
  assert.match(html, /Previous annotations/);
  assert.match(html, /data-ann-history-lane/);
  assert.match(html, /data-ann-version-select/);
  assert.match(html, /annViewerVersionStrip\(p,ty,shown,total,"",versionFilter\)/);
  assert.match(html, /annOpenViewer\(ty,"",st\.annLimit\|\|120,completedVersion\)/);
  assert.match(html, /ann-latest-run-note/);
  assert.match(html, /ann-latest-run/);
  assert.match(html, /annotation_is_latest_run\|\|b\.has_latest_run/);
  assert.match(html, /\.ann-minimal-card\{border:2px solid var\(--ann-accent/);
  assert.match(html, /function annHistoryTypes/);
  assert.match(html, /Proof-only means the old run is known to have happened/);
  assert.match(html, /The old timeline stays locked/);
  assert.match(html, /cannot edit or re-order earlier entries/);
  assert.match(html, /function rememberCompletedAnnotationVersion/);
  assert.match(html, /function refreshAnnotationAfterCompletion/);
  assert.match(html, /before_version_count:annVersionDone/);
  assert.match(html, /liveRun\.before_version_count/);
  assert.match(html, /campaign\.completed_items/);
  assert.match(html, /patchAnnCardsForType\(ty\)/);
  assert.match(html, /data-ann-truth-wrapper/);
  assert.match(html, /querySelector\("\[data-ann-truth-wrapper\]"\)/);
  assert.match(html, /data-annversion="\$\{esc\(meta\.slot\)\}">View/);
  assert.match(html, /\$\{esc\(versionBadge\)\} annotated/);
  assert.match(html, /\$\{esc\(versionBadge\)\} pending/);
  assert.match(html, /function annViewButtonVersion/);
  assert.match(html, /Recovered result text and honest proof-only history/);
  assert.match(html, /Not sent from this Annotation page/);
  assert.match(html, /annotation\.item_started/);
  assert.match(html, /annotation\.item_finished/);
  assert.match(html, /Safe source-packet summary/);
  assert.match(html, /const review=\(p\.rows\|\|\[\]\)\.length\?annTable/);
  assert.match(html, /function activateAnnLazyMedia/);
  assert.match(html, /\/v2\/annotations\/estimate/);
  assert.match(html, /ANNOTATION_DEFAULT_BATCH_SIZE=1/);
  assert.match(html, /This batch only:.*ceiling/);
  assert.match(html, /ann-minimal-card\.ann-card-collapsed/);
  assert.match(html, /return stage==="minimal"/);
  assert.match(html, /data-ann-card-toggle/);
  assert.match(html, /of \$\{pending\.toLocaleString\(\)\} pending/);
  assert.match(html, /data-ann-preview-dialog/);
  assert.match(html, /role="dialog" aria-modal="true"/);
  assert.match(html, /data-ann-run-all-x/);
  assert.match(html, /data-ann-send-one/);
  assert.match(html, /Review cost &amp; send all \$\{pending\.toLocaleString\(\)\} one by one/);
  assert.match(html, /Send all \$\{priced\.toLocaleString\(\)\} one by one/);
  assert.match(html, /Use the itemized receipt to price the exact X posts you want/);
  assert.match(html, /IDs locked for this quote · new pulls wait for the next run/);
  assert.match(html, /missing public repos are fetched temporarily, never executed, then removed/);
  assert.match(html, /ann-minimal-board\{[^}]*align-items:start/);
  assert.doesNotMatch(html, /Blocked without spending/);
  assert.doesNotMatch(html, /FROZEN CAMPAIGN/);
  assert.doesNotMatch(html, /frozen Father rows/);
  assert.match(html, /\/v2\/annotations\/quotes/);
  assert.match(html, /prepare_all_pending_x_quote/);
  assert.match(html, /Itemized prediction receipt/);
  assert.match(html, /historical likely/);
  assert.match(html, /conservative plan/);
  assert.match(html, /absolute ceiling/);
  assert.match(html, /data-x-quote-option="include_comments"/);
  assert.match(html, /data-x-quote-option="include_same_author_thread"/);
  assert.match(html, /data-x-quote-option="include_media"/);
  assert.match(html, /data-x-quote-option="include_repositories"/);
  assert.match(html, /packet_options:packetOptions/);
  assert.match(html, /\/v2\/annotations\/campaigns/);
  assert.match(html, /queue_all_pending_x_one_by_one/);
  assert.match(html, /target_version:targetSlot/);
  assert.doesNotMatch(html, /target_version:targetVersion,budget_usd/);
  assert.doesNotMatch(html, /showAnnSide\(ty, annSideHead\(ty,"loading","building"\)/);
  assert.match(html, /data-ann-src/);
  assert.match(html, /preload="none"/);
  assert.doesNotMatch(html, /data-ann-mode="cards"/);
  assert.ok(html.includes('/v2/jobs/${encodeURIComponent(runId)}/events'));
  assert.doesNotMatch(html, /\$\{annotationKanban\(types\)\}/);
});

test("AI Chats keeps admin detail compact and chat roles readable", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /AI Chats · imports and totals/);
  assert.match(html, /<details class="ai-tool-fold"><summary><span>Import history/);
  assert.match(html, /\/v2\/aichats\/import-status/);
  assert.doesNotMatch(html, /actionHistory\("aichat"\)/);
  assert.match(html, /if\(st\.page==="tools"\)\{[\s\S]*?normalizeTool\(st\.tool\)==="aichat"/);
  assert.match(html, /btn\.disabled=state==="running";btn\.textContent=state==="running"\?"Pulling\.\.\.":"Local pull"/);
  assert.match(html, /st\.tool==="aichat"\?Promise\.resolve\(st\.toolsRegistry\|\|\{children:\[\],tools:\[\]\}\):toolsRegistry\(\)/);
  assert.match(html, /<details class="ai-compact-details"><summary>Chat details/);
  assert.match(html, /return \[who,humanDate\(m\.event_at\),lane\]/);
  assert.match(html, /\.chat-bubble\.user\.model-colored/);
  assert.match(html, /data-thread-expand/);
  assert.match(html, /id\.startsWith\("msg_"\)/);
  assert.match(html, /The following is the Codex agent history/);
  assert.match(html, /view=\$\{encodeURIComponent\(view\)\}/);
  assert.match(html, /min-height:780px/);
  assert.match(html, /height:112px;min-height:112px/);
});

test("Meetings uses Father reads and Kafka-queued source actions", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /json\("\/v2\/meetings\?limit=200"\)/);
  assert.match(html, /jsonTimeout\(`\/v2\/meetings\/\$\{encodeURIComponent\(id\)\}`/);
  assert.match(html, /v2Post\("\/v2\/meetings\/source-actions"/);
  assert.match(html, /json\(`\/v2\/jobs\?limit=\$\{ACTION_HISTORY_LIMIT\}`\)/);
  assert.doesNotMatch(html, /\/api\/palimpsest\/actions\?limit=/);
  assert.match(html, /action_source:"postgresql_suite_jobs"/);
  assert.match(html, /class="[^"]*meeting-source-actions[^"]*"/);
  assert.match(html, /<summary>Pull meeting<\/summary>/);
  assert.ok(html.indexOf("${meetingTranscriptionModePanel()}") > html.indexOf("<summary>Pull meeting</summary>"));
  assert.match(html, />Scan Desktop<\/button>/);
  assert.match(html, /id="meetingPath" placeholder="Paste a Desktop recording path"/);
  assert.match(html, /id="startMeeting">Run<\/button>/);
  assert.match(html, /document\.querySelector\("\[data-meeting-transcript-mode\]\.primary"\)/);
  assert.match(html, /transcription_mode:selectedMode/);
  assert.doesNotMatch(html, /localStorage\.getItem\("suite\.meetingTranscriptMode"\)/);
  assert.match(html, />Speaker Chat<\/button>/);
  assert.match(html, /Enhance this local meeting with paid model/);
  assert.match(html, /Add paid speaker split/);
  assert.match(html, /No speaker split exists for this transcript/);
  assert.ok(html.indexOf("${meetingEnhancementControls(d)}") > html.indexOf("<strong>Artifacts</strong>"));
  assert.doesNotMatch(html, /runActionNow\("\/api\/palimpsest\/actions\/meeting/);
});

test("Tools boot and settled jobs never require the old 8790 fast-home bridge", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /if\(st\.page==="tools"\)\{[\s\S]*?return;[\s\S]*?\}\s*loadFastHome\(\)/);
  assert.doesNotMatch(html, /if\(!families\.size \|\| families\.has\(currentTool\)\)\{\s*await loadFastHome/);
  assert.match(html, /const payload=await json\("\/v2\/tools"\)/);
  assert.doesNotMatch(html, /json\("\/api\/tools"\)/);
  assert.match(html, /json\("\/v2\/wallet\/openrouter"\)/);
});

test("Calendar, Wiki, and shared navigation read the same-origin Father spine", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /json\("\/v2\/health\/status"\)/);
  assert.match(html, /json\("\/v2\/father\/browse\?limit=1"\)/);
  assert.match(html, /`\/v2\/father\/timeline-items\?\$\{q\}`/);
  assert.doesNotMatch(html, /\/api\/palimpsest\/fast-home/);
  assert.doesNotMatch(html, /\/api\/palimpsest\/streams/);
  assert.doesNotMatch(html, /\/api\/palimpsest\/activities/);
  assert.doesNotMatch(html, /\/api\/palimpsest\/source-refs/);
  assert.doesNotMatch(html, /json\("\/api\/health"\)/);
});

test("all v2 mutations renew an expired local browser session once", async () => {
  const html = await readFile(indexPath, "utf8");
  const start = html.indexOf("async function v2Post");
  const end = html.indexOf("const DENIED_LEGACY_CONTROL_SELECTORS", start);
  const helper = html.slice(start, end);
  assert.match(helper, /if\(response\.status===401\)/);
  assert.match(helper, /fetch\(`\$\{location\.origin\}\/`,\{credentials:"same-origin",cache:"no-store"\}\)/);
});

test("X keeps the familiar viewer while using v2 queue, Father reads, and safe media", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /\/v2\/x\/posts\?limit=100/);
  assert.match(html, /\/v2\/x\/source-actions/);
  assert.match(html, /\/v2\/x\/pull-status/);
  assert.match(html, /media_refs:row\.media_refs\|\|\[\]/);
  assert.match(html, /xPullHistory/);
  assert.match(html, /function xPullHistory\(rows\)\{[\s\S]*?_lastActionFilter="x"/);
  assert.doesNotMatch(html, /deniedLegacySelectors=\[[^\]]*#xSync/);
});

test("X renews an expired local UI session once before failing a pull", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /async function xV2Post/);
  assert.match(html, /if\(response\.status===401\)/);
  assert.match(html, /fetch\(`\$\{location\.origin\}\/`,\{credentials:"same-origin",cache:"no-store"\}\)/);
  assert.match(html, /await xV2Post\("\/v2\/x\/source-actions"/);
});

test("remaining Tool reads use bounded v2 routes", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /\/v2\/tool-pages\/\$\{encodeURIComponent\(t\)\}/);
  assert.match(html, /\/v2\/agentops\/entries\?/);
  assert.match(html, /source: child table\/internal/);
  assert.doesNotMatch(html, /json\(`\/api\/data\/table\?table=\$\{encodeURIComponent\(cfg\.tool\)/);
});

test("Suite architecture reads Mother and PostgreSQL only through v2", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /\/v2\/suite\/overview/);
  assert.match(html, /\/v2\/suite\/tables\/\$\{encodeURIComponent\(name\)\}/);
  assert.match(html, /t\.name==="palimpsest"\|\|\/\(father\|parent\)\/i/);
  assert.match(html, /no Father links · cleanliness failure/);
  assert.doesNotMatch(html, /\/api\//);
  assert.doesNotMatch(html, /:8790/);
});

test("Whis opens at the newest message while AI Chats keeps its own reading order", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /const feed=document\.querySelector\("\.comm-feed"\)/);
  assert.match(html, /feed\.scrollTop=feed\.scrollHeight/);
  assert.match(html, /sort\(\(a,b\)=>String\(a\.at\)\.localeCompare\(String\(b\.at\)\)\)/);
  assert.match(html, /lane==="whis"[\s\S]*?return "communications"/);
  assert.match(html, /if\(actionState\(a\)===\"done\"\) return \"done\"/);
  assert.match(html, /@media\(max-width:1000px\)\{\.comm-head\{grid-template-columns:minmax\(0,1fr\)/);
});

test("Agent Ops exposes handoffs and research without a pull concept", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /agentOpsFilter:"all"/);
  assert.match(html, /data-agentops-filter/);
  assert.match(html, /Handoffs \$\{handoffCount\}/);
  assert.match(html, /r\.tags\.includes\("handoff"\)/);
  assert.match(html, /startsWith\("handoff"\)/);
  assert.match(html, /<span class="pill green">handoff<\/span>/);
  assert.match(html, /Research \$\{researchCount\}/);
  assert.match(html, /entry_type\|\|""\)==="research"/);
  assert.match(html, /"verified"/);
  assert.match(html, /"needs follow-up"/);
  assert.doesNotMatch(html, /Agent Ops Sync/);
});

test("Website Events separates private visitor analytics into clear dashboard sections", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /private local view · full IP when available/);
  assert.match(html, /websBreakdownCard\("Locations"/);
  assert.match(html, /websBreakdownCard\("Devices"/);
  assert.match(html, /websBreakdownCard\("Traffic sources"/);
  assert.match(html, /websBreakdownCard\("Campaigns"/);
  assert.match(html, /row\.ip_address\|\|"Not collected"/);
  assert.match(html, /\/v2\/jobs\?job_type=website_events\.pull&limit=20/);
  assert.match(html, /function websPullHistory/);
  assert.match(html, /PostgreSQL\/Kafka jobs/);
  assert.match(html, /id="websPullStatus"/);
  assert.match(html, /else if\(wasActive\) st\.websJobPollTimer=setTimeout/);
  assert.doesNotMatch(html, /alert\(`Website Events pull queued/);
});

test("RAG reads Father and restored vectors without the legacy server", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /json\("\/v2\/rag\/status"\)/);
  assert.match(html, /json\("\/v2\/rag\/sources\?limit=300"\)/);
  assert.match(html, /fetch\(`\$\{location\.origin\}\/v2\/rag\/search`/);
  assert.doesNotMatch(html, /\/api\/rag\//);
  assert.match(html, /Indexing stays disabled until its Kafka job route is approved/);
});
