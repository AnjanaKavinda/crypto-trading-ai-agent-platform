// #598 data transforms for the Lightweight Charts engine. All candles, book
// columns and trades below are SYNTHETIC test data, not market observations.
import assert from "node:assert/strict";
import test from "node:test";
import {
  barData, currentLevels, footprintCandle, heatmapBuckets, histogramData, lineData, tradeBubbles, tradeSeconds, volumeData,
} from "../../apps/web/src/chart-series.mjs";
import { heatColor, lastPriceSeconds } from "../../apps/web/src/bookmap-panel.mjs";
import { browserStudy } from "../../apps/web/src/study-series.mjs";

const H = 3_600_000;
const T0 = Date.UTC(2026, 0, 5); // Monday 00:00 UTC
const candles = (rows, step = H) => rows.map(([open, high, low, close, volume = 1], index) => ({
  source: { open_time: new Date(T0 + index * step).toISOString(), close_time: new Date(T0 + (index + 1) * step).toISOString() },
  values: Object.fromEntries(Object.entries({ open, high, low, close, volume }).map(([key, numeric]) => [key, { numeric, exact: String(numeric), unit: key === "volume" ? "BTC" : "USDT" }])),
}));

test("bars: candle open times in seconds; live bars are translucent; line styles use the close", () => {
  const series = candles([[10, 12, 9, 11], [11, 13, 10, 10]]);
  const bars = barData(series, { liveStart: 1 });
  assert.deepEqual(bars[0], { time: T0 / 1000, open: 10, high: 12, low: 9, close: 11 });
  assert.match(bars[1].color, /rgba\(239,68,68/);
  assert.deepEqual(barData(series, { style: "line" })[1], { time: T0 / 1000 + 3600, value: 10 });
  assert.deepEqual(volumeData(series).map((bar) => bar.value), [1, 1]);
});

test("indicator series: one aligned point per candle, whitespace in gaps, segment breaks hidden", () => {
  const series = candles([[1, 1, 1, 1], [1, 1, 1, 1], [1, 1, 1, 1], [1, 1, 1, 1]]);
  const end = (index) => series[index].source.close_time;
  const points = [{ candleEnd: end(1), value: "5", segment: 1 }, { candleEnd: end(2), value: "6", segment: 2 }, { candleEnd: end(3), value: "7", segment: 2 }];
  assert.deepEqual(lineData(series, points), [{ time: T0 / 1000 + 3600, value: 5 }, { time: T0 / 1000 + 7200, value: 6 }, { time: T0 / 1000 + 10800, value: 7 }]);
  const split = lineData(series, points, { split: true });
  assert.equal(split[0].color, "rgba(0,0,0,0)", "the step between segments is not drawn");
  assert.equal(split[1].color, undefined);
  const gappy = lineData(series, [{ candleEnd: end(0), value: "1" }, { candleEnd: end(3), value: "2" }]);
  assert.deepEqual(gappy.map((row) => "value" in row), [true, false, false, true], "a missing value is whitespace, not a bridged line");
  assert.deepEqual(histogramData(series, [{ candleEnd: end(0), value: "-2" }]).map((row) => row.color), ["#f87171"]);
});

test("previous day/week levels: exactly four labelled current lines by default; History draws stepped lines", () => {
  // SYNTHETIC: 8 days of 1h candles (two full weeks are not needed for PDH/PDL).
  const rows = Array.from({ length: 24 * 9 }, (_, index) => {
    const day = Math.floor(index / 24);
    return [100 + day, 110 + day, 90 + day, 100 + day];
  });
  const series = candles(rows);
  const levels = browserStudy("prev-hl", series, {}, 3600);
  assert.deepEqual(levels.levels.map((line) => [line.title, line.price]), [["PDH", 117], ["PDL", 97], ["PWH", 116], ["PWL", 90]]);
  assert.equal(levels.overlays.length, 0, "no dashes by default");
  const history = browserStudy("prev-hl", series, { history: "on" }, 3600);
  assert.equal(history.overlays.length, 4);
  assert.ok(history.overlays.every((overlay) => overlay.step && !overlay.split), "connected stepped lines, never separate dashes");
  assert.deepEqual(currentLevels({ dayHigh: [null, { value: 5 }], dayLow: [], weekHigh: [], weekLow: [] }), [{ title: "PDH", price: 5, color: "#4ade80" }]);
});

test("Bookmap heatmap: resting size bucketed by time and price, averaged over the sampled seconds", () => {
  const columns = [
    { second: 100, bids: [{ price: 99.95, quantity: 2 }], asks: [{ price: 100.12, quantity: 4 }] },
    { second: 101, bids: [{ price: 99.91, quantity: 4 }], asks: [] },
  ];
  const cells = heatmapBuckets(columns, { priceStep: 0.5, timeStep: 2 });
  const bid = cells.find((cell) => cell.price === 99.5);
  assert.deepEqual([bid.time, bid.bid, bid.ask], [100, 3, 0], "(2 + 4) / 2 seconds");
  // #613 F4: columns hold every level near the price, so a second without an
  // ask level in a bucket counts as zero resting size: 4 / 2 sampled seconds.
  assert.equal(cells.find((cell) => cell.price === 100).ask, 2);
  assert.deepEqual(heatColor(0), [8, 20, 60]);
  assert.deepEqual(heatColor(1), [220, 38, 38]);
});

test("Bookmap trades: last price per second carried until the next trade; bubbles sized by quantity, large ones labelled", () => {
  const trades = [
    { time: 1_000, price: 100, quantity: 1, side: "buy" },
    { time: 1_500, price: 101, quantity: 2, side: "buy" },
    { time: 3_200, price: 99, quantity: 10, side: "sell" },
  ];
  assert.deepEqual(tradeSeconds(trades).map((row) => [row.time, row.last, row.buy, row.sell]), [[1, 101, 3, 0], [3, 99, 0, 10]]);
  assert.deepEqual(lastPriceSeconds(trades, 4), [{ time: 1, value: 101 }, { time: 2, value: 101 }, { time: 3, value: 99 }, { time: 4, value: 99 }]);
  const bubbles = tradeBubbles(trades);
  const sell = bubbles.find((bubble) => bubble.side === "sell");
  assert.equal(sell.size, 1);
  assert.equal(sell.label, true);
  assert.ok(bubbles.find((bubble) => bubble.side === "buy").size < 1);
  assert.ok(Math.abs(bubbles.find((bubble) => bubble.side === "buy").price - 302 / 3) < 1e-9, "volume-weighted price of the second");
});

test("footprint: bid × ask per tick step, 3:1 imbalances, the POC row, delta and volume", () => {
  const cells = new Map([["100.2", { bid: 1, ask: 4 }], ["100.7", { bid: 0.5, ask: 0.5 }], ["101.3", { bid: 6, ask: 1 }]]);
  const one = footprintCandle(cells, 1);
  assert.deepEqual(one.rows.map((row) => [row.low, row.bid, row.ask, row.imbalance, row.poc]), [[101, 6, 1, "sell", true], [100, 1.5, 4.5, "buy", false]]);
  assert.equal(one.delta, (1 - 6) + (4.5 - 1.5));
  assert.equal(one.volume, 13);
  const fine = footprintCandle(cells, 0.5);
  assert.equal(fine.rows.length, 3, "a smaller tick step gives more rows");
});
