// #663 Bookmap readability: pure parts. Every input below is SYNTHETIC
// (labelled; not market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import { bookBaseStep, COLUMN_CAPACITY, COLUMN_ROWS, createColumnBuffer, createTradeBuffer } from "../../apps/web/src/bookmap-data.mjs";
import { autoPriceRange, BUBBLE_MAX_PX, BUBBLE_MIN_PX, bubbleSize, nextBubbleReference } from "../../apps/web/src/bookmap-view.mjs";
import { bookmapWindow, clockChip } from "../../apps/web/src/bookmap-panel.mjs";
import { tapeRows } from "../../apps/web/src/time-and-sales.mjs";

test("K7: fine base rows: about 1 USDT on BTC, so a row is a few px at the default Auto range; memory stays bounded", () => {
  assert.equal(bookBaseStep(47_000), 1);
  assert.equal(bookBaseStep(3_000), 0.05);
  // SYNTHETIC quiet minute: trades within ±10 USDT of 47,000, a 620 px heatmap.
  const columns = createColumnBuffer({ capacity: 2 });
  columns.push(10_000, [[46_999, 1]], [[47_001, 1]]);
  const range = autoPriceRange({ prices: [46_990, 47_010], last: 47_000, step: columns.step });
  const rowPx = 620 / (range.span / columns.step);
  assert.ok(rowPx >= 2 && rowPx <= 5, `${rowPx.toFixed(1)} px per row (was about 21 px with 5 USDT rows)`);
  assert.ok(COLUMN_CAPACITY * COLUMN_ROWS * 4 <= 50 * 1024 * 1024, "the 60-minute column buffer stays under 50 MB");
});

test("K12: the time window is the preset from the moment of connecting (it does not grow)", () => {
  assert.equal(bookmapWindow({ presetMs: 900_000 }), 900_000);
  assert.equal(bookmapWindow({ presetMs: 120_000 }), 120_000);
});

test("K10: bubbles by trade value against a stable reference: 8–40 px, never below the percentile floor; one large print barely moves the reference", () => {
  assert.equal(BUBBLE_MIN_PX, 8);
  assert.equal(BUBBLE_MAX_PX, 40);
  const size = (notional, percentile = 0) => bubbleSize({ notional, reference: 10_000, percentile });
  assert.equal(size(0), 8);
  assert.equal(size(10_000), 40);
  assert.equal(size(2_500), 24, "sqrt(0.25) of the range: 8 + 0.5 × 32");
  assert.ok(size(100, 1) >= 20, "the percentile is a floor");
  assert.equal(bubbleSize({ notional: 1, reference: 10_000, percentile: 0, scale: 0.5 }), 8, "never below 8 px");
  const reference = nextBubbleReference(10_000, [9_000, 10_000, 11_000, 1_000_000]);
  assert.ok(reference < 10_000 * 1.2 + 1_000_000 * 0.1, "smoothed");
  assert.ok(nextBubbleReference(10_000, Array.from({ length: 40 }, (_, i) => (i === 39 ? 1_000_000 : 10_000))) < 11_000, "one large print does not resize every bubble");
});

test("K11: trades sit on the receive time (the book's clock); Time & Sales keeps the exchange time; one clock chip", () => {
  const tape = createTradeBuffer(10);
  // SYNTHETIC: received at 1,000,000 but stamped 2.2 s later by the exchange (a PC clock 2.2 s behind).
  tape.push(1_000_000, 100, 1, "buy", 1_002_200);
  assert.equal(tape.times[tape.at(0)], 1_000_000, "placed on receive time");
  assert.equal(tape.exchangeTimes[tape.at(0)], 1_002_200);
  assert.equal(tapeRows(tape)[0].time, 1_002_200, "Time & Sales shows the exchange time");
  // Review: receive − T mixes clock skew and network delay, so the chip names neither as the cause.
  assert.deepEqual(clockChip(-2_200), { state: "offset", text: "Exchange time 2.2 s ahead of this PC (clock or network delay) · trades placed on receive time", title: clockChip(-2_200).title });
  assert.equal(clockChip(1_500).text, "Exchange time 1.5 s behind this PC (clock or network delay) · trades placed on receive time");
  assert.equal(clockChip(120).text, "Clock in sync · offset 0.1 s (incl. network delay)");
  assert.equal(clockChip(null), null);
});

const { createLiveFeed, LIVE_STATUS } = await import("../../apps/web/src/live-feed.mjs");
test("K11 (review): book columns and trades both sit on this PC's receive time, whatever the exchange stamps (E, T); the offset is receive − T", async () => {
  // SYNTHETIC feed: a fake socket and REST snapshot, no network.
  const sockets = [];
  class FakeSocket {
    constructor(url) { this.url = url; sockets.push(this); }
    close() {}
    send() {}
    deliver(data) { this.onmessage?.({ data: JSON.stringify({ stream: "synthetic", data }) }); }
  }
  let resolveSnapshot;
  const fetcher = () => new Promise((resolve) => { resolveSnapshot = (body) => resolve({ ok: true, status: 200, json: async () => body }); });
  const clock = 1_000_000;
  const feed = createLiveFeed({ market: "spot", symbol: "BTCUSDT", WebSocket: FakeSocket, fetch: fetcher, now: () => clock,
    setTimeout: () => 0, clearTimeout: () => {}, onChange: () => {} });
  feed.start();
  sockets[0].onopen();
  sockets[0].deliver({ e: "depthUpdate", E: clock, U: 10, u: 12, b: [["50", "1"]], a: [] });
  resolveSnapshot({ lastUpdateId: 10, bids: [], asks: [["51", "2"]] });
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(feed.state.status, LIVE_STATUS.LIVE);
  // The exchange stamps the book 60 s and the trade 2.2 s ahead of this PC.
  sockets[0].deliver({ e: "depthUpdate", E: clock + 60_000, U: 13, u: 14, b: [["50", "3"]], a: [] });
  sockets[0].deliver({ e: "aggTrade", p: "50.5", q: "2", T: clock + 2_200, m: false });
  const columns = feed.state.columns;
  assert.equal(columns.times[columns.latest()], Math.floor(clock / 250) * 250, "the book column is on receive time, not E");
  const tape = feed.state.tape;
  assert.equal(tape.times[tape.at(tape.count - 1)], clock, "the trade is on receive time");
  assert.equal(tape.exchangeTimes[tape.at(tape.count - 1)], clock + 2_200, "its exchange time is kept for Time & Sales");
  assert.equal(feed.state.clockOffsetMs, -2_200);
  feed.stop();
});
