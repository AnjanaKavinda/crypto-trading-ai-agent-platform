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

const ENDPOINTS = Object.freeze({
  spot: Object.freeze({
    stream: (symbol) => `wss://stream.binance.com:9443/stream?streams=${symbol}@aggTrade/${symbol}@depth@100ms`,
    depth: (symbol) => `https://api.binance.com/api/v3/depth?symbol=${symbol.toUpperCase()}&limit=1000`,
  }),
  futures: Object.freeze({
    stream: (symbol) => `wss://fstream.binance.com/stream?streams=${symbol}@aggTrade/${symbol}@depth@100ms/${symbol}@markPrice@1s/${symbol}@forceOrder`,
    depth: (symbol) => `https://fapi.binance.com/fapi/v1/depth?symbol=${symbol.toUpperCase()}&limit=1000`,
  }),
});

export function liveEndpoints(market, symbol) {
  const venue = ENDPOINTS[market === "futures" ? "futures" : "spot"];
  const name = String(symbol ?? "").toLowerCase();
  if (!/^[a-z0-9]{2,20}$/.test(name)) throw new Error("Live view needs a plain exchange symbol.");
  return { stream: venue.stream(name), depth: venue.depth(name) };
}

// 1s, 2s, 4s … capped at 30s.
export function backoffDelay(attempt) {
  return Math.min(30_000, 1000 * 2 ** Math.max(0, attempt));
}

const KEEP_TRADES = 4000;
const KEEP_SECONDS = 600;
const KEEP_LIQUIDATIONS = 50;
const KEEP_COLUMNS = 240;

export function createLiveFeed({ market, symbol, WebSocket: Socket = globalThis.WebSocket, fetch: fetcher = globalThis.fetch,
  setTimeout: later = globalThis.setTimeout, clearTimeout: cancel = globalThis.clearTimeout, now = () => Date.now(), onChange = () => {} }) {
  const endpoints = liveEndpoints(market, symbol);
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
  };
  let socket = null;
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
    state.heatmap.push({ second, ...topLevels(state.book, 60) });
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
    if (socket) {
      const old = socket;
      socket = null;
      old.onopen = old.onmessage = old.onclose = old.onerror = null;
      try { old.close(); } catch { /* already closed */ }
    }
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
    state.retryAt = null;
    setStatus(LIVE_STATUS.CONNECTING);
    try {
      socket = new Socket(endpoints.stream);
    } catch (error) {
      disconnect(error.message);
      return;
    }
    socket.onopen = () => {
      state.attempt = 0;
      state.connectedAt = now();
      setStatus(LIVE_STATUS.SYNCING);
      void requestSnapshot();
    };
    socket.onmessage = (event) => onMessage(event.data);
    socket.onerror = () => {};
    socket.onclose = () => disconnect("connection closed");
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
