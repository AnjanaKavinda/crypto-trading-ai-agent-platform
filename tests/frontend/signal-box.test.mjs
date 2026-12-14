// Signal position boxes (#516): the view of GET /api/signals/{id}/position.
// The bodies in signal-position-fixture.json are SYNTHETIC: produced by the
// #733 backend code from synthetic candles, signals, outcomes and report.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { readSignalPosition } from "../../apps/web/src/signals-api.mjs";
import { boxOnChart, chartHint, pillText, positionRows, positionView } from "../../apps/web/src/signal-box.mjs";

const FIXTURE = JSON.parse(readFileSync(new URL("./signal-position-fixture.json", import.meta.url), "utf8"));
const view = (name) => positionView(FIXTURE[name].position, FIXTURE[name].signal.signal_id);
const rows = (name) => Object.fromEntries(positionRows(view(name)));

test("open long with a stop: served fill, stop, 1R/2R as references and the live rule-exit level", () => {
  const open = view("openStop");
  assert.equal(open.error, null);
  assert.equal(open.status, "OPEN");
  assert.equal(open.entry.fill, "90.0450");
  assert.equal(open.entry.stop, "84.61642857142857142857142857");
  assert.deepEqual(open.entry.rLevels.map((level) => level.name), ["1R", "2R"]);
  assert.equal(open.entry.rLabel, "reference, not a target");
  assert.equal(open.open.exitLevel, "98.15");
  assert.equal(pillText(open), "Open · +2.07% now · 3 bars held");
  const listed = rows("openStop");
  assert.match(listed["P/L now"], /funding not included/);
  assert.equal(listed.Target, "None: the strategy defines no target");
  assert.match(listed["Exit rule"], /middle Bollinger band/);
  assert.equal(open.expectations.available, true);
  const tested = Object.fromEntries(open.expectations.rows);
  assert.equal(tested["Win rate"], "35.00%");
  assert.equal(tested["Average loss"], "-3.00%");
  assert.match(tested.Expectancy, /^\+1\.20% per trade \(mean net return per trade at 1x, after costs\)$/);
  assert.match(open.expectations.label, /history, not a forecast/);
});

test("no stop: no stop, no R levels; a two-average exit is not a price level and shows the indicators now", () => {
  const open = view("openStopless");
  assert.equal(open.entry.stopless, true);
  assert.equal(open.entry.stop, null);
  assert.deepEqual(open.entry.rLevels, []);
  const listed = rows("openStopless");
  assert.equal(listed.Stop, "No stop: exit by rule");
  assert.match(listed["Rule-exit level now"], /^not a price level — now EMA20 100\.86.* · EMA50 100\.37/);
  assert.equal(open.expectations.available, false);
  assert.equal(open.expectations.text, "UNAVAILABLE — NO_RECORDED_REPORT");
});

test("closed from C-111: stopped and exited by rule; the trailed stop on an open trailing position", () => {
  assert.equal(pillText(view("closedStop")), "Closed · stopped -6.26% net · 1 bar held");
  assert.match(rows("closedStop").Outcome, /^stopped \(STOP\) — from C-111$/);
  assert.match(pillText(view("closedRule")), /^Closed · exited by rule \+/);
  assert.equal(view("openTrailing").open.trailing, "108.9942345716920670808931653");
  assert.match(rows("openTrailing")["Trailed stop now"], /never lowered/);
});

test("awaiting entry and UNAVAILABLE draw nothing and say why", () => {
  for (const [name, text] of [
    ["awaiting", /^AWAITING_ENTRY — /],
    ["unstoredExit", /^UNAVAILABLE — EXITED_OUTCOME_NOT_STORED \(The rule has exited/],
    ["short", /^UNAVAILABLE — NO_SHORT_ENTRIES_IN_ENGINE$/],
  ]) {
    const item = view(name);
    assert.match(rows(name).Position, text, name);
    assert.equal(chartHint(item), "Nothing is drawn on the chart for this signal.");
  }
  assert.equal(boxOnChart(view("short"), { market: "usdm", symbol: "XAUUSDT", timeframe: "1d" }), false);
  // UNAVAILABLE with a served entry (the rule exited, C-111 not stored yet) still draws nothing.
  assert.ok(view("unstoredExit").entry);
  for (const name of ["unstoredExit", "awaiting"]) assert.equal(boxOnChart(view(name), { market: "spot", symbol: "BTCUSDT", timeframe: "1d" }), false, name);
});

test("the box belongs to the signal's own market, symbol and timeframe; a mismatched body is refused", () => {
  const open = view("openStop");
  assert.equal(boxOnChart(open, { market: "spot", symbol: "BTCUSDT", timeframe: "1d" }), true);
  assert.equal(boxOnChart(open, { market: "spot", symbol: "BTCUSDT", timeframe: "4h" }), false);
  assert.equal(boxOnChart(open, { market: "usdm", symbol: "BTCUSDT", timeframe: "1d" }), false);
  assert.match(positionView(FIXTURE.openStop.position, "00000000-0000-4000-8000-000000000000").error, /not in the expected form/);
});

test("an API without the position route says so; a missing signal keeps its own reason", async () => {
  const id = FIXTURE.openStop.signal.signal_id;
  const reply = (status, body) => async () => ({ ok: status === 200, status, json: async () => body });
  await assert.rejects(readSignalPosition(reply(404, { detail: "Not Found" }), id), /does not serve the signal position view yet .*\[HTTP 404\]$/);
  await assert.rejects(readSignalPosition(reply(421, { code: "LOCAL_HOST_REQUIRED" }), id), /does not serve the signal position view yet .*\[LOCAL_HOST_REQUIRED\]$/);
  await assert.rejects(readSignalPosition(reply(404, { code: "SIGNAL_NOT_FOUND" }), id), /No signal is recorded with this id\. \[SIGNAL_NOT_FOUND\]/);
  assert.equal((await readSignalPosition(reply(200, FIXTURE.openStop.position), id)).position.status, "OPEN");
});
