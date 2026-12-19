// #652 F1: read-only client for the OF2 Futures research API and the pure
// mapping the Single chart draws from it.
//   GET /api/research/futures/symbols                 research symbols, intervals
//   GET /api/research/futures/{symbol}?interval&limit  perp candles, premium
//                                                      index, funding, mark
// RESEARCH DATA as of each file's fetched_at, not current market data. Values
// are shown exactly as served; nothing is computed or filled in. On any error
// the chart draws nothing and keeps no old candles.
import { API_ORIGIN } from "./runtime-config.mjs";
import { localTime, researchAge } from "./freshness.mjs";

const BASE = "/api/research/futures";
const CODE = /^[A-Z][A-Z0-9_]{2,63}$/;
export const FUTURES_LIMIT = 500;
export const FUTURES_CODES = Object.freeze([
  "FUTURES_DATA_NOT_CONFIGURED", "FUTURES_DATA_NOT_FOUND", "FUTURES_DATA_INVALID",
  "FUTURES_SYMBOL_NOT_RESEARCH", "FUTURES_INTERVAL_UNSUPPORTED", "FUTURES_LOCAL_RESEARCH_REQUIRED",
  "FUTURES_INTERVAL_NOT_VALIDATED",
]);

async function get(fetcher, path) {
  let response;
  try {
    response = await fetcher(`${API_ORIGIN}${BASE}${path}`, {
      method: "GET", credentials: "omit", cache: "no-store", headers: { Accept: "application/json" },
    });
  } catch {
    return { error: { status: 0, code: null, reason: "The local research API is unreachable." } };
  }
  if (!response.ok) {
    let code = null;
    let reason = null;
    try {
      const problem = await response.json();
      if (typeof problem?.code === "string" && CODE.test(problem.code)) code = problem.code;
      // The API's own reason, for its known Futures codes only (plain text, bounded).
      if (FUTURES_CODES.includes(code) && typeof problem?.detail === "string") reason = problem.detail.slice(0, 300);
    } catch {
      // An unreadable problem body keeps the HTTP status only.
    }
    return { error: { status: response.status, code, reason: reason ?? `The Futures research API answered HTTP ${response.status}.` } };
  }
  try {
    return { body: await response.json() };
  } catch {
    return { error: { status: response.status, code: null, reason: "The Futures research API returned an unreadable response." } };
  }
}

export const readFuturesSymbols = (fetcher = globalThis.fetch) => get(fetcher, "/symbols");

// #762 (owner request 2026-12-18): the perpetuals added to the symbol picker.
// GET /api/research/futures/desk-perps lists those whose files all validate
// ("instruments") and why the others are hidden ("hidden"), with their own
// order_flow block (the recorder does not record them; DOGEUSDT included,
// whatever its older /futures/{symbol} block says). null when it cannot be read:
// the picker then keeps today's rows and adds nothing.
export const DESK_PERP_SYMBOLS = Object.freeze(["DOGEUSDT", "ADAUSDT", "LINKUSDT", "AVAXUSDT"]);
export function deskPerpsView(body) {
  if (!body || !Array.isArray(body.instruments) || !Array.isArray(body.hidden)) return null;
  const seen = new Set();
  const instruments = body.instruments.filter((item) => item?.shown === true && DESK_PERP_SYMBOLS.includes(item.symbol) && !seen.has(item.symbol) && seen.add(item.symbol))
    .map((item) => ({
      symbol: item.symbol,
      orderFlow: item.order_flow && typeof item.order_flow.recorded === "boolean"
        ? { recorded: item.order_flow.recorded, reason: typeof item.order_flow.reason === "string" ? item.order_flow.reason.slice(0, 200) : null }
        : { recorded: false, reason: "ORDER_FLOW_NOT_RECORDED" },
    }));
  const hidden = body.hidden.filter((item) => DESK_PERP_SYMBOLS.includes(item?.symbol) && !seen.has(item.symbol))
    .map((item) => ({ symbol: item.symbol, code: FUTURES_CODES.includes(item.code) ? item.code : null, reason: typeof item.reason === "string" ? item.reason.slice(0, 300) : null }));
  return { instruments, hidden };
}
export async function readDeskPerps(fetcher = globalThis.fetch) {
  const read = await get(fetcher, "/desk-perps");
  return read.error ? null : deskPerpsView(read.body);
}
export function readFutures(fetcher, symbol, interval, limit = FUTURES_LIMIT) {
  return get(fetcher, `/${encodeURIComponent(symbol)}?interval=${encodeURIComponent(interval)}&limit=${limit}`);
}

// The latest fetched_at over the served files (provenance), as served.
export function researchAsOf(body) {
  const times = (Array.isArray(body?.provenance) ? body.provenance : [])
    .map((item) => item?.fetched_at).filter((value) => typeof value === "string" && Number.isFinite(Date.parse(value)));
  return times.length ? times.reduce((latest, value) => (Date.parse(value) > Date.parse(latest) ? value : latest)) : null;
}
export const researchLabel = (asOf) => `RESEARCH DATA, as of ${asOf ?? "an unrecorded time"}, not current market data`;

// The OF2 body as a chart source in the snapshot candle shape the chart reads
// (strings kept exactly). Its data status is RESEARCH, never VALID / fresh.
export function futuresSource(body) {
  const symbol = String(body?.symbol ?? "");
  const base = symbol.replace(/USDT$/, "");
  const candles = (Array.isArray(body?.perp_candles) ? body.perp_candles : []).map((candle) => ({
    open_time: candle.open_time, close_time: candle.close_time, finalization: "FINAL", market_data_id: null,
    metrics: {
      open: { value: candle.open, unit: "USDT" }, high: { value: candle.high, unit: "USDT" },
      low: { value: candle.low, unit: "USDT" }, close: { value: candle.close, unit: "USDT" },
      volume: { value: candle.volume, unit: base },
    },
  }));
  const asOf = researchAsOf(body);
  return {
    snapshot_id: `futures-${symbol}-${body?.interval}-${asOf}`, instrument_id: `${base}-USDT-PERP`, symbol, timeframe: body?.interval,
    venue_id: "BINANCE-USDM", data_quality: { status: "RESEARCH" }, indicators: {}, spot_analysis: {}, candles,
    futures: { asOf, label: researchLabel(asOf), body },
  };
}

// Mark price closes for an optional line (null when the API did not serve them).
export function markPoints(body) {
  if (!Array.isArray(body?.mark_candles)) return null;
  return body.mark_candles.map((candle) => ({ candleEnd: candle.close_time, value: candle.close }));
}

// F1 item 2: funding (settled rates) and basis (premium index), as served.
export function fundingBasis(body, { last = 5 } = {}) {
  const funding = Array.isArray(body?.funding) ? body.funding : [];
  const premium = Array.isArray(body?.premium_index) ? body.premium_index : [];
  const intervalMs = Number.isInteger(body?.funding_interval_ms) ? body.funding_interval_ms : null;
  return {
    intervalText: intervalMs === null ? "funding interval not served" : `every ${intervalMs / 3_600_000}h (funding_interval_ms ${intervalMs})`,
    settlements: funding.slice(-last).reverse().map((item) => ({ time: item.funding_time, rate: item.funding_rate })),
    settlementCount: funding.length,
    basis: premium.length ? { time: premium.at(-1).open_time, close: premium.at(-1).close } : null,
    mark: body?.mark_unavailable_reason ? `Mark price not served: ${body.mark_unavailable_reason}` : null,
  };
}

// H1: the header data chip for a market. Futures never shows the Spot status.
export function futuresChip(state, symbolText, interval) {
  if (!state || state.loading) return { text: `Data: loading Futures ${interval}…`, state: "loading", title: "Reading the Futures research data" };
  if (state.error) return { text: `Data: Futures unavailable · ${state.error.code ?? `HTTP ${state.error.status}`}`, state: "error", title: state.error.reason };
  // U1: the research file's time (Colombo) on the chip and its age in the tooltip; research data is never current.
  const asOf = localTime(state.asOf);
  return { text: `Data: RESEARCH · ${symbolText} PERP ${interval}${asOf ? ` · as of ${asOf}` : ""}`, state: "research", title: `${researchLabel(state.asOf)} ${researchAge(state.asOf)}.` };
}

// #660 A3: plain words for the funding / basis line and the research banner.
// Exact served values stay in the hover title; nothing is computed beyond
// formatting (a rate shown as a percentage, a time as "YYYY-MM-DD HH:MM UTC").
export function utcText(iso) {
  return typeof iso === "string" && Number.isFinite(Date.parse(iso)) ? `${new Date(iso).toISOString().slice(0, 16).replace("T", " ")} UTC` : "an unrecorded time";
}
export function percentText(rate, decimals = 4) {
  const value = Number(rate);
  if (!Number.isFinite(value)) return "not served";
  const text = `${Math.abs(value * 100).toFixed(decimals)}%`;
  return value < 0 ? `−${text}` : text;
}
export function plainFacts(body) {
  const facts = fundingBasis(body);
  const latest = facts.settlements[0];
  const intervalMs = Number.isInteger(body?.funding_interval_ms) ? body.funding_interval_ms : null;
  const every = intervalMs === null ? "Funding interval not served" : `Funding every ${intervalMs / 3_600_000}h`;
  const funding = latest ? `${every} · last ${percentText(latest.rate)} at ${utcText(latest.time)}` : `${every} · no settlement in this window`;
  const sameDay = latest && facts.basis && utcText(latest.time).slice(0, 10) === utcText(facts.basis.time).slice(0, 10);
  const basis = facts.basis
    ? `Basis (premium index) ${percentText(facts.basis.close)} at ${sameDay ? utcText(facts.basis.time).slice(11) : utcText(facts.basis.time)}`
    : "Basis: no premium index in this window";
  const title = [
    ...facts.settlements.map((item) => `funding_time ${item.time} · funding_rate ${item.rate}`),
    facts.basis ? `premium_index close ${facts.basis.close} (candle ${facts.basis.time})` : null,
    intervalMs === null ? null : `funding_interval_ms ${intervalMs}`,
    facts.mark,
  ].filter(Boolean).join("\n");
  return { text: `${funding} · ${basis}`, title, mark: facts.mark };
}
export const plainResearchLabel = (asOf) => `RESEARCH DATA, as of ${asOf ? utcText(asOf) : "an unrecorded time"}, not current market data`;

// U3 (#516, E4 in #768): GET /api/research/futures/timeframes?symbol= lists, per
// perpetual, the timeframes with validated data (and their freshness) and those
// whose files fail validation, so the desk asks once instead of probing every
// timeframe (no expected 404s). null when it cannot be read or is malformed: the
// menus then grey nothing out and each chart read still fails closed on its own.
export async function readFuturesTimeframes(fetcher, symbol) {
  const read = await get(fetcher, `/timeframes?symbol=${encodeURIComponent(symbol)}`);
  return read.error ? null : futuresTimeframesView(read.body, symbol);
}
export function futuresTimeframesView(body, symbol) {
  const entry = Array.isArray(body?.instruments) ? body.instruments.find((item) => item?.symbol === symbol) : null;
  if (!entry || !Array.isArray(entry.timeframes) || !Array.isArray(entry.invalid)) return null;
  const text = (value, max) => (typeof value === "string" ? value.slice(0, max) : null);
  const timeframes = new Map(entry.timeframes.filter((item) => typeof item?.timeframe === "string")
    .map((item) => [item.timeframe, { asOf: text(item.as_of, 40), stale: item.stale === true, staleReason: text(item.stale_reason, 300) }]));
  const invalid = new Map(entry.invalid.filter((item) => typeof item?.timeframe === "string" && !timeframes.has(item.timeframe))
    .map((item) => [item.timeframe, text(item.reason, 300) ?? "The files for this timeframe do not validate."]));
  return { timeframes, invalid };
}

// Item 2 (#516 live check, 2026-12-18): the header auto-refresh chip on Futures,
// from the research API's own freshness fields (#768: as_of, next_update_expected_at,
// stale, stale_reason). Fail-closed: "on" only when the API says the data is not
// stale and names its next update, and that time has not long passed; anything
// else says off / stale / overdue with the API's reason. Times in Colombo, UTC in the title.
// The chip text is short (the header row has no room to spare at 1570 px; the as-of
// time is in the Data chip beside it); the full state is in the title.
export const FUTURES_OVERDUE_MS = 15 * 60_000;
export function futuresRefreshView(body, interval, nowMs = Date.now()) {
  const valid = (iso) => typeof iso === "string" && Number.isFinite(Date.parse(iso));
  if (!body || typeof body.stale !== "boolean" || !valid(body.as_of)) {
    return { state: "unavailable", text: "Auto-refresh: not reported", title: "Auto-refresh not reported for this Futures data. The research API did not serve its freshness fields (as_of, next_update_expected_at, stale) for this data." };
  }
  const asOf = localTime(body.as_of, nowMs);
  const exact = `Data as of ${body.as_of}${valid(body.next_update_expected_at) ? `; next update expected ${body.next_update_expected_at}` : ""} (UTC).`;
  const reason = typeof body.stale_reason === "string" ? body.stale_reason.slice(0, 300) : null;
  if (body.stale) return { state: "failed", text: "Auto-refresh: data stale", title: `Futures ${interval} data stale, as of ${asOf} (Colombo). ${reason ?? "The research API marks this data stale."} ${exact}` };
  if (!valid(body.next_update_expected_at)) return { state: "off", text: "Auto-refresh: off (Futures)", title: `Futures ${interval}, as of ${asOf} (Colombo): the research API does not refresh this symbol and interval automatically. ${exact}` };
  const next = Date.parse(body.next_update_expected_at);
  if (nowMs > next + FUTURES_OVERDUE_MS) return { state: "failed", text: "Auto-refresh: overdue", title: `Futures ${interval}, as of ${asOf} (Colombo): the update expected at ${localTime(body.next_update_expected_at, nowMs)} (Colombo) has not arrived. ${exact}` };
  return { state: "on", text: `Auto-refresh: on · next ${localTime(body.next_update_expected_at, nowMs)}`, title: `Auto-refresh on · Futures ${interval} · as of ${asOf} · next ${localTime(body.next_update_expected_at, nowMs)} (Colombo). The research API refreshes this data after each candle close; the desk reads it again after the expected update. ${exact}` };
}
