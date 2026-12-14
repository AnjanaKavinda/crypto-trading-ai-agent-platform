// #713 part 2: read-only client for the gold research candles API (PAXGUSDT)
// and the chart source the Single chart draws from it.
//   GET /api/research/gold/PAXGUSDT?interval=1h|4h&limit
// The gold-study files are fixed snapshots: the series ends at the file's
// fetched_at ("data to <date>"), never live data. Values are shown exactly as
// served; on any error the chart draws nothing.
import { API_ORIGIN } from "./runtime-config.mjs";
import { utcText } from "./futures-data.mjs";

const BASE = "/api/research/gold";
const CODE = /^[A-Z][A-Z0-9_]{2,63}$/;
export const GOLD_SYMBOL = "PAXGUSDT";
export const GOLD_INTERVALS = Object.freeze(["1h", "4h"]);
export const GOLD_LIMIT = 500;
export const GOLD_CODES = Object.freeze([
  "GOLD_DATA_NOT_CONFIGURED", "GOLD_DATA_NOT_FOUND", "GOLD_DATA_INVALID",
  "GOLD_SYMBOL_NOT_RESEARCH", "GOLD_INTERVAL_NOT_VALIDATED", "GOLD_LOCAL_RESEARCH_REQUIRED",
]);

export async function readGold(fetcher, interval, limit = GOLD_LIMIT) {
  let response;
  try {
    response = await fetcher(`${API_ORIGIN}${BASE}/${GOLD_SYMBOL}?interval=${encodeURIComponent(interval)}&limit=${limit}`, {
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
      // The API's own reason, for its known gold codes only (plain text, bounded).
      if (GOLD_CODES.includes(code) && typeof problem?.detail === "string") reason = problem.detail.slice(0, 300);
    } catch {
      // An unreadable problem body keeps the HTTP status only.
    }
    return { error: { status: response.status, code, reason: reason ?? `The gold research API answered HTTP ${response.status}.` } };
  }
  try {
    return { body: await response.json() };
  } catch {
    return { error: { status: response.status, code: null, reason: "The gold research API returned an unreadable response." } };
  }
}

// "data to 2026-11-20 08:15 UTC": the file's fetched_at, as served.
export const goldDataTo = (body) => {
  const at = body?.provenance?.fetched_at;
  return typeof at === "string" && Number.isFinite(Date.parse(at)) ? at : null;
};
export const goldDataToText = (asOf) => `data to ${asOf ? utcText(asOf) : "an unrecorded time"}`;
export const goldLabel = (asOf) => `RESEARCH ONLY — fixed gold-study snapshot, ${goldDataToText(asOf)}; not live data`;

// The gold body as a chart source in the snapshot candle shape (strings kept
// exactly). Its data status is RESEARCH, never VALID / fresh.
export function goldSource(body) {
  const candles = (Array.isArray(body?.candles) ? body.candles : []).map((candle) => ({
    open_time: candle.open_time, close_time: candle.close_time, finalization: "FINAL", market_data_id: null,
    metrics: {
      open: { value: candle.open, unit: "USDT" }, high: { value: candle.high, unit: "USDT" },
      low: { value: candle.low, unit: "USDT" }, close: { value: candle.close, unit: "USDT" },
      volume: { value: candle.volume, unit: "PAXG" },
    },
  }));
  const asOf = goldDataTo(body);
  return {
    snapshot_id: `gold-${GOLD_SYMBOL}-${body?.interval}-${asOf}`, instrument_id: "PAXG-USDT-SPOT", symbol: GOLD_SYMBOL, timeframe: body?.interval,
    venue_id: "BINANCE-SPOT", data_quality: { status: "RESEARCH" }, indicators: {}, spot_analysis: {}, candles,
    gold: { asOf, label: goldLabel(asOf), body },
  };
}

// #713 item 3: the API's order_flow block in plain words (null when recorded or not served).
export function orderFlowNote(body, symbol) {
  const flow = body?.order_flow;
  if (!flow || flow.recorded !== false) return null;
  const reason = typeof flow.reason === "string" ? flow.reason.slice(0, 200) : "ORDER_FLOW_NOT_RECORDED";
  return { text: `Order flow not recorded for this symbol (${symbol}).`, title: reason };
}
