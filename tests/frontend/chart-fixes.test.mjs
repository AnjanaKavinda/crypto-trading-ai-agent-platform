// #613 UI Bundle 5a chart fixes: pure geometry, layout and wording. Every
// input below is SYNTHETIC (labelled; not market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import { FOOTPRINT_BEFORE_CONNECT, FOOTPRINT_OUTSIDE_BUFFER, footprintBars, footprintGapLabel, footprintLayout, heatmapBuckets, volumeProfileGeometry, VP_OPACITY } from "../../apps/web/src/chart-series.mjs";
import { markerDetailHeader } from "../../apps/web/src/strategy-markers.mjs";
import { timeframeMismatch, verdictBanner } from "../../apps/web/src/strategy-studies.mjs";
import { bookColumn, createLiveFeed, intervalOpen } from "../../apps/web/src/live-feed.mjs";
import { bookSnapshot, createBook } from "../../apps/web/src/live-book.mjs";
import { loadPanelSizes, MIN_PANEL_SHARE, panelColumns, resizePanels, savePanelSizes, toggleMinimised } from "../../apps/web/src/desk-layout.mjs";
import { intervalSeconds, LIVE_ONLY_TIMEFRAMES, timeframeOptions } from "../../apps/web/src/timeframes.mjs";

test("F1 volume profile: semi-transparent bars right-aligned in at most 20% of the pane; POC, VAH, VAL as labelled lines", () => {
  // SYNTHETIC profile: price 100–110, one unit = 10 px.
  const profile = {
    bins: [
      { lower: 100, upper: 102, volume: 5, inValueArea: false, poc: false },
      { lower: 102, upper: 104, volume: 20, inValueArea: true, poc: true },
      { lower: 104, upper: 106, volume: 10, inValueArea: true, poc: false },
      { lower: 106, upper: 108, volume: 0, inValueArea: false, poc: false },
    ],
    pocLine: 103, vah: "106", val: "102",
  };
  const priceY = (price) => (110 - price) * 10;
  const { bars, lines } = volumeProfileGeometry(profile, { plotWidth: 1000, priceY });
  assert.equal(bars.length, 3, "an empty bin draws nothing");
  for (const bar of bars) {
    assert.equal(Math.round(bar.x + bar.width), 1000, "right-aligned to the price pane");
    assert.ok(bar.width <= 200 + 1e-9, "at most 20% of the pane width");
    assert.ok(bar.opacity > 0 && bar.opacity <= 0.5, "never a solid block over the candles");
  }
  const poc = bars.find((bar) => bar.className.includes("vp-poc"));
  assert.deepEqual([poc.width, poc.y, poc.height, poc.opacity], [200, 60, 19, VP_OPACITY.poc]);
  assert.equal(bars.find((bar) => bar.y === 40).width, 100, "widths are proportional to volume");
  assert.deepEqual(lines.map(({ title, price }) => [title, price]), [["POC", 103], ["VAH", 106], ["VAL", 102]]);
});

test("F5 footprint layout: wick and body strip at the left, cells in the rest; rows follow the tick step with a readable minimum", () => {
  const wide = footprintLayout({ slot: 120, pxPerPrice: 2, step: 10 });
  assert.equal(wide.rowStep, 10);
  assert.equal(wide.rowHeight, 20);
  assert.equal(wide.numbers, true);
  assert.ok(wide.strip <= 8 && wide.wickX === wide.strip / 2, "a narrow strip at the slot's left edge");
  assert.ok(wide.cellsX > wide.strip && wide.cellsX + wide.cellsWidth <= 120, "cells use the rest of the slot");
  // 1 USDT rows at 2 px are too short: merged into 2-USDT rows (still on the step's grid), numbers hidden.
  const dense = footprintLayout({ slot: 120, pxPerPrice: 2, step: 1 });
  assert.deepEqual([dense.rowStep, dense.rowHeight, dense.numbers], [2, 4, false]);
  // A narrow slot keeps the colours but hides the numbers.
  assert.equal(footprintLayout({ slot: 30, pxPerPrice: 2, step: 10 }).numbers, false);
});

test("F5 footprint bars: candles without trades since connect become whitespace (the axis scales to the footprint candles)", () => {
  const candle = (open) => ({ source: { open_time: new Date(open).toISOString() } });
  const bars = [{ time: 0, open: 1, high: 9, low: 0, close: 2 }, { time: 60, open: 2, high: 3, low: 1, close: 2.5 }];
  const candles = [candle(0), candle(60_000)];
  const traded = footprintBars(bars, candles, new Map([[60_000, new Map([["2.5", { bid: 1, ask: 2 }]])]]));
  assert.deepEqual(traded[0], { time: 0 }, "no fat body for a candle without trades");
  assert.equal(traded[1].color, "rgba(0,0,0,0)", "the traded candle's body is drawn by the overlay strip");
  const none = footprintBars(bars, candles, new Map());
  assert.ok(none.every((bar) => bar.color === "rgba(0,0,0,0)" && "high" in bar), "no trades yet: transparent, scale unchanged");
});

test("F8 marker detail header names the marker, its fill time and its position", () => {
  const fact = (value) => ({ label: "VERIFIED_FACT", value });
  assert.equal(markerDetailHeader({ side: "BUY", status: "FILLED", time: fact("2026-11-17T11:00:00Z"), fill_time: fact("2026-11-17T15:00:00Z") }, 0, 12),
    "Details for ▲ BUY · fill 2026-11-17 15:00 UTC (1 of 12)");
  assert.equal(markerDetailHeader({ side: "SELL", status: "PENDING", time: fact("2026-11-18T03:00:00Z") }, 11, 12),
    "Details for ▼ SELL · signal 2026-11-18 03:00 UTC · pending fill (12 of 12)");
});

test("F8 verdict wording and the studied-timeframe warning", () => {
  const banner = verdictBanner("ema-trend-atr-stop", "1");
  assert.equal(banner.verdict, "Verdict: FAIL (recorded on #516, 2026-11-26)");
  assert.equal(banner.title, "ema-trend-atr-stop v1 — Verdict: FAIL (recorded on #516, 2026-11-26). Illustration only, not a trade signal.");
  assert.deepEqual(timeframeMismatch("ema-trend-atr-stop", "1", "1h"), { studied: "4h", text: "Studied on 4h — this 1h replay is not the studied configuration" });
  assert.equal(timeframeMismatch("ema-trend-atr-stop", "1", "4h"), null);
  assert.equal(timeframeMismatch("trend-daily-regime", "1", "1d"), null);
});

test("F3 live feed: a new interval keeps the connection, trades and 'since connect'; only the kline socket changes", async () => {
  // SYNTHETIC transport: fake sockets and fetch; nothing touches the network.
  const sockets = [];
  class FakeSocket { constructor(url) { this.url = url; this.closed = false; sockets.push(this); } close() { this.closed = true; } deliver(data) { this.onmessage?.({ data: JSON.stringify({ stream: "synthetic", data }) }); } }
  const fetches = [];
  const T0 = Date.UTC(2026, 11, 9, 12, 0);
  const fetcher = async (url) => { fetches.push(url); return { ok: true, json: async () => (url.includes("/klines") ? [] : { lastUpdateId: 1, bids: [["99", "1"]], asks: [["101", "1"]] }) }; };
  const feed = createLiveFeed({ market: "spot", symbol: "BTCUSDT", interval: "1h", WebSocket: FakeSocket, fetch: fetcher, now: () => T0 + 150_000, setTimeout: () => 0, clearTimeout: () => {} });
  feed.start();
  sockets[0].onopen();
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(sockets.map((socket) => socket.url), [
    "wss://stream.binance.com:9443/stream?streams=btcusdt@aggTrade/btcusdt@depth@100ms",
    "wss://stream.binance.com:9443/stream?streams=btcusdt@kline_1h",
  ]);
  const connectedAt = feed.state.connectedAt;
  sockets[0].deliver({ e: "aggTrade", p: "100", q: "1", T: T0 + 30_000, m: false });
  sockets[0].deliver({ e: "aggTrade", p: "101", q: "2", T: T0 + 90_000, m: true });
  assert.deepEqual([...feed.state.footprint.keys()], [T0], "one 1h footprint candle");
  feed.setInterval("1m", null);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(sockets[0].closed, false, "the trade and book socket keeps running");
  assert.equal(sockets[1].closed, true, "the old kline socket closes");
  assert.equal(sockets[2].url, "wss://stream.binance.com:9443/stream?streams=btcusdt@kline_1m");
  assert.equal(feed.state.connectedAt, connectedAt, "since connect is kept");
  assert.equal(feed.state.trades.length, 2, "trades since connect are kept");
  assert.deepEqual([...feed.state.footprint.keys()], [T0, T0 + 60_000], "the footprint is re-bucketed on the 1m grid from the kept trades");
  assert.ok(fetches.some((url) => url.includes("interval=1m")), "REST history for the new interval");
  // A late message from the swapped 1h socket is ignored.
  sockets[2].deliver({ e: "kline", k: { i: "1h", t: T0, T: T0 + 3_599_999, o: "1", h: "1", l: "1", c: "1", v: "1", x: false } });
  assert.equal(feed.state.candles.size, 0);
  feed.stop();
});

test("F4 book columns keep every level near the price; the heatmap buckets flat columns within the visible bounds", () => {
  const book = createBook("spot");
  bookSnapshot(book, { lastUpdateId: 1, bids: [["99", "1"], ["98", "2"], ["50", "9"]], asks: [["101", "3"], ["102", "4"], ["150", "9"]] });
  const column = bookColumn(book, 10);
  assert.deepEqual([...column.bids], [99, 1, 98, 2], "levels beyond 2% of the mid are left out");
  assert.deepEqual([...column.asks], [101, 3, 102, 4]);
  const cells = heatmapBuckets([column, { ...bookColumn(book, 11) }, { second: 99, bids: Float64Array.from([99, 5]), asks: new Float64Array() }],
    { priceStep: 1, timeStep: 2, from: 10, to: 11, low: 98.5, high: 101.5 });
  assert.deepEqual(cells.map(({ time, price, bid, ask }) => [time, price, bid, ask]).sort((a, b) => a[1] - b[1]), [[10, 99, 1, 0], [10, 101, 0, 3]]);
  assert.equal(intervalOpen(Date.UTC(2026, 11, 9, 13, 7, 30), "5m"), Date.UTC(2026, 11, 9, 13, 5));
  assert.equal(intervalOpen(Date.UTC(2026, 11, 9, 13), "1w"), Date.UTC(2026, 11, 7), "weeks start on Monday");
});

test("F6 panel sizes: dividers move share between neighbours, minimise, saved per browser", () => {
  const store = new Map();
  const storage = { getItem: (key) => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) };
  let state = loadPanelSizes(storage);
  assert.deepEqual(state, { sizes: { liquidation: 1, heatmap: 1, footprint: 1 }, minimised: [] });
  state = resizePanels(state, "heatmap", "footprint", 0.2);
  assert.ok(Math.abs(state.sizes.heatmap - 1.4) < 1e-9 && Math.abs(state.sizes.footprint - 0.6) < 1e-9);
  state = resizePanels(state, "heatmap", "footprint", 0.9);
  assert.ok(Math.abs(state.sizes.footprint / 2 - MIN_PANEL_SHARE) < 1e-9, "each keeps a minimum share");
  state = toggleMinimised(state, "liquidation");
  assert.equal(panelColumns(state, ["liquidation", "heatmap", "footprint"]), "2.6rem 8px minmax(0, 1.7fr) 8px minmax(0, 0.3fr)");
  savePanelSizes(storage, state);
  assert.deepEqual(loadPanelSizes(storage), state);
});

test("F7 short timeframes are live-only choices; 2h–1W stay crossed out", () => {
  const options = timeframeOptions({ served: ["1h", "4h", "1d"], live: LIVE_ONLY_TIMEFRAMES, favorites: [] });
  const by = Object.fromEntries(options.map((option) => [option.id, option]));
  for (const id of ["1m", "3m", "5m", "15m", "30m"]) {
    assert.equal(by[id].available, true);
    assert.equal(by[id].liveOnly, true);
    assert.match(by[id].name, /live view — not evidence/);
  }
  for (const id of ["2h", "6h", "8h", "12h", "3d", "1w", "1M"]) assert.equal(by[id].available, false, id);
  assert.equal(by["4h"].liveOnly, false);
  assert.deepEqual(["1m", "3m", "30m"].map(intervalSeconds), [60, 180, 1800]);
});

// #620 review: a footprint candle without cells says why (SYNTHETIC times).
const MIN = 60_000;
const CONNECT = Date.UTC(2026, 11, 9, 12, 0);
const candleAt = (open) => ({ openTime: open, closeTime: open + MIN - 1 });

test("#620 footprint label: candles before the connect time read 'no trades since connect'", () => {
  const context = { connectedAt: CONNECT, oldestTrade: CONNECT + 45 * MIN };
  assert.equal(footprintGapLabel(candleAt(CONNECT - 5 * MIN), context), FOOTPRINT_BEFORE_CONNECT);
  assert.equal(FOOTPRINT_BEFORE_CONNECT, "no trades since connect");
});

test("#620 footprint label: candles after connect but older than the oldest buffered trade read 'outside the 30-min trade buffer'", () => {
  // Connected 60 minutes ago; the 30-minute buffer now starts 45 minutes after connect.
  const context = { connectedAt: CONNECT, oldestTrade: CONNECT + 45 * MIN };
  assert.equal(footprintGapLabel(candleAt(CONNECT + 10 * MIN), context), FOOTPRINT_OUTSIDE_BUFFER);
  assert.equal(FOOTPRINT_OUTSIDE_BUFFER, "outside the 30-min trade buffer");
  // Not 'no trades since connect': trades were received there.
  assert.notEqual(footprintGapLabel(candleAt(CONNECT + 10 * MIN), context), FOOTPRINT_BEFORE_CONNECT);
  // Inside the buffer with no cells: no label is claimed.
  assert.equal(footprintGapLabel(candleAt(CONNECT + 50 * MIN), context), null);
});
