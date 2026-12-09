// LV1 live order-book sync and feed states. Every message below is a
// SYNTHETIC test message shaped like Binance's public stream payloads; no
// network is used (WebSocket, fetch and timers are fakes).
import assert from "node:assert/strict";
import test from "node:test";
import { bookDiff, bookSnapshot, createBook, topLevels } from "../../apps/web/src/live-book.mjs";
import { backoffDelay, createLiveFeed, klineCandle, liveEndpoints, LIVE_STATUS } from "../../apps/web/src/live-feed.mjs";
import { statusItems } from "../../apps/web/src/status-bar.mjs";
import { liveChipText, liveStatusLine } from "../../apps/web/src/live-view.mjs";

const depth = (U, u, extra = {}) => ({ e: "depthUpdate", E: 1_000, U, u, b: [], a: [], ...extra });

test("spot book: buffered diffs replay over the snapshot; a sequence break is a GAP, never patched", () => {
  const book = createBook("spot");
  bookDiff(book, depth(95, 99));                              // already in the snapshot: dropped
  bookDiff(book, depth(100, 102, { b: [["10.0", "5"]] }));    // straddles lastUpdateId + 1
  assert.equal(book.status, "SYNCING");
  bookSnapshot(book, { lastUpdateId: 100, bids: [["9.0", "1"], ["10.0", "2"]], asks: [["11.0", "3"]] });
  assert.equal(book.status, "LIVE");
  assert.deepEqual(topLevels(book).bids.map((level) => [level.exact, level.quantity]), [["10.0", 5], ["9.0", 1]]);
  bookDiff(book, depth(103, 104, { a: [["11.0", "0"]] }));   // quantity 0 removes the level
  assert.deepEqual(topLevels(book).asks, []);
  assert.equal(bookDiff(book, depth(106, 107)), "GAP", "U must be previous u + 1");
  assert.equal(book.bids.size + book.asks.size, 0, "the book is cleared, not patched");
  assert.equal(bookDiff(book, depth(108, 109)), "GAP", "diffs are ignored until a re-sync");
});

test("USDⓈ-M book: the first diff covers lastUpdateId and later diffs chain on pu", () => {
  const book = createBook("futures");
  bookSnapshot(book, { lastUpdateId: 500, bids: [["100", "1"]], asks: [["101", "1"]] });
  assert.equal(bookDiff(book, depth(490, 505, { pu: 489, b: [["100", "2"]] })), "LIVE");
  assert.equal(bookDiff(book, depth(506, 510, { pu: 505 })), "LIVE");
  assert.equal(bookDiff(book, depth(511, 512, { pu: 509 })), "GAP");
  const stale = createBook("futures");
  bookSnapshot(stale, { lastUpdateId: 500, bids: [], asks: [] });
  assert.equal(bookDiff(stale, depth(520, 530, { pu: 519 })), "GAP", "a snapshot older than the stream is a gap");
});

// Fake transport for the feed.
function harness() {
  const sockets = [];
  const timers = [];
  const fetches = [];
  class FakeSocket {
    constructor(url) { this.url = url; this.closed = false; sockets.push(this); }
    close() { this.closed = true; }
    send(text) { this.sent = text; }
    deliver(data) { this.onmessage?.({ data: JSON.stringify({ stream: "synthetic", data }) }); }
  }
  const fetcher = (url, options) => {
    const call = { url, options };
    call.promise = new Promise((resolve) => { call.resolve = (body) => resolve({ ok: true, status: 200, json: async () => body }); });
    fetches.push(call);
    return call.promise;
  };
  let clock = 1_000_000;
  const changes = [];
  const feed = createLiveFeed({
    market: "spot", symbol: "BTCUSDT", WebSocket: FakeSocket, fetch: fetcher, now: () => clock,
    setTimeout: (fn, ms) => { timers.push({ fn, ms }); return timers.length; }, clearTimeout: () => {},
    onChange: (state) => changes.push(state.status),
  });
  return { feed, sockets, timers, fetches, changes, tick: (ms) => { clock += ms; } };
}
const settle = () => new Promise((resolve) => setImmediate(resolve));

test("feed: connect → snapshot → LIVE; a sequence gap shows GAP and re-syncs from a new snapshot", async () => {
  const { feed, sockets, fetches, changes } = harness();
  assert.deepEqual(liveEndpoints("spot", "BTCUSDT"), {
    stream: "wss://stream.binance.com:9443/stream?streams=btcusdt@aggTrade/btcusdt@depth@100ms",
    sockets: ["wss://stream.binance.com:9443/stream?streams=btcusdt@aggTrade/btcusdt@depth@100ms"],
    klineSocket: null,
    depth: "https://api.binance.com/api/v3/depth?symbol=BTCUSDT&limit=1000",
    klines: null,
  });
  // USDⓈ-M: trades, mark price and forced orders on /market; the book on /public;
  // klines on their own /market socket (#613 F3: swapped without reconnecting).
  assert.deepEqual(liveEndpoints("futures", "BTCUSDT", "1m").sockets, [
    "wss://fstream.binance.com/market/stream?streams=btcusdt@aggTrade/btcusdt@markPrice@1s/btcusdt@forceOrder",
    "wss://fstream.binance.com/public/stream?streams=btcusdt@depth@100ms",
  ]);
  assert.equal(liveEndpoints("futures", "BTCUSDT", "1m").klineSocket, "wss://fstream.binance.com/market/stream?streams=btcusdt@kline_1m");
  feed.start();
  assert.equal(feed.state.status, LIVE_STATUS.CONNECTING);
  sockets[0].onopen();
  assert.equal(feed.state.status, LIVE_STATUS.SYNCING);
  assert.equal(fetches[0].options.method, "GET");
  assert.equal(fetches[0].options.credentials, "omit", "no cookies or keys are sent");
  sockets[0].deliver(depth(10, 12, { b: [["50", "1"]] }));
  fetches[0].resolve({ lastUpdateId: 10, bids: [], asks: [["51", "2"]] });
  await settle();
  assert.equal(feed.state.status, LIVE_STATUS.LIVE);
  sockets[0].deliver({ e: "aggTrade", p: "50.5", q: "2", T: 1, m: false });
  sockets[0].deliver({ e: "aggTrade", p: "50.4", q: "0.5", T: 2, m: true });
  assert.equal(feed.state.cvd, 1.5, "CVD since connect: buys minus sells");
  sockets[0].deliver(depth(20, 21));
  assert.equal(feed.state.status, LIVE_STATUS.GAP);
  assert.equal(feed.state.book.bids.size, 0, "nothing is drawn across the gap");
  assert.equal(fetches.length, 2, "a new snapshot is requested");
  sockets[0].deliver(depth(22, 25));
  assert.equal(feed.state.status, LIVE_STATUS.GAP, "GAP stays until the book is live again");
  fetches[1].resolve({ lastUpdateId: 23, bids: [["49", "1"]], asks: [] });
  await settle();
  assert.equal(feed.state.status, LIVE_STATUS.LIVE);
  assert.ok(changes.includes(LIVE_STATUS.GAP));
  feed.stop();
  assert.equal(feed.state.status, LIVE_STATUS.OFF);
  assert.equal(sockets[0].closed, true);
  assert.equal(sockets[0].sent, undefined, "the feed never sends anything upstream");
});

test("feed: a dropped connection shows DISCONNECTED and reconnects with backoff, starting a fresh view", () => {
  const { feed, sockets, timers, tick } = harness();
  feed.start();
  sockets[0].onopen();
  sockets[0].deliver({ e: "aggTrade", p: "1", q: "3", T: 1, m: false });
  sockets[0].onclose();
  assert.equal(feed.state.status, LIVE_STATUS.DISCONNECTED);
  assert.equal(timers[0].ms, 1000);
  assert.match(liveStatusLine(feed.state, 1_000_000), /^DISCONNECTED \(connection closed\) · reconnecting in 1s$/);
  assert.equal(liveChipText(feed.state.status), "○ Live view: DISCONNECTED");
  timers[0].fn();
  assert.equal(sockets.length, 2);
  assert.equal(feed.state.cvd, 0, "CVD restarts at the new connection");
  sockets[1].onclose();
  assert.equal(timers[1].ms, 2000, "backoff doubles while the connection keeps failing");
  tick(2000);
  timers[1].fn();
  sockets[2].onopen();
  assert.equal(feed.state.attempt, 0, "a successful open resets the backoff");
  assert.deepEqual([0, 1, 2, 5, 9].map(backoffDelay), [1000, 2000, 4000, 30000, 30000]);
  assert.equal(liveChipText(LIVE_STATUS.LIVE), "● Live view: connected");
  assert.throws(() => liveEndpoints("spot", "btc/usdt?x=1"), /plain exchange symbol/);
  feed.stop();
});

test("live candles: REST history after the last validated close, the kline stream and trades move the forming candle; footprint since connect", async () => {
  const sockets = [];
  const fetches = [];
  class FakeSocket { constructor(url) { this.url = url; sockets.push(this); } close() {} deliver(data) { this.onmessage?.({ data: JSON.stringify({ stream: "synthetic", data }) }); } }
  const H = 3_600_000;
  const T0 = Date.UTC(2026, 11, 4, 0);
  const fetcher = async (url) => { fetches.push(url); return { ok: true, json: async () => url.includes("/klines") ? [
    [T0, "100", "110", "95", "105", "10", T0 + H - 1], [T0 + H, "105", "108", "104", "106", "4", T0 + 2 * H - 1]] : { lastUpdateId: 1, bids: [["99", "1"]], asks: [["101", "1"]] } }; };
  const feed = createLiveFeed({ market: "spot", symbol: "BTCUSDT", interval: "1h", since: T0, WebSocket: FakeSocket, fetch: fetcher,
    now: () => T0 + H + 60_000, setTimeout: () => 0, clearTimeout: () => {} });
  assert.match(feed.endpoints.klineSocket, /btcusdt@kline_1h$/);
  feed.start();
  sockets[0].onopen();
  await new Promise((resolve) => setImmediate(resolve));
  assert.ok(fetches.some((url) => url === `https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=1h&startTime=${T0}&limit=1000`));
  assert.deepEqual([...feed.state.candles.values()].map((candle) => [candle.close, candle.closed]), [[105, true], [106, false]]);
  // SYNTHETIC trades: a buy at 107.5 and a sell, inside the forming candle.
  sockets[0].deliver({ e: "aggTrade", p: "107.5", q: "2", T: T0 + H + 61_000, m: false });
  sockets[0].deliver({ e: "aggTrade", p: "103", q: "0.5", T: T0 + H + 62_000, m: true });
  const forming = [...feed.state.candles.values()].at(-1);
  assert.deepEqual([forming.close, forming.high, forming.low], [103, 108, 103]);
  assert.deepEqual(Object.fromEntries(feed.state.footprint.get(T0 + H)), { "107.5": { bid: 0, ask: 2 }, 103: { bid: 0.5, ask: 0 } });
  // The kline stream replaces it; a new candle starts at the close.
  sockets[0].deliver({ e: "kline", k: { t: T0 + 2 * H, T: T0 + 3 * H - 1, o: "106", h: "106", l: "106", c: "106", v: "0.1", x: false } });
  assert.equal(feed.state.candles.size, 3);
  assert.equal(klineCandle({ t: 1, T: 2, o: "x" }), null, "malformed klines are dropped, never patched");
  feed.stop();
});

test("status bar: live values are labelled LIVE — not validated; DATA keeps the snapshot quality", () => {
  const candle = { exact: { close: "106.5" }, volume: 4.25, closed: false };
  const items = statusItems({ snapshot: null, market: "spot", live: { candle, delta: -1.5, cvd: 2, spread: 0.01 } });
  assert.deepEqual(items.map((item) => [item.key, item.value, item.state]), [
    ["price", "106.50", "live"], ["bar-vol", "4.2500", "live"], ["bar-delta", "−1.5000", "live"], ["cvd", "+2.0000", "live"], ["spread", "0.010000", "live"], ["data", "no snapshot", "error"]]);
  assert.match(items[0].title, /LIVE — not validated/);
});
