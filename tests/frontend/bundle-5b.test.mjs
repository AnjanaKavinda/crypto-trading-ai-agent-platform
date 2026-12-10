// #614 UI Bundle 5b: pure mappings and geometry. Every input below is
// SYNTHETIC (labelled; not market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import { liveOnlyTimeframes, servedTimeframes, timeframeMode } from "../../apps/web/src/served-timeframes.mjs";
import { nextRefreshAt } from "../../apps/web/src/auto-refresh.mjs";
import { COLUMN_MS, createColumnBuffer, createTradeBuffer, defaultPriceStep, groupStep, niceStep } from "../../apps/web/src/bookmap-data.mjs";
import { bookmapWindow } from "../../apps/web/src/bookmap-panel.mjs";
import { tapeRows } from "../../apps/web/src/time-and-sales.mjs";
import { aggressivePower, ladderRows, nearBookPower, powerPercent } from "../../apps/web/src/bookmap-data.mjs";

test("B0b served-timeframe mapping: every served interval is validated; live-only only where unserved", () => {
  const readiness = { served_intervals: { spot: ["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w"], futures: ["1h"] } };
  const served = servedTimeframes(readiness);
  assert.deepEqual(served, ["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w"]);
  assert.equal(timeframeMode("5m", served), "validated");
  assert.equal(timeframeMode("2h", served), "validated");
  assert.equal(timeframeMode("1M", served), "unavailable");
  assert.deepEqual(liveOnlyTimeframes(served), []);
  // A backend serving fewer intervals: short unserved ones stay live-only, longer ones crossed out.
  const partial = servedTimeframes({ served_intervals: { spot: ["5m", "1h", "4h", "1d", "bogus"] } });
  assert.deepEqual(partial, ["5m", "1h", "4h", "1d"]);
  assert.equal(timeframeMode("1m", partial), "live-only");
  assert.equal(timeframeMode("6h", partial), "unavailable");
  assert.deepEqual(liveOnlyTimeframes(partial), ["1m", "3m", "15m", "30m"]);
  // No readiness: the known validated set, nothing guessed.
  assert.deepEqual(servedTimeframes(null), ["1h", "4h", "1d"]);
  assert.deepEqual(servedTimeframes({ served_intervals: { spot: [] } }), ["1h", "4h", "1d"]);
  // Weekly candles close on Monday 00:00 UTC (auto-refresh follows).
  assert.equal(new Date(nextRefreshAt(Date.UTC(2026, 11, 10, 5), 604800, 5000)).toISOString(), "2026-12-14T00:00:05.000Z");
});

test("B1 price grouping scales with price (BTC ≈ $5, ETH ≈ $0.2–0.5), times 1× / 5× / 10×", () => {
  assert.equal(defaultPriceStep(48_800), 5);
  assert.equal(defaultPriceStep(95_000), 10);
  assert.equal(defaultPriceStep(3_500), 0.5);
  assert.equal(defaultPriceStep(1_700), 0.2);
  assert.equal(defaultPriceStep(0.62), 0.00005, "XRP-sized prices get a fine step");
  assert.deepEqual([1, 5, 10].map((multiple) => groupStep(5, multiple)), [5, 25, 50]);
  assert.equal(groupStep(0.2, 5), 1, "no floating-point dust");
  assert.equal(groupStep(5, 3), 5, "only 1×, 5× and 10×");
  assert.deepEqual([0.9, 1.6, 4, 8].map(niceStep), [1, 2, 5, 10]);
});

test("B1 column bucketing: one 250 ms column per slot from the full book, sized per base price step", () => {
  // SYNTHETIC book levels around 100.
  const columns = createColumnBuffer({ capacity: 4, rows: 40 });
  const bids = [[99.98, 1], [99.97, 2], [99.5, 4]];
  const asks = [[100.02, 3], [100.4, 5]];
  assert.equal(columns.push(10_000, bids, asks), true);
  assert.equal(columns.step, 0.01, "100 × 1e-4");
  // The same 250 ms slot replaces the column; the next slot appends.
  columns.push(10_100, bids, [[100.02, 6]]);
  assert.equal(columns.count, 1);
  columns.push(10_000 + COLUMN_MS, bids, asks);
  assert.equal(columns.count, 2);
  const first = columns.at(0);
  assert.equal(columns.times[first], 10_000);
  // Groups of 0.05: [99.95, 100.00) holds 1 + 2; [100.00, 100.05) holds 6 (the replaced slot).
  const groups = columns.groups(first, 99.95, 2, 0.05);
  assert.deepEqual([...groups], [3, 6]);
  // Levels beyond the stored rows (±20 steps of 0.01 around the mid) are left out, not wrapped.
  assert.deepEqual([...columns.groups(first, 99.5, 1, 0.01)], [0]);
  // The ring keeps `capacity` columns, oldest first, and finds by time.
  for (let i = 2; i < 6; i += 1) columns.push(10_000 + i * COLUMN_MS, bids, asks);
  assert.equal(columns.count, 4);
  assert.equal(columns.times[columns.at(0)], 10_000 + 2 * COLUMN_MS);
  assert.equal(columns.times[columns.find(10_000 + 3 * COLUMN_MS + 100)], 10_000 + 3 * COLUMN_MS);
  assert.equal(columns.find(10_000), -1, "nothing before the oldest kept column");
});

test("B1 trade buffer keeps 60 minutes; the window grows from connect to the preset", () => {
  const tape = createTradeBuffer(10);
  const T = 1_000_000_000;
  tape.push(T, 100, 1, "buy");
  tape.push(T + 30 * 60_000, 101, 2, "sell");
  tape.push(T + 61 * 60_000, 102, 3, "buy");
  assert.equal(tape.count, 2, "the trade older than an hour is dropped");
  assert.equal(tape.prices[tape.at(0)], 101);
  assert.equal(tape.from(T + 61 * 60_000), 1);
  assert.equal(bookmapWindow({ now: T + 40_000, connectedAt: T, presetMs: 900_000 }), 40_000, "40 s after connect: 40 s window");
  assert.equal(bookmapWindow({ now: T + 3_000, connectedAt: T, presetMs: 900_000 }), 10_000, "a 10 s minimum");
  assert.equal(bookmapWindow({ now: T + 3_600_000, connectedAt: T, presetMs: 900_000 }), 900_000, "grows to the preset");
});

test("B2 Time & Sales: newest first, minimum-size filter, large prints highlighted", () => {
  const tape = createTradeBuffer(50);
  const T = 2_000_000_000;
  for (let i = 0; i < 10; i += 1) tape.push(T + i, 100 + i, 1, i % 2 ? "sell" : "buy");
  tape.push(T + 20, 120, 9, "buy");
  const rows = tapeRows(tape);
  assert.equal(rows[0].price, 120, "newest first");
  assert.equal(rows[0].large, true, "9 ≥ 5 × the median size 1");
  assert.equal(rows[1].large, false);
  assert.deepEqual(tapeRows(tape, { minSize: 2 }).map((row) => row.size), [9]);
  assert.deepEqual(tapeRows(null), []);
});

test("B3 power %: near-book (±N ticks) and aggressive (last N s) always add up to 100", () => {
  assert.deepEqual(powerPercent(3, 1), { bid: 75, ask: 25, total: 4 });
  assert.deepEqual(powerPercent(1, 2), { bid: 33, ask: 67, total: 3 }, "rounded, still 100");
  assert.equal(powerPercent(0, 0), null, "no data: no percentage");
  const bids = [[99.99, 2], [99.95, 3], [99.5, 50]];
  const asks = [[100.01, 1], [100.04, 4], [100.6, 50]];
  const near = nearBookPower(bids, asks, { mid: 100, tick: 0.01, ticks: 5 });
  assert.deepEqual([near.bid, near.ask, near.percent.bid + near.percent.ask], [5, 5, 100], "levels beyond ±5 ticks are left out");
  const tape = createTradeBuffer(20);
  const T = 3_000_000_000;
  tape.push(T - 40_000, 100, 9, "sell"); // outside the last 30 s
  tape.push(T - 20_000, 100, 3, "buy");
  tape.push(T - 1_000, 100, 1, "sell");
  const aggressive = aggressivePower(tape, { now: T, seconds: 30 });
  assert.deepEqual([aggressive.buy, aggressive.sell, aggressive.percent.bid, aggressive.percent.ask], [3, 1, 75, 25]);
});

test("B3 DOM bar y-alignment: a level's bar spans exactly y(P + step)…y(P) of the chart's price scale", () => {
  const priceToY = (price) => (101 - price) * 400; // SYNTHETIC scale: 1 USDT = 400 px
  const rows = ladderRows({ bids: [[99.98, 2], [99.97, 1]], asks: [[100.02, 4]], step: 0.01, priceToY, width: 80 });
  const bid = rows.find((row) => row.side === "bid" && row.low === 99.98);
  assert.ok(Math.abs(bid.y - priceToY(99.99)) < 1e-6 && Math.abs(bid.y + bid.height - priceToY(99.98)) < 1e-6);
  assert.deepEqual(rows.map((row) => [row.side, row.low]), [["ask", 100.02], ["bid", 99.98], ["bid", 99.97]], "asks above, bids below");
  assert.equal(rows.find((row) => row.side === "ask").length, 80, "the largest size fills the strip");
  assert.equal(bid.length, 40);
  // Grouped by the price grouping (5 ticks): the two bids share one bar.
  const grouped = ladderRows({ bids: [[99.98, 2], [99.97, 1]], asks: [], step: 0.05, priceToY, width: 80 });
  assert.deepEqual(grouped.map((row) => [row.low, row.size]), [[99.95, 3]]);
});
