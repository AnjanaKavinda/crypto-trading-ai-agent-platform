// #614 UI Bundle 5b: pure mappings and geometry. Every input below is
// SYNTHETIC (labelled; not market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import { liveOnlyTimeframes, servedTimeframes, timeframeMode } from "../../apps/web/src/served-timeframes.mjs";
import { closeMissed, nextRefreshAt } from "../../apps/web/src/auto-refresh.mjs";
import { COLUMN_MS, createColumnBuffer, createTradeBuffer, defaultPriceStep, groupStep, niceStep } from "../../apps/web/src/bookmap-data.mjs";
import { bookmapWindow } from "../../apps/web/src/bookmap-panel.mjs";
import { tapeRows } from "../../apps/web/src/time-and-sales.mjs";
import { FOOTPRINT_BEFORE_CONNECT, FOOTPRINT_DIM, FOOTPRINT_INITIAL_BARS, FOOTPRINT_OUTSIDE_BUFFER, FOOTPRINT_PARTIAL, footprintBars, footprintCoverage } from "../../apps/web/src/chart-series.mjs";
import { rebucketMinuteCells } from "../../apps/web/src/live-feed.mjs";
import { candleVolumeProfile, volumeProfileGeometry, VP_STRIP } from "../../apps/web/src/chart-series.mjs";
import { studySettings } from "../../apps/web/src/indicator-catalog.mjs";
import { effectiveMinimised, loadPanelSizes, savePanelSizes, toggleMinimisedFor } from "../../apps/web/src/desk-layout.mjs";
import { aggressivePower, bookTick, ladderRows, nearBookPower, powerPercent } from "../../apps/web/src/bookmap-data.mjs";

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

test("B5 footprint zoom and labels: ~12 candles (#660 B3); dimmed earlier candles with their reason, including the straddling candle", () => {
  assert.equal(FOOTPRINT_INITIAL_BARS, 12);
  const MIN = 60_000;
  const CONNECT = Date.UTC(2026, 11, 10, 6, 2, 30); // SYNTHETIC: connected mid-candle
  const candle = (open) => ({ openTime: open, closeTime: open + 5 * MIN - 1 });
  const context = { connectedAt: CONNECT, keptFrom: Date.UTC(2026, 11, 10, 6, 10) };
  assert.deepEqual(footprintCoverage(candle(Date.UTC(2026, 11, 10, 5, 55)), context), { kind: "before-connect", label: FOOTPRINT_BEFORE_CONNECT });
  // Straddles the connection (06:00–06:05, connected 06:02:30): partial, never "outside the buffer".
  assert.deepEqual(footprintCoverage(candle(Date.UTC(2026, 11, 10, 6, 0)), context), { kind: "partial", label: FOOTPRINT_PARTIAL });
  assert.deepEqual(footprintCoverage(candle(Date.UTC(2026, 11, 10, 6, 5)), context), { kind: "outside-buffer", label: FOOTPRINT_OUTSIDE_BUFFER });
  assert.deepEqual(footprintCoverage(candle(Date.UTC(2026, 11, 10, 6, 10)), context), { kind: "full", label: null });
  // Candles without cells are dimmed normal candles (not blank); traded ones are drawn by the overlay.
  const bars = [{ time: 0, open: 1, high: 9, low: 0, close: 2 }, { time: 300, open: 3, high: 4, low: 1, close: 2 }];
  const candles = [{ source: { open_time: new Date(0).toISOString() } }, { source: { open_time: new Date(300_000).toISOString() } }];
  const drawn = footprintBars(bars, candles, new Map([[300_000, new Map([["2", { bid: 1, ask: 1 }]])]]));
  assert.deepEqual([drawn[0].color, drawn[0].wickColor, drawn[0].high], [FOOTPRINT_DIM.up, FOOTPRINT_DIM.wick, 9]);
  assert.equal(drawn[1].color, "rgba(0,0,0,0)");
});

test("B5 footprint cells are kept across re-bucketing (minute cells since connect)", () => {
  const minute = (m) => Date.UTC(2026, 11, 10, 6, m);
  const minuteCells = new Map([
    [minute(0), new Map([["100", { bid: 1, ask: 2 }]])],
    [minute(3), new Map([["100", { bid: 0.5, ask: 0 }], ["101", { bid: 0, ask: 4 }]])],
    [minute(7), new Map([["102", { bid: 3, ask: 1 }]])],
  ]);
  const five = rebucketMinuteCells(minuteCells, "5m");
  assert.deepEqual([...five.keys()], [minute(0), minute(5)]);
  assert.deepEqual(Object.fromEntries(five.get(minute(0))), { 100: { bid: 1.5, ask: 2 }, 101: { bid: 0, ask: 4 } });
  // Back to 1m: nothing was lost by the 5m view.
  assert.deepEqual([...rebucketMinuteCells(minuteCells, "1m").keys()], [minute(0), minute(3), minute(7)]);
  assert.deepEqual([...rebucketMinuteCells(minuteCells, "1h").keys()], [Date.UTC(2026, 11, 10, 6)]);
});

test("B6 VP strip geometry: about 60 rows by default, bars inside their own strip next to the axis (never over the candles)", () => {
  assert.equal(studySettings("volume-profile", {}).rows, 60);
  assert.equal(studySettings("volume-profile", { rows: 120 }).rows, 120, "the rows setting is kept");
  assert.equal(studySettings("volume-profile", { rows: 5 }).rows, 60, "out of range falls back");
  // SYNTHETIC candles from 100 to 112.
  const metric = (value) => ({ numeric: value });
  const candles = Array.from({ length: 12 }, (_, i) => ({ values: { high: metric(101 + i), low: metric(100 + i), close: metric(100.5 + i), volume: metric(i === 6 ? 50 : 5) } }));
  const profile = candleVolumeProfile(candles);
  assert.equal(profile.bins.length, 60);
  assert.ok(Math.abs(profile.bins[0].lower - 100) < 1e-9 && Math.abs(profile.bins.at(-1).upper - 112) < 1e-9);
  assert.ok(profile.pocLow <= 106.5 && profile.pocHigh >= 106.5, "the POC holds the heaviest candle's typical price");
  const inside = profile.bins.filter((bin) => bin.inValueArea).reduce((sum, bin) => sum + bin.volume, 0);
  assert.ok(inside >= 0.7 * 105, "the value area holds at least 70% of the volume");
  assert.ok(profile.val <= profile.pocLow && profile.vah >= profile.pocHigh);
  // In a strip [plot right − ladder − 90, plot right − ladder): bars grow from the axis side and stay inside.
  const plotWidth = 1000;
  const right = plotWidth - 96;
  const { bars } = volumeProfileGeometry(profile, { plotWidth, priceY: (price) => (112 - price) * 40, strip: { right, width: VP_STRIP } });
  assert.ok(bars.length > 0);
  for (const bar of bars) {
    assert.ok(bar.x >= right - VP_STRIP && Math.abs(bar.x + bar.width - right) < 1e-9, "inside the strip, right-aligned");
  }
  assert.ok(Math.max(...bars.map((bar) => bar.width)) <= VP_STRIP - 2 + 1e-9);
});

test("B7 Liquidation map: auto-minimised on Spot, restored on Futures; opening it on Spot is remembered", () => {
  const store = new Map();
  const storage = { getItem: (key) => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) };
  let state = loadPanelSizes(storage);
  assert.deepEqual(effectiveMinimised(state, "spot"), ["liquidation"]);
  assert.deepEqual(effectiveMinimised(state, "futures"), []);
  state = toggleMinimisedFor(state, "liquidation", "spot");
  assert.deepEqual(effectiveMinimised(state, "spot"), []);
  savePanelSizes(storage, state);
  assert.equal(loadPanelSizes(storage).spotLiquidationOpen, true);
  // On Futures the owner's own minimise choice applies.
  state = toggleMinimisedFor(state, "liquidation", "futures");
  assert.deepEqual(effectiveMinimised(state, "futures"), ["liquidation"]);
  assert.deepEqual(effectiveMinimised(toggleMinimisedFor(state, "footprint", "spot"), "spot"), ["footprint"]);
});

test("#628 review: missed weekly closes use the Monday grid; near-book uses exchange ticks; aggressive power uses wall-clock time", () => {
  // Hidden from Sunday to Monday 00:30 UTC: the weekly close at Monday 00:00 was missed.
  assert.equal(closeMissed(Date.UTC(2026, 11, 13, 20), Date.UTC(2026, 11, 14, 0, 30), 604800), true);
  // Wednesday to Thursday crosses the epoch-week boundary but no Monday close.
  assert.equal(closeMissed(Date.UTC(2026, 11, 9, 20), Date.UTC(2026, 11, 10, 2), 604800), false);
  // SYNTHETIC book: the tick is the finest step of its exact price strings.
  const book = { bids: new Map([["48769.25", "1"], ["48769.2", "2"]]), asks: new Map([["48769.26", "1"]]) };
  assert.equal(bookTick(book), 0.01);
  assert.equal(bookTick({ bids: new Map([["100", "1"]]), asks: new Map() }), 1);
  // With no trade in the last N seconds of wall-clock time, aggressive power is empty (not stale).
  const tape = createTradeBuffer(5);
  tape.push(1_000_000, 100, 2, "buy");
  assert.equal(aggressivePower(tape, { now: 1_000_000 + 60_000, seconds: 30 }).percent, null);
});
