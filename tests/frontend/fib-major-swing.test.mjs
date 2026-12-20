// #516 owner-answer:auto-fib-major-swing: Auto Fibonacci "Swing" = Recent (default,
// unchanged) / Major (the latest swing, same rule, of at least 5 × ATR(14)).
// Every candle below is a SYNTHETIC fixture (round numbers), not a market observation.
import assert from "node:assert/strict";
import test from "node:test";
import { atr, lastSwingLeg, majorSwingLeg, MAJOR_SWING_ATR, swingPoints } from "../../apps/web/src/indicator-studies.mjs";
import { STUDY_PARAMS, studySettings } from "../../apps/web/src/indicator-catalog.mjs";
import { browserStudy } from "../../apps/web/src/study-series.mjs";

const HOUR = 3600_000;
const START = Date.parse("2026-01-05T00:00:00Z");
// SYNTHETIC: each candle opens at the previous close; wicks 0.3 on the close side, 0.1 on the open side.
const synthetic = (closes) => closes.map((close, index) => {
  const open = index === 0 ? close : closes[index - 1];
  const up = close >= open;
  const values = { open, close, high: Math.max(open, close) + (up ? 0.3 : 0.1), low: Math.min(open, close) - (up ? 0.1 : 0.3), volume: 100 };
  return {
    source: { open_time: new Date(START + index * HOUR).toISOString(), close_time: new Date(START + (index + 1) * HOUR - 1).toISOString() },
    values: Object.fromEntries(Object.entries(values).map(([key, numeric]) => [key, { numeric, exact: String(numeric) }])),
  };
});
// SYNTHETIC: a big rise 100 → 130 (steps of 1.5), a pullback, then small 2-point swings to the end.
const CLOSES = [
  ...Array.from({ length: 20 }, () => 100),
  ...Array.from({ length: 21 }, (_, i) => 100 + i * 1.5), // 20–40: 100 … 130
  128, 126, 124, 122, 121, // 41–45
  ...Array.from({ length: 6 }, (_, i) => [123, 124, 123, 122, 121, 122][i]), // 46–51
  ...Array.from({ length: 12 }, (_, i) => [123, 124, 123, 122, 123, 124, 123, 122, 121, 122, 123, 122][i]), // 52–63
];
const CANDLES = synthetic(CLOSES);

test("Major: the latest leg of at least 5 × ATR(14) by the same swing rule; Recent stays the latest leg", () => {
  assert.equal(MAJOR_SWING_ATR, 5);
  const recent = lastSwingLeg(CANDLES, 2);
  const major = majorSwingLeg(CANDLES, 2);
  const range = atr(CANDLES, 14);
  const size = (leg) => Math.abs(leg.end.price - leg.start.price);
  assert.ok(size(recent) < MAJOR_SWING_ATR * range[recent.end.index], "the recent leg is small");
  assert.ok(size(major) >= MAJOR_SWING_ATR * range[major.end.index], "the major leg is at least 5 × ATR(14) at its end");
  // SYNTHETIC: the latest big leg is the pullback from the top of the rise (130.3 → 120.7), not the small 124.3 → 120.7 swing.
  assert.deepEqual([major.direction, major.start.index, major.start.price, major.end.index, major.end.price], ["down", 40, 130.3, 45, 120.7]);
  assert.deepEqual([recent.start.index, recent.start.price, recent.end.index, recent.end.price], [57, 124.3, 60, 120.7]);
  assert.ok(size(major) > 2.5 * size(recent), `clearly larger (${size(major)} vs ${size(recent)})`);
  // Both ends are confirmed swings of the same swingPoints rule.
  const swings = swingPoints(CANDLES, 2);
  for (const point of [major.start, major.end]) assert.ok(swings.some((s) => s.index === point.index && s.price === point.price));
  // No leg that big on screen: null, never the recent leg.
  assert.equal(majorSwingLeg(CANDLES.slice(44), 2), null);
});

test("study: Recent is the default and its output is unchanged; Major draws the major leg and the legend names it", () => {
  assert.deepEqual(STUDY_PARAMS["auto-fib"].at(-1).options, ["Recent", "Major"]);
  assert.match(STUDY_PARAMS["auto-fib"].at(-1).hint, /at least 5 × ATR\(14\)/);
  assert.equal(studySettings("auto-fib", {}).swing, "Recent");
  const plain = browserStudy("auto-fib", CANDLES, {}, 3600);
  const recent = browserStudy("auto-fib", CANDLES, { swing: "Recent" }, 3600);
  assert.deepEqual(recent.shapes, plain.shapes);
  const format = (value) => value.toFixed(1);
  assert.equal(recent.legend(format), plain.legend(format));
  assert.match(recent.legend(format), /^last swing /);
  const major = browserStudy("auto-fib", CANDLES, { swing: "Major" }, 3600);
  const leg = majorSwingLeg(CANDLES, 2);
  assert.equal(major.legend(format), `major swing ${format(leg.start.price)} → ${format(leg.end.price)}`);
  const levels = major.shapes.filter((shape) => shape.kind === "level");
  assert.equal(levels.length, 7);
  assert.deepEqual([levels[0].price, levels.at(-1).price], [leg.end.price, leg.start.price]);
  assert.equal(levels[0].from, CANDLES[leg.start.index].source.close_time);
  const none = browserStudy("auto-fib", CANDLES.slice(44), { swing: "Major" }, 3600);
  assert.deepEqual([none.shapes.length, none.legend(format)], [0, "no major swing (≥ 5 × ATR 14) on screen yet"]);
});
