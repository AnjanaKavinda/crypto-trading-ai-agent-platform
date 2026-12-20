// #516 Auto Fibonacci + Wyckoff hints (owner-answer:fib-wyckoff-design).
// Every candle below is a SYNTHETIC fixture (round numbers shaped like a
// textbook accumulation range), not a market observation.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { lastSwingLeg, swingLiquidity, swingPoints, wyckoffEvents } from "../../apps/web/src/indicator-studies.mjs";
import { INDICATOR_ROWS, rowsForSet, studySettings } from "../../apps/web/src/indicator-catalog.mjs";
import { fibLevels, FIB_RATIOS } from "../../apps/web/src/chart-drawings.mjs";
import { browserStudy } from "../../apps/web/src/study-series.mjs";
import { DEFAULT_VISIBILITY, loadPreferences, shownIndicators } from "../../apps/web/src/workspace-state.mjs";

const HOUR = 3600_000;
const START = Date.parse("2026-01-05T00:00:00Z");

// SYNTHETIC: closes, each candle opening at the previous close. Wicks are
// asymmetric (0.3 on the close side, 0.1 on the open side) so turning candles
// are strict swings. `overrides[index]` sets high / low / volume (default 100).
function synthetic(closes, overrides = {}) {
  return closes.map((close, index) => {
    const open = index === 0 ? close : closes[index - 1];
    const up = close >= open;
    const values = {
      open, close,
      high: Math.max(open, close) + (up ? 0.3 : 0.1),
      low: Math.min(open, close) - (up ? 0.1 : 0.3),
      volume: 100,
      ...overrides[index],
    };
    return {
      source: { open_time: new Date(START + index * HOUR).toISOString(), close_time: new Date(START + (index + 1) * HOUR - 1).toISOString() },
      values: Object.fromEntries(Object.entries(values).map(([key, numeric]) => [key, { numeric, exact: String(numeric) }])),
    };
  });
}

// SYNTHETIC accumulation: decline, SC (25), AR (30), ST (36), Spring (47), SOS (52), LPS (57).
const CLOSES = [
  ...Array.from({ length: 25 }, (_, index) => 130 - index), // 0–24: 130 … 106
  102, 104, 107, 110, 112, 113, 111, 109, 107, 105, 103, 101.5, // 25–36
  103, 105, 107, 109, 110, 108, 106, 104, 102, 100.5, 100, // 37–47
  103, 106, 109, 112, 115, 117, 118, 116, 114, 112.5, 114, 116, 118, 119, // 48–61
];
const OVERRIDES = { 25: { low: 99, volume: 180 }, 36: { volume: 150 }, 47: { low: 97.5, volume: 120 }, 52: { volume: 300 }, 57: { volume: 90 } };
const ACCUMULATION = synthetic(CLOSES, OVERRIDES);
// The mirror image (price → 200 − price) is a SYNTHETIC distribution range.
const DISTRIBUTION = ACCUMULATION.map(({ source, values }) => ({ source, values: {
  open: { numeric: 200 - values.open.numeric }, close: { numeric: 200 - values.close.numeric },
  high: { numeric: 200 - values.low.numeric }, low: { numeric: 200 - values.high.numeric }, volume: values.volume,
} }));

test("Auto Fibonacci: the latest confirmed swing from the SMC swing rule, the manual tool's ratios, zone and extensions", () => {
  const leg = lastSwingLeg(ACCUMULATION, 2);
  assert.equal(leg.direction, "down");
  assert.deepEqual([leg.start.index, leg.start.price, leg.end.index, Number(leg.end.price.toFixed(6))], [54, 118.3, 57, 112.2]);
  // Same swing rule as "SMC: swing liquidity" (no new swing logic).
  const liquidity = swingLiquidity(ACCUMULATION, 2);
  for (const point of [leg.start, leg.end]) assert.ok(liquidity.some((level) => level.index === point.index && level.price === point.price));
  assert.deepEqual(swingPoints(ACCUMULATION, 2).at(-1), leg.end);

  const plain = browserStudy("auto-fib", ACCUMULATION, {}, 3600);
  const levels = plain.shapes.filter((shape) => shape.kind === "level");
  assert.deepEqual(levels.map((shape) => shape.label), ["0.0%", "23.6%", "38.2%", "50.0%", "61.8%", "78.6%", "100.0%"]);
  assert.deepEqual(levels.map((shape) => shape.price), fibLevels(leg.start.price, leg.end.price).map((level) => level.price));
  assert.equal(levels.length, FIB_RATIOS.length);
  assert.ok(levels.every((shape) => shape.from === ACCUMULATION[54].source.close_time && shape.to === ACCUMULATION.at(-1).source.close_time));
  const zone = plain.shapes.find((shape) => shape.className === "auto-fib-zone");
  const at = (ratio) => leg.end.price + (leg.start.price - leg.end.price) * ratio;
  assert.deepEqual([zone.kind, zone.bottom, zone.top, zone.label], ["box", at(0.618), at(0.65), "61.8–65% zone"]);
  assert.equal(plain.legend((value) => value.toFixed(1)), "last swing 118.3 → 112.2");

  const options = browserStudy("auto-fib", ACCUMULATION, { zone: "off", extensions: "on" }, 3600).shapes;
  assert.equal(options.some((shape) => shape.className === "auto-fib-zone"), false, "zone setting off");
  assert.deepEqual(options.slice(-2).map((shape) => [shape.label, shape.price]), [["127.2%", at(1.272)], ["161.8%", at(1.618)]]);
  assert.equal(browserStudy("auto-fib", ACCUMULATION.slice(0, 20), {}, 3600).shapes.length, 0, "a straight decline has no swing: nothing drawn");
});

test("Wyckoff hints: documented range + volume rules give SC, AR, ST, Spring, SOS, LPS and phases A–E", () => {
  const found = wyckoffEvents(ACCUMULATION);
  assert.equal(found.side, "accumulation");
  assert.deepEqual(found.events.map(({ code, index, at }) => [code, index, at]),
    [["SC", 25, "low"], ["AR", 30, "high"], ["ST", 36, "low"], ["Spring", 47, "low"], ["SOS", 52, "high"], ["LPS", 57, "low"]]);
  assert.deepEqual(found.range, { from: 25, to: 52, top: 113.3, bottom: 99 });
  assert.deepEqual(found.phases.map(({ phase, index }) => [phase, index]), [["A", 25], ["B", 36], ["C", 47], ["D", 52], ["E", 57]]);
  for (const event of found.events) assert.ok(event.rule.length > 40, `${event.code} carries its rule`);

  const study = browserStudy("wyckoff", ACCUMULATION, {}, 3600);
  const tags = study.shapes.filter((shape) => shape.kind === "tag");
  assert.deepEqual(tags.map((shape) => shape.label), ["SC", "AR", "ST", "Spring", "SOS", "LPS"]);
  // Each tooltip: the rule, the candle it came from, and "hint — not validated".
  assert.match(tags[0].title, /^SC — Selling climax: .*1\.5× the average.*\nCandle: 2026-01-06 01:00 UTC\nHint — not validated\.$/s);
  assert.ok(tags.every((shape) => /\nCandle: \d{4}-\d\d-\d\d \d\d:\d\d UTC\nHint — not validated\.$/.test(shape.title)));
  const box = study.shapes.find((shape) => shape.className === "wyckoff-range");
  assert.deepEqual([box.kind, box.label, box.top, box.bottom], ["box", "Trading range (possible accumulation)", 113.3, 99]);
  assert.deepEqual(study.shapes.filter((shape) => shape.kind === "phase").map((shape) => shape.label), ["phase A", "phase B", "phase C", "phase D", "phase E"]);
  assert.equal(browserStudy("wyckoff", ACCUMULATION, { phases: "off" }, 3600).shapes.some((shape) => shape.kind === "phase"), false, "show phases off");

  // Sensitivity: the SC volume is 1.8× its average — enough at normal/high, not at low (2×).
  assert.equal(wyckoffEvents(ACCUMULATION, { sensitivity: "low" }), null);
  assert.equal(wyckoffEvents(ACCUMULATION, { sensitivity: "high" }).events[0].code, "SC");
  // Rules only use closed history up to each event: cutting the series before the SOS keeps the earlier labels.
  assert.deepEqual(wyckoffEvents(ACCUMULATION.slice(0, 51)).events.map(({ code }) => code), ["SC", "AR", "ST", "Spring"]);
  // No volume → no climax can qualify → no hints (never a guess).
  const noVolume = ACCUMULATION.map(({ source, values }) => ({ source, values: { ...values, volume: undefined } }));
  assert.equal(wyckoffEvents(noVolume), null);
});

test("Wyckoff hints: distribution is the exact mirror (BC, AR, ST, UTAD, SOW, LPSY)", () => {
  const found = wyckoffEvents(DISTRIBUTION);
  assert.equal(found.side, "distribution");
  assert.deepEqual(found.events.map(({ code, index, at }) => [code, index, at]),
    [["BC", 25, "high"], ["AR", 30, "low"], ["ST", 36, "high"], ["UTAD", 47, "high"], ["SOW", 52, "low"], ["LPSY", 57, "high"]]);
  assert.equal(found.range.top, 200 - 99);
  assert.equal(Number(found.range.bottom.toFixed(6)), Number((200 - 113.3).toFixed(6)));
  assert.match(found.events[0].rule, /^Buying climax/);
  assert.match(found.events[1].rule, /^Automatic reaction/);
});

test("catalog: two new Price action rows, off by default, existing rows and the Beginner set unchanged", () => {
  const fib = INDICATOR_ROWS.find((row) => row.id === "auto-fib");
  const wyckoff = INDICATOR_ROWS.find((row) => row.id === "wyckoff");
  for (const row of [fib, wyckoff]) assert.deepEqual([row.category, row.kind, row.placement, row.sets], ["Price action", "browser", "overlay", ["pro"]]);
  assert.equal(wyckoff.name, "Wyckoff events (hints)");
  assert.deepEqual(wyckoff.legend.map(([code]) => code), ["SC / BC", "AR", "ST", "Spring / UTAD", "SOS / SOW", "LPS / LPSY", "Phases A–E"]);
  const ids = INDICATOR_ROWS.map((row) => row.id);
  assert.deepEqual(ids.slice(ids.indexOf("smc-liquidity"), ids.indexOf("smc-liquidity") + 3), ["smc-liquidity", "auto-fib", "wyckoff"]);
  assert.equal(rowsForSet("beginner").some((row) => ["auto-fib", "wyckoff"].includes(row.id)), false);
  assert.deepEqual(studySettings("auto-fib", {}), { width: 2, zone: "on", extensions: "off", swing: "Recent" });
  assert.deepEqual(studySettings("wyckoff", {}), { sensitivity: "normal", phases: "on" });
  for (const list of [DEFAULT_VISIBILITY, shownIndicators(loadPreferences({ getItem: () => null }))]) {
    assert.equal(list.includes("auto-fib") || list.includes("wyckoff"), false, "off by default");
  }
});

test("hints only: signal strength, practice signals and decision records never read Auto Fib or Wyckoff", () => {
  for (const file of ["signals-panel.mjs", "signals-view.mjs", "signal-board.mjs", "signal-box.mjs", "practice-signals.mjs", "practice-signals-panel.mjs",
    "decision-journal.mjs", "today.mjs", "forward-verdicts.mjs", "plain-reading.mjs"]) {
    const source = readFileSync(new URL(`../../apps/web/src/${file}`, import.meta.url), "utf8");
    assert.doesNotMatch(source, /wyckoff|auto-fib|lastSwingLeg/i, file);
  }
});
