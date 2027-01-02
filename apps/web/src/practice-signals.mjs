// Practice signals v1 (#516 owner-answer:beginner-signals-design): the client
// for /api/research/practice-signals (#760) and plain views of what it serves.
// Every number is shown as the API serves it (exact decimal text); sizing is
// computed by the API from the account and risk the owner types (kept in this
// browser only). The one write is POST .../decisions, sent only from an
// explicit Follow / Paper only / Skip click. Never an order.
import { API_ORIGIN } from "./runtime-config.mjs";

export const PRACTICE_KEY = "spot-research.practice-signals.v1";
export const PRACTICE_SETUPS = Object.freeze(["S1", "S2", "S3", "S4"]);
export const PRACTICE_TIMEFRAMES = Object.freeze(["15m", "1h", "4h", "1d"]);
export const PRACTICE_STATUSES = Object.freeze(["ACTIVE", "TRIGGERED", "CANCELLED", "CLOSED"]);
// The panel's buttons, and its choice of list or strategy (#516 owner-answer:practice-signals-lists-panel).
const SHOWS = Object.freeze(["ACTIVE", "CLOSED", "WIN", "LOSS", "ALL"]);
const LIST_CHOICES = Object.freeze(["practice", ...PRACTICE_SETUPS, "paper", "T1", "R2", "T3", "VT", "flow", "OF1", "OF2", "OF3"]);
export const CHOICES = Object.freeze([["FOLLOW", "Follow"], ["PAPER_ONLY", "Paper only"], ["SKIP", "Skip"]]);
export const PART_NAMES = Object.freeze({ level: "Level", order_flow: "Order flow", trend: "Trend (4h / 1D)", costs: "Costs", event_risk: "Event risk" });
const DECIMAL = /^-?(?:\d+(?:\.\d*)?|\.\d+)$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const CODE = /^[A-Z][A-Z0-9_]{2,63}$/;
const COIN = /^[A-Z0-9]{2,20}$/;

export const decimal = (value) => typeof value === "string" && DECIMAL.test(value) ? value : null;
export const validId = (value) => typeof value === "string" && UUID.test(value);

// ---- settings (this browser only) -------------------------------------------------

export const DEFAULT_PRACTICE = Object.freeze({
  boxes: false, // chart boxes are OFF until the owner turns them on
  active: true,
  closed: true,
  minStars: 1,
  setups: PRACTICE_SETUPS,
  account: "1000",
  risk: "1",
  // #516 signal levels: drawn with the boxes (on by default); leverage 1–3× and the
  // maintenance-margin rate (%) the owner types, for margin and the liquidation estimate.
  levels: true,
  leverage: "1",
  maintenance: "",
  filter: Object.freeze({ coin: "", timeframe: "", minStars: 0, show: "ACTIVE", list: "" }),
});

export function loadPractice(storage) {
  let raw = null;
  try { raw = JSON.parse(storage?.getItem(PRACTICE_KEY) ?? "null"); } catch { raw = null; }
  const r = raw && typeof raw === "object" ? raw : {};
  const f = r.filter && typeof r.filter === "object" ? r.filter : {};
  const positive = (value, fallback, max) => decimal(value) && Number(value) > 0 && Number(value) <= max ? value : fallback;
  const stars = (value, min) => Number.isInteger(value) && value >= min && value <= 5 ? value : min;
  return {
    boxes: r.boxes === true,
    active: r.active !== false,
    closed: r.closed !== false,
    minStars: stars(r.minStars, 1),
    setups: Array.isArray(r.setups) ? PRACTICE_SETUPS.filter((s) => r.setups.includes(s)) : [...PRACTICE_SETUPS],
    account: positive(r.account, DEFAULT_PRACTICE.account, 1e12),
    risk: positive(r.risk, DEFAULT_PRACTICE.risk, 100),
    levels: r.levels !== false,
    profile: r.profile === true,
    // #516 owner-answer:signal-profile-range: the profile range limits (hours), defaults 48 hours and 1 week.
    profileMinHours: [24, 48, 72, 96].includes(r.profileMinHours) ? r.profileMinHours : 48,
    profileMaxHours: [72, 168, 336].includes(r.profileMaxHours) ? r.profileMaxHours : 168,
    leverage: ["1", "2", "3"].includes(r.leverage) ? r.leverage : DEFAULT_PRACTICE.leverage,
    maintenance: decimal(r.maintenance) && Number(r.maintenance) > 0 && Number(r.maintenance) < 100 ? r.maintenance : "",
    filter: {
      coin: typeof f.coin === "string" && COIN.test(f.coin) ? f.coin : "",
      timeframe: PRACTICE_TIMEFRAMES.includes(f.timeframe) ? f.timeframe : "",
      minStars: stars(f.minStars, 0),
      show: SHOWS.includes(f.show) ? f.show : "ACTIVE",
      list: LIST_CHOICES.includes(f.list) ? f.list : "",
    },
  };
}

export function savePractice(storage, settings) {
  try { storage?.setItem(PRACTICE_KEY, JSON.stringify(settings)); } catch { /* storage full or blocked: the session keeps it */ }
}

// ---- API ------------------------------------------------------------------------------

export class PracticeError extends Error {
  constructor(status, code, message) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

// 404 / 421 on the list: an API from before #760 (the route is unknown to it).
export const notServed = (error) => error instanceof PracticeError && (error.status === 404 || error.status === 421) && error.code !== "PRACTICE_SIGNAL_NOT_FOUND";

async function call(fetcher, path, init = {}) {
  let response;
  try {
    response = await fetcher(`${API_ORIGIN}/api/research/practice-signals${path}`, {
      credentials: "omit", cache: "no-store", ...init, headers: { Accept: "application/json", ...(init.headers ?? {}) },
    });
  } catch {
    throw new PracticeError(0, null, init.method === "POST"
      ? "No reply from the local research API: the decision is not confirmed. Reopen the signal to see whether it was stored."
      : "The local research API is unreachable.");
  }
  if (!response.ok) {
    let code = null;
    let detail = null;
    try {
      const problem = await response.json();
      if (typeof problem?.code === "string" && CODE.test(problem.code)) code = problem.code;
      if (typeof problem?.detail === "string" && problem.detail.length <= 300) detail = problem.detail;
    } catch { /* an unreadable problem keeps the generic text */ }
    const generic = response.status === 403 ? "Practice signals are served in local research mode only."
      : response.status >= 500 ? "The local research API or its storage is unavailable." : "The local research API rejected this request.";
    throw new PracticeError(response.status, code, `${detail ?? generic}${code ? ` [${code}]` : ` [HTTP ${response.status}]`}`);
  }
  let body;
  try { body = await response.json(); } catch { throw new PracticeError(response.status, null, "The local research API returned an unreadable response."); }
  if (body?.authority?.execution_authorized !== false) throw new PracticeError(response.status, null, "The response is not in the expected form; nothing is shown.");
  return body;
}

export function listQuery(filter = {}) {
  const query = new URLSearchParams();
  if (typeof filter.coin === "string" && COIN.test(filter.coin)) query.set("coin", filter.coin);
  if (PRACTICE_TIMEFRAMES.includes(filter.timeframe)) query.set("timeframe", filter.timeframe);
  if (Number.isInteger(filter.minStars) && filter.minStars >= 1 && filter.minStars <= 5) query.set("min_stars", String(filter.minStars));
  if (PRACTICE_SETUPS.includes(filter.setup)) query.set("setup", filter.setup);
  query.set("limit", "200");
  return `?${query}`;
}

export const practiceApi = (fetcher) => ({
  list: (filter) => call(fetcher, listQuery(filter)),
  detail: (id, account, risk) => {
    if (!validId(id)) return Promise.reject(new PracticeError(0, null, "Not a signal id."));
    const query = new URLSearchParams({ account_size: account, risk_percent: risk });
    return call(fetcher, `/${id}?${query}`);
  },
  // #516 v2: the server's current version by default; v1's own record on request.
  trackRecord: (version) => call(fetcher, version === "practice-signals-v1" ? "/track-record?rules_version=practice-signals-v1" : "/track-record"),
  watching: () => call(fetcher, "/watching"),
  // #516 key levels (#790): the engine's own levels for one coin (display only).
  levels: (coin) => (typeof coin === "string" && COIN.test(coin) ? call(fetcher, `/levels?coin=${coin}`) : Promise.reject(new PracticeError(0, null, "Not a coin."))),
  decide: (id, choice, reason) => {
    if (!validId(id) || !CHOICES.some(([value]) => value === choice)) return Promise.reject(new PracticeError(0, null, "Nothing was recorded."));
    return call(fetcher, `/${id}/decisions`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ choice, reason: String(reason ?? "").slice(0, 2000) }) });
  },
});

// ---- views ----------------------------------------------------------------------------

export function starsView(stars) {
  if (!Number.isInteger(stars) || stars < 1 || stars > 5) return null;
  return { on: "★".repeat(stars), off: "★".repeat(5 - stars), text: `${stars} of 5 stars` };
}

export const isActive = (item) => item.status === "ACTIVE" || item.status === "TRIGGERED";
export const isS4 = (item) => item.setup === "S4";
export const labelTone = (label) => label === "Forward testing" ? "forward" : "practice";

const STATUS_TEXT = Object.freeze({ ACTIVE: "waiting for entry", TRIGGERED: "entered", CANCELLED: "cancelled", CLOSED: "closed" });
export const statusText = (status) => STATUS_TEXT[status] ?? status;

export function outcomeText(item) {
  const outcome = item?.outcome;
  if (!outcome) return null;
  if (item.status === "CANCELLED") return `cancelled${outcome.reason ? ` (${outcome.reason})` : ""}`;
  if (decimal(outcome.r_after_costs)) return `${Number(outcome.r_after_costs) > 0 ? "+" : ""}${outcome.r_after_costs}R after costs`;
  if (decimal(outcome.net_return_percent)) return `${Number(outcome.net_return_percent) > 0 ? "+" : ""}${outcome.net_return_percent}% after costs`;
  return outcome.reason ?? "closed";
}

// #516 owner-answer:chart-views-close-reasons-design: why a signal ended, from outcome.reason.
// Returns { text, code, tone } (tone: target | stop | time | null) or null while it has not ended.
const CLOSE_REASONS = Object.freeze({
  TARGET: ["target hit ✓", "target"], STOP: ["stop hit", "stop"], STOP_GAP: ["stop hit (gap)", "stop"],
  TIME_EXIT: ["time limit reached", "time"], LIQUIDATION: ["liquidated", "stop"],
});
const CANCEL_REASONS = Object.freeze({
  STOP_TOUCHED_FIRST: "price hit the stop before reaching the entry",
  NOT_ENTERED_IN_TIME: "entry price not reached in time",
  OPENED_BEYOND_TARGET: "price opened beyond the target before entry",
});
export function endReason(item) {
  const code = item?.outcome?.reason;
  if (typeof code !== "string" || !code) return null;
  if (item.status === "CLOSED") { const [text, tone] = CLOSE_REASONS[code] ?? [code, null]; return { text, code, tone }; }
  if (item.status === "CANCELLED") return { text: CANCEL_REASONS[code] ?? code, code, tone: null };
  return null;
}

// "6 min ago", from the API's created_at, against the clock given.
export function ago(iso, now = Date.now()) {
  const at = Date.parse(iso ?? "");
  if (!Number.isFinite(at)) return "—";
  const minutes = Math.max(0, Math.round((now - at) / 60000));
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} days ago`;
}

// The panel's list: the served items, narrowed by the panel's Active / Closed
// switch (the API filters coin, timeframe and stars; S4 has no stars, so it is
// kept by the star filter, as the API does).
export function listItems(body, show = "ACTIVE") {
  const items = Array.isArray(body?.items) ? body.items.filter((item) => validId(item?.signal_id) && PRACTICE_STATUSES.includes(item.status)) : [];
  if (show === "ACTIVE") return items.filter(isActive);
  if (show === "CLOSED") return items.filter((item) => !isActive(item));
  return items;
}

// What the engine says about itself, in plain words. null = running normally.
export function engineNote(body) {
  const reason = body?.engine?.disabled_reason ?? null;
  if (reason === "PRACTICE_SIGNALS_NOT_ENABLED") return "Engine off: new practice signals are not being looked for (TRADING_PLATFORM_PRACTICE_SIGNALS is not enabled). Stored signals are still shown.";
  if (reason === "LOCAL_RESEARCH_REQUIRED") return "Engine off: it runs in the local research environment only. Stored signals are still shown.";
  if (reason) return `Engine off (${reason}). Stored signals are still shown.`;
  if (body?.engine?.status === "NOT_STARTED") return "Engine starting: no candle has been evaluated since the API started.";
  return null;
}

// Whether the chart's coin and timeframe are evaluated at all.
export function chartCoverage(body, chart) {
  if (!chart) return { evaluated: false, text: "No chart loaded." };
  const coins = Array.isArray(body?.coins) ? body.coins : [];
  if (chart.market !== "usdm") return { evaluated: false, text: "Practice signals are for perpetual futures: switch to Futures to see them on the chart." };
  // The chart's perpetual or timeframe not resolved yet: nothing is said (never "null is not evaluated").
  if (!chart.symbol || !chart.timeframe) return { evaluated: false, text: null };
  if (!coins.includes(chart.symbol)) return { evaluated: false, text: `${chart.symbol} is not evaluated (coins: ${coins.join(", ") || "—"}).` };
  if (!PRACTICE_TIMEFRAMES.includes(chart.timeframe)) return { evaluated: false, text: `${chart.timeframe} is not evaluated (timeframes: 15m, 1h, 4h; S4 on 1d).` };
  return { evaluated: true, text: null };
}

// The signals the chart draws: the chart's own coin, market and timeframe,
// narrowed by the chart-menu toggles.
export function chartSignals(body, chart, settings) {
  if (!settings?.boxes || !chart || !Array.isArray(body?.items)) return [];
  return body.items.filter((item) => validId(item?.signal_id)
    && item.market === chart.market && item.coin === chart.symbol && item.timeframe === chart.timeframe
    && (isActive(item) ? settings.active : settings.closed)
    && settings.setups.includes(item.setup)
    && (isS4(item) || (Number.isInteger(item.stars) && item.stars >= settings.minStars)));
}

// One track-record row in words. Below `needed` closed signals nothing is judged.
export function recordRow(row) {
  const count = (name) => (Number.isInteger(row?.[name]) ? row[name] : null); // null: not sent, never 0
  const n = count("n");
  const needed = Number.isInteger(row?.needed) ? row.needed : 30;
  const judged = n >= Math.max(needed, 30) && row?.judgement === "judgeable" && decimal(row.win_percent) && Array.isArray(row.win_percent_range);
  const average = decimal(row?.average_r_after_costs) ? `${Number(row.average_r_after_costs) > 0 ? "+" : ""}${row.average_r_after_costs}R`
    : decimal(row?.average_net_return_percent) ? `${Number(row.average_net_return_percent) > 0 ? "+" : ""}${row.average_net_return_percent}%` : "—";
  return {
    n, needed,
    signals: count("signals"), open: count("open"), cancelled: count("cancelled"), wins: count("wins"), losses: count("losses"), zeros: count("zeros"), judged: Boolean(judged),
    won: judged ? `${row.win_percent}% (${row.win_percent_range[0]}–${row.win_percent_range[1]}%)` : "—",
    average: judged ? average : "—",
    judgement: judged ? "judgeable" : `too few to judge: ${n ?? "–"} / ${needed} closed`,
  };
}

// ---- mini-chart context (live view on only) ------------------------------------------

const BINANCE_FUTURES = "https://fapi.binance.com/fapi/v1/klines";
const STEP_MS = Object.freeze({ "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000 });

// Binance public perpetual candles around a signal, for its mini chart only:
// display, never evidence and never stored. null when anything is off.
export async function contextCandles(fetcher, signal, now = Date.now(), limit = 200) {
  const step = STEP_MS[signal?.timeframe];
  if (!step || typeof signal.coin !== "string" || !COIN.test(signal.coin)) return null;
  const ended = Date.parse(signal.outcome?.at ?? "");
  const end = Math.min(now, Number.isFinite(ended) ? ended + 10 * step : now);
  const url = `${BINANCE_FUTURES}?symbol=${signal.coin}&interval=${signal.timeframe}&endTime=${Math.floor(end)}&limit=${limit}`;
  try {
    const response = await fetcher(url, { method: "GET", credentials: "omit", cache: "no-store" });
    if (!response.ok) return null;
    const rows = await response.json();
    if (!Array.isArray(rows)) return null;
    return rows.filter((row) => Array.isArray(row) && Number.isFinite(row[0]) && [1, 2, 3, 4].every((i) => decimal(row[i])))
      .map((row) => ({ open_time: new Date(row[0]).toISOString(), open: row[1], high: row[2], low: row[3], close: row[4] }));
  } catch {
    return null;
  }
}

// Item 3 (#516 live check): context for the signal's mini chart from the Futures
// research data (GET /api/research/futures/{coin}?interval=, #768 refreshes it):
// up to 50 candles of the signal's timeframe around its candle, ending a few
// candles after it (or at the newest served candle). Research data, not live;
// null when it cannot be read (the mini chart then shows the stored candles only).
export const RESEARCH_CONTEXT_CANDLES = 50;
export async function researchContext(readFutures, fetcher, signal) {
  const step = STEP_MS[signal?.timeframe];
  if (!step || typeof signal.coin !== "string" || !COIN.test(signal.coin)) return null;
  const read = await readFutures(fetcher, signal.coin, signal.timeframe, 500).catch(() => null);
  const rows = Array.isArray(read?.body?.perp_candles) ? read.body.perp_candles : null;
  if (!rows) return null;
  const candles = rows.filter((c) => Number.isFinite(Date.parse(c?.open_time)) && [c.open, c.high, c.low, c.close].every(decimal))
    .map((c) => ({ open_time: c.open_time, open: c.open, high: c.high, low: c.low, close: c.close }));
  const signalOpen = Date.parse(signal.candle_close_time) - step;
  const at = candles.findIndex((c) => Date.parse(c.open_time) >= signalOpen);
  if (at === 0 && Date.parse(candles[0]?.open_time) > signalOpen) return null; // older than the served window
  const endIndex = at < 0 ? candles.length : Math.min(candles.length, at + 1 + 10);
  const window = candles.slice(Math.max(0, endIndex - RESEARCH_CONTEXT_CANDLES), endIndex);
  return window.length ? { candles: window, asOf: typeof read.body.as_of === "string" ? read.body.as_of : null } : null;
}
