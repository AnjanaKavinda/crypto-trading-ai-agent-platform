// UI-IND catalogue and dialog state. One row per indicator; a row draws one or
// more chart series (ids). "backend" ids are the API's own results for the
// snapshot; "browser" ids are computed from the validated candles on screen
// (indicator-studies.mjs); "live" ids draw from the public live view and are
// never evidence; "needs-data" rows cannot be added until their data exists.
// Adding an indicator never creates a signal.
import { badgeFor, readinessFor } from "./readiness.mjs";

export const INDICATOR_SETS = Object.freeze(["beginner", "pro"]);
export const SET_LABELS = Object.freeze({ beginner: "Beginner", pro: "Pro" });
export const NAV = Object.freeze([
  Object.freeze({ heading: "Built-in", items: Object.freeze(["All", "Active"]) }),
  Object.freeze({ heading: "Analysis", items: Object.freeze(["Trend", "Volatility", "Price action", "Volume"]) }),
  Object.freeze({ heading: "Order flow", items: Object.freeze(["Order flow", "Delta & CVD"]) }),
]);

const COLORS = Object.freeze([
  ["#38bdf8", "Sky"], ["#e2e8f0", "White"], ["#facc15", "Yellow"], ["#fb923c", "Orange"],
  ["#4ade80", "Green"], ["#f472b6", "Pink"], ["#c084fc", "Violet"], ["#2dd4bf", "Teal"],
]);
export const COLOR_OPTIONS = COLORS.map(([value, label]) => Object.freeze({ value, label }));
const SOURCES = Object.freeze(["close", "open", "high", "low", "hl2", "hlc3", "ohlc4"]);

const color = (value) => ({ key: "color", label: "Colour", type: "select", default: value, options: COLORS.map(([hex]) => hex) });
const period = (value, max = 500) => ({ key: "period", label: "Period", type: "int", default: value, min: 2, max });
const source = { key: "source", label: "Source", type: "select", default: "close", options: SOURCES };

// Settings per series id. Backend series keep the backend's fixed method and
// periods; only their colour (and the existing line width) is a display choice.
export const STUDY_PARAMS = Object.freeze({
  "ema-20": [color("#38bdf8")],
  "ema-50": [color("#e2e8f0")],
  "ema-500": [color("#facc15")],
  "rsi-14": [color("#c084fc")],
  "atr-14": [color("#fb923c")],
  "ma-custom": [{ key: "type", label: "Type", type: "select", default: "SMA", options: ["SMA", "EMA"] }, period(20), source, color("#4ade80")],
  wma: [{ key: "type", label: "Type", type: "select", default: "WMA", options: ["WMA", "VWMA"] }, period(20), source, color("#2dd4bf")],
  "stoch-rsi": [period(14, 100)],
  adx: [period(14, 100)],
  donchian: [period(20), color("#2dd4bf")],
  keltner: [period(20), { key: "multiplier", label: "ATR multiple", type: "select", default: "2", options: ["1", "1.5", "2", "2.5", "3"] }, color("#c084fc")],
  supertrend: [period(10, 100), { key: "multiplier", label: "ATR multiple", type: "select", default: "3", options: ["1", "2", "3", "4", "5"] }],
  obv: [color("#38bdf8")],
  rvol: [period(20, 200)],
  vwap: [{ key: "session", label: "Session (UTC)", type: "select", default: "auto", options: ["auto", "day", "week"] }, color("#f472b6")],
  "anchored-vwap": [{ key: "start", label: "Anchor start (UTC)", type: "datetime", default: "" }, { key: "barsBack", label: "Else candles back", type: "int", default: 100, min: 2, max: 501 }, color("#c084fc")],
  "prev-hl": [{ key: "history", label: "History (stepped line)", type: "select", default: "off", options: ["off", "on"] }],
  // #614 B6: rows of the candle-proxy profile (computed from the validated candles on screen).
  "volume-profile": [{ key: "rows", label: "Rows", type: "int", default: 60, min: 10, max: 200 }, { key: "range", label: "Range", type: "select", default: "Visible range", options: ["Visible range", "Whole snapshot"] }],
  "smc-structure": [{ key: "width", label: "Swing width", type: "int", default: 2, min: 1, max: 5 }],
  "smc-liquidity": [{ key: "width", label: "Swing width", type: "int", default: 2, min: 1, max: 5 }],
  // #516 owner design (fib-wyckoff): hints drawn from the candles on screen, off by default.
  "auto-fib": [{ key: "width", label: "Swing width", type: "int", default: 2, min: 1, max: 5 },
    { key: "zone", label: "61.8–65% zone", type: "select", default: "on", options: ["on", "off"] },
    { key: "extensions", label: "Extensions 127.2 / 161.8", type: "select", default: "off", options: ["off", "on"] },
    // #516 owner-answer:auto-fib-major-swing: Major = the latest swing of at least 5 × ATR(14), same swing rule.
    { key: "swing", label: "Swing", type: "select", default: "Recent", options: ["Recent", "Major"],
      hint: "Recent: the latest confirmed swing. Major: the latest confirmed swing (same swing rule) at least 5 × ATR(14) in size; none on screen: nothing drawn." }],
  wyckoff: [{ key: "sensitivity", label: "Sensitivity", type: "select", default: "normal", options: ["low", "normal", "high"] },
    { key: "phases", label: "Show phases", type: "select", default: "on", options: ["on", "off"] }],
});

export const SERIES_LABELS = Object.freeze({
  "ema-20": "EMA 20 · backend", "ema-50": "EMA 50 · backend", "ema-500": "EMA 500 · backend", "ma-custom": "Custom SMA/EMA",
  "stochastic-14-3": "Stochastic 14/3 · backend", "stoch-rsi": "Stoch RSI",
});

const row = (definition) => Object.freeze({ defaultIds: definition.ids, ...definition, ids: Object.freeze(definition.ids) });
const BOTH = Object.freeze(["beginner", "pro"]);
const PRO = Object.freeze(["pro"]);

export const INDICATOR_ROWS = Object.freeze([
  row({ id: "ma", name: "Moving average", category: "Trend", placement: "overlay", sets: BOTH, kind: "backend",
    ids: ["ema-20", "ema-50", "ema-500", "ma-custom"], defaultIds: ["ema-20"],
    description: "SMA or EMA of the close over a set period",
    plain: "The average price of the last few candles. Price above a rising average is often called an uptrend." }),
  row({ id: "bollinger", name: "Bollinger Bands", category: "Volatility", placement: "overlay", sets: BOTH, kind: "backend",
    ids: ["bollinger-bands-20"], description: "Moving average with bands a set number of standard deviations away",
    plain: "A band around the 20-candle average. Wide bands mean a jumpy market, narrow bands a quiet one." }),
  row({ id: "rsi", name: "RSI", category: "Trend", placement: "sub-panel", sets: BOTH, kind: "backend",
    ids: ["rsi-14"], description: "Momentum from 0 to 100: above 70 stretched up, below 30 stretched down",
    plain: "Measures how strong recent rises were against recent falls. It is not a reversal signal on its own." }),
  row({ id: "volume", name: "Volume", category: "Volume", placement: "sub-panel", sets: BOTH, kind: "candles",
    ids: ["volume"], description: "Traded volume of each candle",
    plain: "How much of the coin changed hands in each candle." }),
  row({ id: "vwap", name: "VWAP", category: "Volume", placement: "overlay", sets: BOTH, kind: "browser",
    ids: ["vwap"], description: "Session VWAP: restarts each UTC day (each UTC week on daily candles)",
    plain: "The average price paid today, giving more weight to candles where more was traded (candle approximation)." }),
  row({ id: "prev-hl", name: "Previous day / week high-low", category: "Price action", placement: "overlay", sets: BOTH, kind: "browser",
    ids: ["prev-hl"], description: "Yesterday's and last week's high and low as lines",
    plain: "Where price topped and bottomed in the last full UTC day (or week). Many traders watch these levels." }),
  row({ id: "atr", name: "ATR", category: "Volatility", placement: "sub-panel", sets: BOTH, kind: "backend",
    ids: ["atr-14"], description: "Average true range: how far price moves in one candle",
    plain: "The typical size of one candle's move, in USDT. Bigger means a wilder market." }),
  row({ id: "wma", name: "WMA / VWMA", category: "Trend", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["wma"], description: "Weighted or volume-weighted moving average" }),
  row({ id: "macd", name: "MACD", category: "Trend", placement: "sub-panel", sets: PRO, kind: "backend",
    ids: ["macd-12-26-9"], description: "Fast minus slow EMA, its signal line and histogram (12/26/9)" }),
  row({ id: "stoch", name: "Stochastic / Stoch RSI", category: "Trend", placement: "sub-panel", sets: PRO, kind: "backend",
    ids: ["stochastic-14-3", "stoch-rsi"], defaultIds: ["stochastic-14-3"], description: "Where the close (or RSI) sits in its recent range, 0 to 100" }),
  row({ id: "cci", name: "CCI", category: "Trend", placement: "sub-panel", sets: PRO, kind: "backend",
    ids: ["cci-20"], description: "Typical price against its 20-candle average; ±100 marks unusual moves" }),
  row({ id: "realized-volatility", name: "Realized volatility", category: "Volatility", placement: "sub-panel", sets: PRO, kind: "backend",
    ids: ["realized-volatility-20"], description: "How much returns varied over the last 20 candles (annualised)" }),
  row({ id: "adx", name: "ADX / DMI", category: "Trend", placement: "sub-panel", sets: PRO, kind: "browser",
    ids: ["adx"], description: "Trend strength (ADX) with +DI and −DI" }),
  row({ id: "supertrend", name: "Supertrend", category: "Trend", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["supertrend"], description: "ATR trailing line that flips with the trend" }),
  row({ id: "ichimoku", name: "Ichimoku", category: "Trend", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["ichimoku"], description: "Conversion, base, leading spans and lagging line (9/26/52)" }),
  row({ id: "donchian", name: "Donchian channel", category: "Volatility", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["donchian"], description: "Highest high and lowest low over a period" }),
  row({ id: "keltner", name: "Keltner channel", category: "Volatility", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["keltner"], description: "EMA with bands a multiple of ATR away" }),
  row({ id: "pivots", name: "Pivot points", category: "Price action", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["pivots"], description: "Classic floor pivots P, R1–R2, S1–S2 from the previous UTC day" }),
  row({ id: "smc-fvg", name: "SMC: fair value gaps", category: "Price action", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["smc-fvg"], description: "Three-candle gaps until price trades back through them · visual aid, not evidence" }),
  row({ id: "smc-structure", name: "SMC: BOS / CHoCH", category: "Price action", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["smc-structure"], description: "Closes beyond the last swing high or low · visual aid, not evidence" }),
  row({ id: "smc-liquidity", name: "SMC: swing liquidity", category: "Price action", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["smc-liquidity"], description: "Swing highs and lows until they are swept · visual aid, not evidence" }),
  row({ id: "auto-fib", name: "Auto Fibonacci", category: "Price action", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["auto-fib"], description: "Retracement levels of the latest confirmed swing (the SMC swing rule), 61.8–65% zone · visual aid, not evidence" }),
  row({ id: "wyckoff", name: "Wyckoff events (hints)", category: "Price action", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["wyckoff"], description: "SC, AR, ST, Spring/UTAD, SOS/SOW, LPS from range + volume rules, range box and phases A–E · hints, not validated",
    legend: Object.freeze([
      ["SC / BC", "selling (buying) climax: panic selling (buying) on very high volume"],
      ["AR", "automatic rally (reaction): the bounce that sets the other side of the range"],
      ["ST", "secondary test: price retests the climax on less volume"],
      ["Spring / UTAD", "a quick move beyond the range that fails and closes back inside"],
      ["SOS / SOW", "sign of strength (weakness): a close out of the range on rising volume"],
      ["LPS / LPSY", "last point of support (supply): the pull-back after the SOS (SOW)"],
      ["Phases A–E", "A stops the trend, B builds the range, C tests it, D leaves it, E trends on"],
    ]) }),
  // #516 owner-answer:key-levels-design: the signal engine's own levels (#790 endpoint), drawn as served.
  row({ id: "key-levels", name: "Key levels (signal engine)", category: "Price action", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["key-levels"], description: "The practice signal engine's prior-day, 48-hour and prior-week levels (and today's forming ones) as served · display only, not a signal" }),
  row({ id: "obv", name: "OBV", category: "Volume", placement: "sub-panel", sets: PRO, kind: "browser",
    ids: ["obv"], description: "On-balance volume from the first candle on screen" }),
  row({ id: "rvol", name: "Relative volume", category: "Volume", placement: "sub-panel", sets: PRO, kind: "browser",
    ids: ["rvol"], description: "This candle's volume against the average of the previous ones" }),
  row({ id: "volume-profile", name: "Volume profile", category: "Volume", placement: "overlay", sets: PRO, kind: "backend",
    ids: ["volume-profile"], description: "Volume by price for the snapshot, with POC, VAH and VAL (candle proxy)" }),
  row({ id: "anchored-vwap", name: "Anchored VWAP", category: "Volume", placement: "overlay", sets: PRO, kind: "browser",
    ids: ["anchored-vwap"], description: "VWAP from a chosen UTC start time (or a number of candles back)" }),
  row({ id: "volume-delta", name: "Volume delta", category: "Delta & CVD", placement: "sub-panel", sets: PRO, kind: "live",
    ids: ["live-delta"], description: "Buy minus sell volume per second since the live view connected · live view, not evidence" }),
  row({ id: "cvd", name: "CVD", category: "Delta & CVD", placement: "sub-panel", sets: PRO, kind: "live",
    ids: ["live-cvd"], description: "Cumulative volume delta since the live view connected · live view, not evidence" }),
  row({ id: "footprint", name: "Footprint", category: "Order flow", placement: "overlay", sets: PRO, kind: "needs-data",
    ids: [], tool: "footprint", description: "Bid and ask volume at each price inside each candle" }),
  row({ id: "imbalance", name: "Imbalance", category: "Order flow", placement: "overlay", sets: PRO, kind: "needs-data",
    ids: [], tool: "imbalance", description: "Diagonal bid/ask imbalances inside the footprint" }),
  row({ id: "absorption", name: "Absorption", category: "Order flow", placement: "overlay", sets: PRO, kind: "needs-data",
    ids: [], tool: "absorption", description: "Large passive volume that stops price moving" }),
]);

export const BROWSER_STUDY_IDS = Object.freeze(INDICATOR_ROWS.filter((item) => item.kind === "browser")
  .flatMap((item) => item.ids).concat(["ma-custom", "stoch-rsi"]));
export const LIVE_STUDY_IDS = Object.freeze(["live-delta", "live-cvd"]);
export const ROW_SERIES_IDS = Object.freeze([...new Set(INDICATOR_ROWS.flatMap((item) => item.ids))]);
export const SET_SERIES_IDS = Object.freeze(Object.fromEntries(INDICATOR_SETS.map((set) => [set,
  Object.freeze([...new Set(INDICATOR_ROWS.filter((item) => item.sets.includes(set)).flatMap((item) => item.ids))])])));

export const rowsForSet = (set) => INDICATOR_ROWS.filter((item) => item.sets.includes(set === "pro" ? "pro" : "beginner"));
export const rowForSeries = (id) => INDICATOR_ROWS.find((item) => item.ids.includes(id)) ?? null;

// Categories that have at least one row in the set (the nav hides the rest).
export function navForSet(set) {
  const categories = new Set(rowsForSet(set).map((item) => item.category));
  return NAV.map((group) => ({ heading: group.heading, items: group.items.filter((item) => ["All", "Active"].includes(item) || categories.has(item)) }))
    .filter((group) => group.items.length);
}

export function rowActive(item, active) {
  return item.ids.some((id) => active.includes(id));
}

// Toggle a row: REMOVE drops all its series; ADD adds its default series.
export function toggleRow(item, active) {
  if (rowActive(item, active)) return active.filter((id) => !item.ids.includes(id));
  return [...active, ...item.defaultIds.filter((id) => !active.includes(id))];
}

// Dialog rows for a set, nav category and search text.
export function dialogRows({ set, category = "All", query = "", active = [] }) {
  const needle = query.trim().toLowerCase();
  return rowsForSet(set).filter((item) =>
    (category === "All" || (category === "Active" ? rowActive(item, active) : item.category === category)) &&
    (!needle || `${item.name} ${item.description} ${item.category}`.toLowerCase().includes(needle)))
    .map((item) => ({ ...item, active: rowActive(item, active), addable: item.kind !== "needs-data",
      readiness: item.tool ? { status: readinessFor(item.tool).status, badge: "Needs data", needs: readinessFor(item.tool).needs, full: badgeFor(readinessFor(item.tool).status) } : null }));
}

export function dialogFooter(set, active) {
  const rows = rowsForSet(set);
  const count = rows.filter((item) => rowActive(item, active)).length;
  return `${count} of ${rows.length} indicators active · ${SET_LABELS[set === "pro" ? "pro" : "beginner"]} set`;
}

// Settings: unknown keys and out-of-range values fall back to the default.
export function studySettings(id, saved = {}) {
  const params = STUDY_PARAMS[id] ?? [];
  return Object.fromEntries(params.map((param) => {
    const value = saved?.[param.key];
    if (param.type === "datetime") {
      return [param.key, typeof value === "string" && /^d{4}-d{2}-d{2}Td{2}:d{2}$/.test(value) && Number.isFinite(Date.parse(`${value}Z`)) ? value : param.default];
    }
    if (param.type === "int") {
      const number = Number(value);
      return [param.key, Number.isInteger(number) && number >= param.min && number <= param.max ? number : param.default];
    }
    return [param.key, param.options.includes(value) ? value : param.default];
  }));
}

export function normaliseStudySettings(saved) {
  if (!saved || typeof saved !== "object" || Array.isArray(saved)) return {};
  return Object.fromEntries(Object.keys(STUDY_PARAMS).filter((id) => saved[id] && typeof saved[id] === "object")
    .map((id) => [id, studySettings(id, saved[id])]));
}
