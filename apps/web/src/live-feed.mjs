// LV1 live feed: the browser reads Binance PUBLIC market streams for the
// symbol on screen (no keys, no account, read-only). It is a display-only
// "live view — not evidence": nothing here is sent to the backend, the
// signal engine or the journal, and nothing is interpolated across a gap.
// WebSocket, fetch and timers are injected so tests use labelled synthetic
// messages and never touch the network.
import { BOOK_STATUS, bookDiff, bookSnapshot, createBook, resetBook } from "./live-book.mjs";
import { createColumnBuffer, createTradeBuffer } from "./bookmap-data.mjs";

export const LIVE_STATUS = Object.freeze({
  OFF: "OFF", CONNECTING: "CONNECTING", SYNCING: "SYNCING", LIVE: "LIVE", GAP: "GAP", DISCONNECTED: "DISCONNECTED",
});
export const LIVE_LABEL = "Live view — not evidence";

// Spot serves trades and the book on one socket. USDⓈ-M splits them: the
// /market path carries trades, mark price and forced orders, and the /public
// path carries the order book. Klines (#613 F3) have their own socket, so a
// timeframe or layout change swaps only that socket: the trade and book
// streams, and everything drawn since connect, keep running.
const ENDPOINTS = Object.freeze({
  spot: Object.freeze({
    sockets: (symbol) => [{ base: "wss://stream.binance.com:9443/stream?streams=", streams: [`${symbol}@aggTrade`, `${symbol}@depth@100ms`] }],
    kline: "wss://stream.binance.com:9443/stream?streams=",
    rest: "https://api.binance.com/api/v3",
  }),
  futures: Object.freeze({
    sockets: (symbol) => [
      { base: "wss://fstream.binance.com/market/stream?streams=", streams: [`${symbol}@aggTrade`, `${symbol}@markPrice@1s`, `${symbol}@forceOrder`] },
      { base: "wss://fstream.binance.com/public/stream?streams=", streams: [`${symbol}@depth@100ms`] },
    ],
    kline: "wss://fstream.binance.com/market/stream?streams=",
    rest: "https://fapi.binance.com/fapi/v1",
  }),
});
export const KLINE_INTERVALS = Object.freeze(["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w", "1M"]);

// interval (optional) adds the kline socket and the REST kline history.
export function liveEndpoints(market, symbol, interval = null) {
  const venue = ENDPOINTS[market === "futures" ? "futures" : "spot"];
  const name = String(symbol ?? "").toLowerCase();
  if (!/^[a-z0-9]{2,20}$/.test(name)) throw new Error("Live view needs a plain exchange symbol.");
  const kline = KLINE_INTERVALS.includes(interval) ? interval : null;
  const sockets = venue.sockets(name).map((item) => `${item.base}${item.streams.join("/")}`);
  return {
    stream: sockets[0],
    sockets,
    klineSocket: kline ? `${venue.kline}${name}@kline_${kline}` : null,
    depth: `${venue.rest}/depth?symbol=${name.toUpperCase()}&limit=1000`,
    klines: kline ? (since) => `${venue.rest}/klines?symbol=${name.toUpperCase()}&interval=${kline}${Number.isFinite(since) ? `&startTime=${since}` : ""}&limit=${Number.isFinite(since) ? 1000 : 300}` : null,
  };
}

// 1s, 2s, 4s … capped at 30s.
export function backoffDelay(attempt) {
  return Math.min(30_000, 1000 * 2 ** Math.max(0, attempt));
}

// Binance kline open time for a trade time (UTC grid; weeks start Monday).
const UNIT_MS = Object.freeze({ m: 60_000, h: 3_600_000, d: 86_400_000, w: 604_800_000 });
export function intervalOpen(time, interval) {
  const match = /^(\d+)([mhdw])$/.exec(String(interval ?? ""));
  if (!match) return null;
  const size = Number(match[1]) * UNIT_MS[match[2]];
  const offset = match[2] === "w" ? 4 * UNIT_MS.d : match[2] === "d" && match[1] === "3" ? UNIT_MS.d : 0; // Mondays; 3d on epoch + 1 day (the API's grid)
  return Math.floor((time - offset) / size) * size + offset;
}

// 30 minutes of trade objects (CVD, delta, status bar); the Bookmap keeps 60
// minutes of 250 ms book columns and trades in typed arrays (#614 B1), and the
// footprint keeps per-minute cells since connect (#614 B5).
export const KEEP_MS = 30 * 60_000;
const KEEP_TRADES = 200_000;
const KEEP_LIQUIDATIONS = 50;
const KEEP_CANDLES = 1000;
export const KEEP_MINUTE_CELLS = 24 * 60;

// A display candle from a Binance kline (REST array or stream object).
export function klineCandle(raw) {
  const k = Array.isArray(raw) ? { t: raw[0], o: raw[1], h: raw[2], l: raw[3], c: raw[4], v: raw[5], T: raw[6], x: true } : raw;
  const fields = ["o", "h", "l", "c", "v"].map((key) => Number(k?.[key]));
  if (!Number.isInteger(k?.t) || !Number.isInteger(k?.T) || fields.some((value) => !Number.isFinite(value))) return null;
  const [open, high, low, close, volume] = fields;
  return { openTime: k.t, closeTime: k.T, open, high, low, close, volume, exact: { open: String(k.o), high: String(k.h), low: String(k.l), close: String(k.c), volume: String(k.v) }, closed: Boolean(k.x) };
}

// The live book as numeric [price, quantity] levels (the full book: REST
// snapshot plus @depth diffs).
export function bookLevels(book) {
  const side = (map) => {
    const out = [];
    for (const [price, quantity] of map) out.push([Number(price), Number(quantity)]);
    return out;
  };
  return { bids: side(book.bids), asks: side(book.asks) };
}

export function createLiveFeed({ market, symbol, interval = null, since = null, WebSocket: Socket = globalThis.WebSocket, fetch: fetcher = globalThis.fetch,
  setTimeout: later = globalThis.setTimeout, clearTimeout: cancel = globalThis.clearTimeout, now = () => Date.now(), onChange = () => {} }) {
  let endpoints = liveEndpoints(market, symbol, interval);
  const state = {
    market: market === "futures" ? "futures" : "spot",
    symbol: String(symbol).toUpperCase(),
    status: LIVE_STATUS.OFF,
    reason: null,
    connectedAt: null,
    retryAt: null,
    attempt: 0,
    book: createBook(market),
    trades: [],
    cvd: 0,
    cvdPoints: [],
    deltaSeconds: new Map(),
    markPrice: null,
    fundingRate: null,
    liquidations: [],
    // #614 B1: 250 ms book columns and trades (typed arrays, 60 minutes).
    columns: createColumnBuffer(),
    tape: createTradeBuffer(),
    clockOffsetMs: null,
    bookVersion: 0,
    gaps: 0,
    interval: endpoints.klines ? interval : null,
    since,
    candles: new Map(),
    candleVersion: 0,
    // #614 B5: per-minute cells since connect; footprint = them on the interval grid.
    minuteCells: new Map(),
    footprint: new Map(),
    klineError: null,
  };
  let sockets = [];
  let klineSocket = null;
  let retryTimer = null;
  let snapshotRequest = 0;
  let klineRequest = 0;
  let stopped = true;

  const emit = () => onChange(state);
  const setStatus = (status, reason = null) => {
    state.status = status;
    state.reason = reason;
    emit();
  };
  const connected = () => [LIVE_STATUS.SYNCING, LIVE_STATUS.LIVE, LIVE_STATUS.GAP].includes(state.status);

  const requestSnapshot = async () => {
    const request = ++snapshotRequest;
    try {
      const response = await fetcher(endpoints.depth, { method: "GET", credentials: "omit", cache: "no-store" });
      if (!response.ok) throw new Error(`depth snapshot HTTP ${response.status}`);
      const body = await response.json();
      if (stopped || request !== snapshotRequest) return;
      bookSnapshot(state.book, body);
      afterBook();
    } catch (error) {
      if (stopped || request !== snapshotRequest) return;
      // No book without a snapshot: drop the connection and retry with backoff.
      disconnect(`order-book snapshot failed: ${error.message}`);
    }
  };

  // Kline history (display only): from the last validated close, or recent.
  const requestKlines = async () => {
    if (!endpoints.klines) return;
    const request = ++klineRequest;
    const wanted = state.interval;
    try {
      const response = await fetcher(endpoints.klines(Number.isFinite(state.since) ? state.since : undefined), { method: "GET", credentials: "omit", cache: "no-store" });
      if (!response.ok) throw new Error(`klines HTTP ${response.status}`);
      const rows = await response.json();
      if (stopped || request !== klineRequest || wanted !== state.interval || !Array.isArray(rows)) return;
      for (const row of rows) {
        const candle = klineCandle(row);
        if (!candle) continue;
        candle.closed = candle.closeTime < now();
        const held = state.candles.get(candle.openTime);
        if (!held || held.closed || candle.closed) state.candles.set(candle.openTime, candle);
      }
      trimCandles();
      state.klineError = null;
    } catch (error) {
      if (request !== klineRequest) return;
      state.klineError = error.message;
    }
    state.candleVersion += 1;
    emit();
  };
  const trimCandles = () => {
    const keys = [...state.candles.keys()].sort((a, b) => a - b);
    for (const key of keys.slice(0, Math.max(0, keys.length - KEEP_CANDLES))) state.candles.delete(key);
    state.candles = new Map([...state.candles].sort((a, b) => a[0] - b[0]));
  };

  const afterBook = () => {
    if (state.book.status === BOOK_STATUS.GAP) {
      state.gaps += 1;
      setStatus(LIVE_STATUS.GAP, state.book.reason);
      resetBook(state.book);
      void requestSnapshot();
      return;
    }
    const status = state.book.status === BOOK_STATUS.LIVE ? LIVE_STATUS.LIVE : LIVE_STATUS.SYNCING;
    // GAP stays on screen until the re-synced book is live again.
    if (status === LIVE_STATUS.SYNCING && state.status === LIVE_STATUS.GAP) return;
    if (status !== state.status) setStatus(status);
  };

  // #614 B1: one book column per 250 ms slot from the full live book.
  const sampleBook = (time) => {
    if (state.book.status !== BOOK_STATUS.LIVE) return;
    const { bids, asks } = bookLevels(state.book);
    if (state.columns.push(time, bids, asks)) state.bookVersion += 1;
  };

  // #614 B5: trades go into per-minute cells (kept since connect) and into
  // the footprint candle of the interval on screen; a timeframe change
  // re-buckets the minute cells, so no candle loses its cells.
  const addCell = (map, open, exactPrice, side, quantity) => {
    const cells = map.get(open) ?? new Map();
    const cell = cells.get(exactPrice) ?? { bid: 0, ask: 0 };
    if (side === "buy") cell.ask += quantity; else cell.bid += quantity;
    cells.set(exactPrice, cell);
    map.set(open, cells);
  };
  const footprintOpen = (time) => {
    const open = intervalOpen(time, state.interval);
    if (open !== null) return open;
    return [...state.candles.values()].find((candle) => candle.openTime <= time && time <= candle.closeTime)?.openTime ?? null;
  };
  const addToFootprint = (trade, exactPrice) => {
    const minute = Math.floor(trade.time / 60_000) * 60_000;
    addCell(state.minuteCells, minute, exactPrice, trade.side, trade.quantity);
    if (state.minuteCells.size > KEEP_MINUTE_CELLS) state.minuteCells.delete(state.minuteCells.keys().next().value);
    const open = footprintOpen(trade.time);
    if (open !== null) addCell(state.footprint, open, exactPrice, trade.side, trade.quantity);
  };
  const rebuildFootprint = () => {
    state.footprint = rebucketMinuteCells(state.minuteCells, state.interval);
  };

  const onTrade = (data) => {
    const price = Number(data.p);
    const quantity = Number(data.q);
    if (!Number.isFinite(price) || !Number.isFinite(quantity)) return;
    const time = Number(data.T) || now();
    const side = data.m ? "sell" : "buy"; // buyer is maker → the aggressor sold
    const signed = side === "buy" ? quantity : -quantity;
    const trade = { time, price, quantity, side, exact: String(data.p) };
    state.trades.push(trade);
    while (state.trades.length > KEEP_TRADES || state.trades[0].time < time - KEEP_MS) state.trades.shift();
    // #663 K11: the Bookmap tape is placed on receive time, the book's clock;
    // the exchange time T is kept for Time & Sales. The smoothed offset
    // (receive − T) says how far the PC clock is from the exchange's.
    const received = now();
    if (Number(data.T)) {
      const sample = received - Number(data.T);
      state.clockOffsetMs = state.clockOffsetMs === null ? sample : state.clockOffsetMs * 0.95 + sample * 0.05;
    }
    state.tape.push(received, price, quantity, side, time);
    state.cvd += signed;
    state.cvdPoints.push({ time, value: state.cvd });
    while (state.cvdPoints.length > KEEP_TRADES || state.cvdPoints[0].time < time - KEEP_MS) state.cvdPoints.shift();
    // Footprint since connect: bid (sell aggressor) and ask (buy aggressor) volume per exact price.
    addToFootprint(trade, trade.exact);
    // Tick-by-tick: the forming candle follows each trade until the next kline message.
    // O(1) on the interval grid (a burst of trades must not copy every candle).
    const gridOpen = intervalOpen(time, state.interval);
    const onGrid = gridOpen === null ? null : state.candles.get(gridOpen);
    const forming = onGrid && onGrid.openTime <= time && time <= onGrid.closeTime ? onGrid
      : gridOpen !== null ? null : [...state.candles.values()].reverse().find((candle) => candle.openTime <= time && time <= candle.closeTime);
    if (forming && !forming.closed) {
      forming.close = price;
      forming.exact.close = String(data.p);
      forming.high = Math.max(forming.high, price);
      forming.low = Math.min(forming.low, price);
      state.candleVersion += 1;
    }
    const second = Math.floor(time / 1000);
    state.deltaSeconds.set(second, (state.deltaSeconds.get(second) ?? 0) + signed);
    for (const key of state.deltaSeconds.keys()) {
      if (key < second - KEEP_MS / 1000) state.deltaSeconds.delete(key); else break;
    }
  };

  const onMessage = (raw) => {
    let message;
    try {
      message = JSON.parse(typeof raw === "string" ? raw : String(raw));
    } catch {
      return;
    }
    const data = message?.data ?? message;
    if (data?.e === "depthUpdate") {
      bookDiff(state.book, data);
      afterBook();
      // #663 K11 (review): the book columns use this PC's receive time, as the
      // trades do, so book, trades and the "now" edge share one clock.
      sampleBook(now());
    } else if (data?.e === "aggTrade") {
      onTrade(data);
    } else if (data?.e === "kline" && data.k) {
      // Only the interval on screen (a late message from a swapped socket is dropped).
      if (data.k.i && data.k.i !== state.interval) return;
      const candle = klineCandle(data.k);
      if (candle) {
        state.candles.set(candle.openTime, candle);
        if (state.candles.size > KEEP_CANDLES || [...state.candles.keys()].at(-1) !== candle.openTime) trimCandles();
        state.candleVersion += 1;
      }
    } else if (data?.e === "markPriceUpdate") {
      state.markPrice = data.p ?? null;
      state.fundingRate = data.r ?? null;
    } else if (data?.e === "forceOrder" && data.o) {
      state.liquidations.unshift({ time: Number(data.o.T) || now(), side: data.o.S, price: data.o.ap ?? data.o.p, quantity: data.o.q });
      state.liquidations.length = Math.min(state.liquidations.length, KEEP_LIQUIDATIONS);
    }
    emit();
  };

  const closeSocket = (socket) => {
    if (!socket) return;
    socket.onopen = socket.onmessage = socket.onclose = socket.onerror = null;
    try { socket.close(); } catch { /* already closed */ }
  };
  // The kline socket for the interval on screen (opened once the feed is up).
  const openKlines = () => {
    closeSocket(klineSocket);
    klineSocket = null;
    if (stopped || !endpoints.klineSocket) return;
    try {
      klineSocket = new Socket(endpoints.klineSocket);
    } catch (error) {
      disconnect(error.message);
      return;
    }
    klineSocket.onmessage = (event) => onMessage(event.data);
    klineSocket.onerror = () => {};
    klineSocket.onclose = () => disconnect("connection closed");
    void requestKlines();
  };

  function disconnect(reason) {
    for (const old of sockets) closeSocket(old);
    sockets = [];
    closeSocket(klineSocket);
    klineSocket = null;
    snapshotRequest += 1;
    klineRequest += 1;
    if (stopped) return;
    const delay = backoffDelay(state.attempt);
    state.attempt += 1;
    state.retryAt = now() + delay;
    setStatus(LIVE_STATUS.DISCONNECTED, reason);
    retryTimer = later(() => { retryTimer = null; connect(); }, delay);
  }

  function connect() {
    if (stopped) return;
    // Every (re)connection starts a fresh view: CVD and the book count from here.
    resetBook(state.book);
    state.trades = [];
    state.cvd = 0;
    state.cvdPoints = [];
    state.deltaSeconds = new Map();
    state.columns = createColumnBuffer();
    state.tape = createTradeBuffer();
    state.clockOffsetMs = null;
    state.minuteCells = new Map();
    state.footprint = new Map();
    state.retryAt = null;
    setStatus(LIVE_STATUS.CONNECTING);
    try {
      sockets = endpoints.sockets.map((url) => new Socket(url));
    } catch (error) {
      disconnect(error.message);
      return;
    }
    // Connected once every socket is open; any socket closing is a disconnect.
    let opened = 0;
    for (const socket of sockets) {
      socket.onopen = () => {
        opened += 1;
        if (opened < sockets.length) return;
        state.attempt = 0;
        state.connectedAt = now();
        setStatus(LIVE_STATUS.SYNCING);
        void requestSnapshot();
        openKlines();
      };
      socket.onmessage = (event) => onMessage(event.data);
      socket.onerror = () => {};
      socket.onclose = () => disconnect("connection closed");
    }
  }

  return {
    state,
    get endpoints() { return endpoints; },
    start() {
      if (!stopped) return;
      stopped = false;
      state.attempt = 0;
      connect();
    },
    // #613 F3: a new candle interval (layout or timeframe change) keeps the
    // connection, the book, the trades and "since connect"; only the kline
    // socket and the candles change, and the footprint is re-bucketed from
    // the trades already received (nothing before connect is drawn).
    setInterval(next = null, nextSince = null) {
      const kline = KLINE_INTERVALS.includes(next) ? next : null;
      if (kline === state.interval && nextSince === state.since) return;
      const intervalChanged = kline !== state.interval;
      endpoints = liveEndpoints(market, symbol, kline);
      state.interval = kline;
      state.since = nextSince;
      state.candles = new Map();
      state.klineError = null;
      state.candleVersion += 1;
      if (intervalChanged) rebuildFootprint();
      if (connected()) openKlines(); else klineRequest += 1;
      emit();
    },
    stop() {
      stopped = true;
      if (retryTimer) cancel(retryTimer);
      retryTimer = null;
      disconnect(null);
      state.status = LIVE_STATUS.OFF;
      state.reason = null;
      emit();
    },
  };
}

// #614 B5: per-minute footprint cells summed onto an interval's candle grid.
export function rebucketMinuteCells(minuteCells, interval) {
  const footprint = new Map();
  for (const [minute, cells] of minuteCells) {
    const open = intervalOpen(minute, interval);
    if (open === null) continue;
    const target = footprint.get(open) ?? new Map();
    for (const [price, cell] of cells) {
      const sum = target.get(price) ?? { bid: 0, ask: 0 };
      sum.bid += cell.bid;
      sum.ask += cell.ask;
      target.set(price, sum);
    }
    footprint.set(open, target);
  }
  return footprint;
}
