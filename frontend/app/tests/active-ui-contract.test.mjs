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

test("legacy mutations fail closed in the active UI", async () => {
  const html = await readFile(indexPath, "utf8");
  assert.match(html, /deniedLegacyPaths/);
  assert.match(html, /This legacy write is disabled/);
  for (const selector of ["#localPull", "#xSync", "#websPull", "#financeExtract", "#startMeeting"])
    assert.match(html, new RegExp(selector.replace("#", "#")));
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
});
