// #516 Item 2: stacked imbalances and the CVD pane (pure helpers).
// Every cell, candle and price below is SYNTHETIC (hand-made numbers).
import assert from "node:assert/strict";
import test from "node:test";
import { cvdDivergences, cvdPoints, DEFAULT_EXTRAS, loadExtras, stackedImbalances, zoneExtent } from "../../apps/web/src/orderflow-extras.mjs";

// SYNTHETIC: price → { bid, ask } for one candle, rows of 10.
const cells = (rows) => new Map(Object.entries(rows).map(([price, [bid, ask]]) => [price, { bid, ask }]));

test("SYNTHETIC: 3 consecutive diagonal buy imbalances make one buy zone", () => {
  // ask(p) vs bid(p − 10): 120/10, 90/20, 60/15 all ≥ 3:1; row 100 is the base.
  const zones = stackedImbalances(cells({ 100: [10, 5], 110: [20, 120], 120: [15, 90], 130: [40, 60], 140: [30, 30] }), 10);
  assert.deepEqual(zones, [{ side: "buy", rows: 3, low: 110, high: 140, buy: 270, sell: 45 }]);
});

test("SYNTHETIC: the rule is diagonal, not same-row", () => {
  // Same-row ask ≥ 3 × bid on every row, but each ask is small against the bid one row below.
  const zones = stackedImbalances(cells({ 100: [90, 1], 110: [3, 10], 120: [3, 10], 130: [3, 10] }), 10);
  assert.deepEqual(zones, []);
});

test("SYNTHETIC: diagonal sell imbalances (bid vs ask one row above) and min rows", () => {
  const rows = cells({ 100: [90, 5], 110: [80, 20], 120: [70, 10], 130: [5, 15] });
  assert.deepEqual(stackedImbalances(rows, 10), [{ side: "sell", rows: 3, low: 100, high: 130, buy: 45, sell: 240 }]);
  assert.deepEqual(stackedImbalances(rows, 10, { minRows: 4 }), []);
  assert.deepEqual(stackedImbalances(rows, 10, { ratio: 4 }).length, 1);
});

test("SYNTHETIC: a gap row breaks a stack; no comparison with an untraded row", () => {
  const zones = stackedImbalances(cells({ 100: [10, 5], 110: [1, 90], 130: [1, 90], 140: [1, 90] }), 10);
  assert.deepEqual(zones, []);
});

test("SYNTHETIC: a zone runs until a later candle trades through; tested is reported", () => {
  const zone = { side: "buy", low: 110, high: 140 };
  const candles = [{ open: 0, high: 150, low: 100 }, { open: 1, high: 170, low: 145 }, { open: 2, high: 160, low: 135 }, { open: 3, high: 150, low: 105 }];
  assert.deepEqual(zoneExtent(zone, candles, 0), { end: 3, through: 3, tested: 2 });
  assert.deepEqual(zoneExtent(zone, candles.slice(0, 3), 0), { end: null, through: null, tested: 2 });
  assert.deepEqual(zoneExtent({ side: "sell", low: 110, high: 140 }, [{ open: 0, high: 150, low: 100 }, { open: 1, high: 120, low: 90 }], 0), { end: null, through: null, tested: 1 });
});

test("SYNTHETIC: CVD per candle resets at 00:00 UTC and never bridges a gap", () => {
  const day = 86_400_000;
  const candles = [day - 120_000, day - 60_000, day, day + 60_000, day + 120_000, day + 180_000].map((open) => ({ open, close: open + 59_999 }));
  const footprint = new Map([
    [candles[0].open, cells({ 100: [2, 5] })], // +3
    [candles[1].open, cells({ 100: [1, 2] })], // +1 → 4
    [candles[2].open, cells({ 100: [4, 1] })], // new UTC day: −3
    // candles[3]: no trades → gap
    [candles[4].open, cells({ 100: [0, 2] })], // restarts after the gap: +2
    [candles[5].open, cells({ 100: [1, 0] })], // 1
  ]);
  const points = cvdPoints(candles, footprint);
  assert.deepEqual(points.map(({ index, value, segment }) => [index, value, segment]), [[0, 3, 0], [1, 4, 0], [2, -3, 1], [4, 2, 2], [5, 1, 2]]);
  assert.deepEqual(cvdPoints(candles, footprint, { reset: "visible", fromIndex: 1 }).map(({ value }) => value), [1, -2, 2, 1]);
  assert.deepEqual(cvdPoints(candles, new Map()), []);
});

test("SYNTHETIC: divergence flags need two swings in one CVD segment", () => {
  const highs = [10, 11, 15, 11, 10, 11, 17, 12, 11];
  const candles = highs.map((high) => ({ high, low: high - 5 }));
  const values = [1, 2, 9, 3, 2, 3, 5, 2, 1];
  const points = values.map((value, index) => ({ index, value, segment: 0, open: index }));
  assert.deepEqual(cvdDivergences(candles, points), [{ kind: "bearish", index: 6, from: 2, open: 6 }]);
  assert.deepEqual(cvdDivergences(candles, points.map((point) => ({ ...point, segment: point.index < 5 ? 0 : 1 }))), []);
});

test("settings default off and ignore unknown stored values", () => {
  assert.deepEqual(loadExtras(null), DEFAULT_EXTRAS);
  const storage = { getItem: () => JSON.stringify({ stacked: true, minRows: 9, ratio: 4, cvd: "yes", reset: "visible" }) };
  assert.deepEqual(loadExtras(storage), { stacked: true, minRows: 3, ratio: 4, cvd: false, reset: "visible" });
});
