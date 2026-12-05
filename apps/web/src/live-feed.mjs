// LV1 live feed: the browser reads Binance PUBLIC market streams for the
// symbol on screen (no keys, no account, read-only). It is a display-only
// "live view — not evidence": nothing here is sent to the backend, the
// signal engine or the journal, and nothing is interpolated across a gap.
// WebSocket, fetch and timers are injected so tests use labelled synthetic
// messages and never touch the network.
import { BOOK_STATUS, bookDiff, bookSnapshot, createBook, resetBook, topLevels } from "./live-book.mjs";

export const LIVE_STATUS = Object.freeze({
  OFF: "OFF", CONNECTING: "CONNECTING", SYNCING: "SYNCING", LIVE: "LIVE", GAP: "GAP", DISCONNECTED: "DISCONNECTED",
});
export const LIVE_LABEL = "Live view — not evidence";

// Spot serves every stream on one socket. USDⓈ-M now splits them: the
// /market path carries trades, klines, mark price and forced orders, and the
// /public path carries the order book.
const ENDPOINTS = Object.freeze({
  spot: Object.freeze({
    sockets: (symbol, kline) => [{ base: "wss://stream.binance.com:9443/stream?streams=",
      streams: [`${symbol}@aggTrade`, `${symbol}@depth@100ms`, ...(kline ? [`${symbol}@kline_${kline}`] : [])] }],
    rest: "https://api.binance.com/api/v3",
  }),
  futures: Object.freeze({
    sockets: (symbol, kline) => [
      { base: "wss://fstream.binance.com/market/stream?streams=",
        streams: [`${symbol}@aggTrade`, `${symbol}@markPrice@1s`, `${symbol}@forceOrder`, ...(kline ? [`${symbol}@kline_${kline}`] : [])] },
      { base: "wss://fstream.binance.com/public/stream?streams=", streams: [`${symbol}@depth@100ms`] },
    ],
    rest: "https://fapi.binance.com/fapi/v1",
  }),
});
export const KLINE_INTERVALS = Object.freeze(["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w", "1M"]);

// interval (optional) adds the kline stream and the REST kline history.
export function liveEndpoints(market, symbol, interval = null) {
  const venue = ENDPOINTS[market === "futures" ? "futures" : "spot"];
  const name = String(symbol ?? "").toLowerCase();
  if (!/^[a-z0-9]{2,20}$/.test(name)) throw new Error("Live view needs a plain exchange symbol.");
  const kline = KLINE_INTERVALS.includes(interval) ? interval : null;
  const sockets = venue.sockets(name, kline).map((item) => `${item.base}${item.streams.join("/")}`);
  return {
    stream: sockets[0],
    sockets,
    depth: `${venue.rest}/depth?symbol=${name.toUpperCase()}&limit=1000`,
    klines: kline ? (since) => `${venue.rest}/klines?symbol=${name.toUpperCase()}&interval=${kline}${Number.isFinite(since) ? `&startTime=${since}` : ""}&limit=${Number.isFinite(since) ? 1000 : 300}` : null,
  };
}

// 1s, 2s, 4s … capped at 30s.
export function backoffDelay(attempt) {
  return Math.min(30_000, 1000 * 2 ** Math.max(0, attempt));
}

const KEEP_TRADES = 4000;
const KEEP_SECONDS = 600;
const KEEP_LIQUIDATIONS = 50;
const KEEP_COLUMNS = 1800;
const KEEP_CANDLES = 1000;

// A display candle from a Binance kline (REST array or stream object).
export function klineCandle(raw) {
  const k = Array.isArray(raw) ? { t: raw[0], o: raw[1], h: raw[2], l: raw[3], c: raw[4], v: raw[5], T: raw[6], x: true } : raw;
  const fields = ["o", "h", "l", "c", "v"].map((key) => Number(k?.[key]));
  if (!Number.isInteger(k?.t) || !Number.isInteger(k?.T) || fields.some((value) => !Number.isFinite(value))) return null;
  const [open, high, low, close, volume] = fields;
  return { openTime: k.t, closeTime: k.T, open, high, low, close, volume, exact: { open: String(k.o), high: String(k.h), low: String(k.l), close: String(k.c), volume: String(k.v) }, closed: Boolean(k.x) };
}

export function createLiveFeed({ market, symbol, interval = null, since = null, WebSocket: Socket = globalThis.WebSocket, fetch: fetcher = globalThis.fetch,
  setTimeout: later = globalThis.setTimeout, clearTimeout: cancel = globalThis.clearTimeout, now = () => Date.now(), onChange = () => {} }) {
  const endpoints = liveEndpoints(market, symbol, interval);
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
    heatmap: [],
    gaps: 0,
    interval: endpoints.klines ? interval : null,
    candles: new Map(),
    candleVersion: 0,
    footprint: new Map(),
    klineError: null,
  };
  let sockets = [];
  let retryTimer = null;
  let snapshotRequest = 0;
  let stopped = true;

  const emit = () => onChange(state);
  const setStatus = (status, reason = null) => {
    state.status = status;
    state.reason = reason;
    emit();
  };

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
    try {
      const response = await fetcher(endpoints.klines(Number.isFinite(since) ? since + 1 : undefined), { method: "GET", credentials: "omit", cache: "no-store" });
      if (!response.ok) throw new Error(`klines HTTP ${response.status}`);
      const rows = await response.json();
      if (stopped || !Array.isArray(rows)) return;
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

  // A heatmap column: the resting size at the best levels, once a second.
  const sampleBook = (time) => {
    if (state.book.status !== BOOK_STATUS.LIVE) return;
    const second = Math.floor(time / 1000);
    if (state.heatmap.at(-1)?.second === second) return;
    state.heatmap.push({ second, ...topLevels(state.book, 40) });
    if (state.heatmap.length > KEEP_COLUMNS) state.heatmap.shift();
  };

  const onTrade = (data) => {
    const price = Number(data.p);
    const quantity = Number(data.q);
    if (!Number.isFinite(price) || !Number.isFinite(quantity)) return;
    const time = Number(data.T) || now();
    const side = data.m ? "sell" : "buy"; // buyer is maker → the aggressor sold
    const signed = side === "buy" ? quantity : -quantity;
    state.trades.push({ time, price, quantity, side });
    if (state.trades.length > KEEP_TRADES) state.trades.shift();
    state.cvd += signed;
    state.cvdPoints.push({ time, value: state.cvd });
    if (state.cvdPoints.length > KEEP_TRADES) state.cvdPoints.shift();
    // Footprint since connect: bid (sell aggressor) and ask (buy aggressor) volume per exact price.
    const forming = [...state.candles.values()].findLast?.((candle) => candle.openTime <= time && time <= candle.closeTime)
      ?? [...state.candles.values()].reverse().find((candle) => candle.openTime <= time && time <= candle.closeTime);
    if (forming) {
      const cells = state.footprint.get(forming.openTime) ?? new Map();
      const cell = cells.get(data.p) ?? { bid: 0, ask: 0 };
      if (side === "buy") cell.ask += quantity; else cell.bid += quantity;
      cells.set(data.p, cell);
      state.footprint.set(forming.openTime, cells);
      // Tick-by-tick: the forming candle follows each trade until the next kline message.
      if (!forming.closed) {
        forming.close = price;
        forming.exact.close = String(data.p);
        forming.high = Math.max(forming.high, price);
        forming.low = Math.min(forming.low, price);
        state.candleVersion += 1;
      }
    }
    const second = Math.floor(time / 1000);
    state.deltaSeconds.set(second, (state.deltaSeconds.get(second) ?? 0) + signed);
    for (const key of state.deltaSeconds.keys()) {
      if (key < second - KEEP_SECONDS) state.deltaSeconds.delete(key); else break;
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
      sampleBook(Number(data.E) || now());
    } else if (data?.e === "aggTrade") {
      onTrade(data);
    } else if (data?.e === "kline" && data.k) {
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

  function disconnect(reason) {
    for (const old of sockets) {
      old.onopen = old.onmessage = old.onclose = old.onerror = null;
      try { old.close(); } catch { /* already closed */ }
    }
    sockets = [];
    snapshotRequest += 1;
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
    state.heatmap = [];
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
        void requestKlines();
      };
      socket.onmessage = (event) => onMessage(event.data);
      socket.onerror = () => {};
      socket.onclose = () => disconnect("connection closed");
    }
  }

  return {
    state,
    endpoints,
    start() {
      if (!stopped) return;
      stopped = false;
      state.attempt = 0;
      connect();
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
