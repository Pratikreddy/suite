import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import test from "node:test";

const indexPath = resolve(import.meta.dirname, "../index.html");

function functionSource(html, name, nextName) {
  const start = html.indexOf(`function ${name}(`);
  const end = html.indexOf(`function ${nextName}(`, start + 1);
  assert.notEqual(start, -1, `${name} must exist`);
  assert.notEqual(end, -1, `${nextName} must follow ${name}`);
  return html.slice(start, end);
}

test("opening On This Day starts its exact Father load", async () => {
  const html = await readFile(indexPath, "utf8");
  const navigation = functionSource(html, "bindNavigation", "loadUiContract");

  assert.match(navigation, /if\(st\.page==="today"\) reloadTodayScope\(\)/);
  assert.doesNotMatch(navigation, /rememberPage\(st\.page\);\s*render\(\)/);

  const reload = functionSource(html, "reloadTodayScope", "loadRefs");
  assert.match(reload, /render\(\);/);
  assert.match(reload, /loadScopeActivities\(\)/);
  assert.match(reload, /if\(st\.page==="today"\) render\(\)/);
});

test("Calendar Month uses exact selected-day timestamps for its hour rows", async () => {
  const html = await readFile(indexPath, "utf8");
  const loader = functionSource(html, "loadCalendarDay", "startCalendarDayRefresh");
  assert.match(loader, /\["Day","Month"\]\.includes\(st\.grain\)/);
  assert.match(loader, /requestContext/);

  const calendar = functionSource(html, "renderCalendar", "renderCalendarMonthDay");
  assert.match(calendar, /selectCalendarMonthDay\(b\.dataset\.date\)/);
  assert.match(calendar, /renderCalendarMonthDay\(selected\)/);
  assert.doesNotMatch(calendar, /rows\.filter\(r=>r\.date===b\.dataset\.date\)/);

  const monthDay = functionSource(html, "renderCalendarMonthDay", "selectCalendarMonthDay");
  assert.match(monthDay, /hourBreakdown\(calendarFatherRows\(\),date\)/);
  assert.doesNotMatch(monthDay, /exactTimelineRows/);
});

test("top-level Wiki and Calendar loads skip the unused bulk item request", async () => {
  const html = await readFile(indexPath, "utf8");
  const scopeLoad = functionSource(html, "loadScopeActivities", "resetCalendarDay");

  assert.match(scopeLoad, /loadExactTimelineSummary\(\)/);
  assert.match(scopeLoad, /loadCalendarDay\(\)/);
  assert.doesNotMatch(scopeLoad, /loadActivities/);
  assert.doesNotMatch(html, /function scopeActivityQuery\(/);

  // Exact item rows remain available on demand when a user opens a drill card.
  assert.match(html, /\/v2\/father\/timeline-items\?\$\{params\}/);
});
