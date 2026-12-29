// Pure state for the one-page trading desk (UR1/UR3). No network or DOM here.

export const DESK_TABS = Object.freeze([
  Object.freeze({ id: "today", label: "Today" }),
  Object.freeze({ id: "charts", label: "Charts" }),
  Object.freeze({ id: "strategy-lab", label: "Strategy lab" }),
  // #631 R4: research evidence (study verdicts, forward tracking, research signals).
  Object.freeze({ id: "research-results", label: "Research results" }),
  Object.freeze({ id: "my-results", label: "My results" }),
  // #516: the paper record hand-paper-record-v1 and the owner's notes on its signals.
  Object.freeze({ id: "paper-record", label: "Paper record" }),
]);

export const DEFAULT_TAB = "today";

// The one timeframe control (UR1): 1h / 4h / 1D. 1 minute and weekly/monthly
// candles are not offered.
export const DESK_TIMEFRAMES = Object.freeze(["1h", "4h", "1d"]);
export const DEFAULT_TIMEFRAME = "4h";
export const SELECTION_KEY = "spot-research.desk-selection.v1";

export function timeframeLabel(timeframe) {
  return timeframe === "1d" ? "1D" : String(timeframe ?? "");
}

export function tabFromHash(hash) {
  const value = typeof hash === "string" ? hash.replace(/^#/, "") : "";
  return DESK_TABS.some((tab) => tab.id === value) ? value : DEFAULT_TAB;
}

export function adjacentTab(currentId, key) {
  const index = DESK_TABS.findIndex((tab) => tab.id === currentId);
  if (index < 0) return DEFAULT_TAB;
  if (key === "Home") return DESK_TABS[0].id;
  if (key === "End") return DESK_TABS[DESK_TABS.length - 1].id;
  const step = key === "ArrowRight" ? 1 : key === "ArrowLeft" ? -1 : 0;
  return DESK_TABS[(index + step + DESK_TABS.length) % DESK_TABS.length].id;
}

function readStored(storage) {
  try {
    const saved = JSON.parse(storage?.getItem(SELECTION_KEY));
    return saved && typeof saved === "object" ? saved : {};
  } catch {
    return {};
  }
}

// Selected coin and timeframe shared by every tab (UR3). A single, valid URL
// value wins (deep links), then the remembered choice, then BTC · 4h. Values
// outside the supported lists are ignored, never echoed.
export function deskSelection({ search = "", storage = null, symbols = [], timeframes = DESK_TIMEFRAMES } = {}) {
  const parameters = new URLSearchParams(search);
  const one = (name) => {
    const values = parameters.getAll(name);
    return values.length === 1 ? values[0] : null;
  };
  const stored = readStored(storage);
  const instrumentIds = symbols.map((item) => item.instrument_id);
  const pick = (candidates, allowed, fallback) =>
    candidates.find((value) => allowed.includes(value)) ?? fallback;
  return {
    instrumentId: pick([one("instrument"), stored.instrumentId], instrumentIds, instrumentIds[0] ?? null),
    timeframe: pick([one("timeframe"), stored.timeframe], timeframes,
      timeframes.includes(DEFAULT_TIMEFRAME) ? DEFAULT_TIMEFRAME : timeframes[0]),
  };
}

export function saveSelection(storage, { instrumentId, timeframe }) {
  try {
    storage.setItem(SELECTION_KEY, JSON.stringify({ instrumentId, timeframe }));
    return true;
  } catch {
    return false;
  }
}

const utcMinute = (time) => new Date(time).toISOString().slice(0, 16).replace("T", " ") + " UTC";

// Header data chip from the five stored snapshots of the selected timeframe:
// worst backend quality wins; the time is the latest snapshot as_of (the last
// refresh). Nothing is inferred when a read fails.
export function summariseFreshness(results, timeframe) {
  const label = timeframeLabel(timeframe);
  if (!Array.isArray(results) || !results.length) {
    return { state: "error", text: `Data: unavailable · ${label}`, title: "No supported pair could be read from the local research API." };
  }
  const counts = new Map();
  let failed = 0;
  let historical = 0;
  let latestRefresh = null;
  let latestCandle = null;
  for (const result of results) {
    if (!result?.row) { failed += 1; continue; }
    const quality = String(result.row.quality);
    counts.set(quality, (counts.get(quality) ?? 0) + 1);
    if (result.row.temporalContext === "HISTORICAL") historical += 1;
    const refreshed = Date.parse(result.row.asOf);
    if (Number.isFinite(refreshed) && (latestRefresh === null || refreshed > latestRefresh)) latestRefresh = refreshed;
    const candle = Date.parse(result.row.candleTime);
    if (Number.isFinite(candle) && (latestCandle === null || candle > latestCandle)) latestCandle = candle;
  }
  const parts = [...counts.entries()].map(([quality, count]) => `${count} ${quality}`);
  if (failed) parts.push(`${failed} unavailable`);
  if (historical) parts.push(`${historical} historical`);
  const total = results.length;
  const valid = counts.get("VALID") ?? 0;
  const badQuality = [...counts.keys()].some((quality) => !["VALID", "STALE"].includes(quality));
  const [state, word] = failed === total
    ? ["error", "unavailable"]
    : failed || badQuality
      ? ["error", "incomplete"]
      : valid === total && !historical ? ["valid", "fresh"] : ["warning", "stale"];
  const when = latestRefresh === null ? "" : ` · ${utcMinute(latestRefresh)}`;
  const candleText = latestCandle === null
    ? "no finalized candle"
    : `latest finalized candle ${new Date(latestCandle).toISOString().replace(".000Z", "Z")}`;
  return {
    state,
    text: `Data: ${word} · ${label}${when}`,
    title: `${total} pairs at ${label}: ${parts.join(" · ")} — ${candleText}${latestRefresh === null ? "" : `; last refresh ${new Date(latestRefresh).toISOString()}`}.`,
  };
}

// UF1: one Spot | Futures market switch shared by all four tabs, remembered
// per browser; Spot is the default. Futures is research only.
export const DESK_MARKETS = Object.freeze([
  Object.freeze({ id: "spot", label: "Spot" }),
  Object.freeze({ id: "futures", label: "Futures" }),
]);
export const DEFAULT_MARKET = "spot";
export const MARKET_KEY = "spot-research.desk-market.v1";
export const FUTURES_BADGE = "Research only — simulation, no account, live OFF";

export function readMarket(storage) {
  try {
    const value = storage?.getItem(MARKET_KEY);
    return DESK_MARKETS.some((market) => market.id === value) ? value : DEFAULT_MARKET;
  } catch {
    return DEFAULT_MARKET;
  }
}

export function saveMarket(storage, market) {
  if (!DESK_MARKETS.some((item) => item.id === market)) return false;
  try {
    storage.setItem(MARKET_KEY, market);
    return true;
  } catch {
    return false;
  }
}
