// #705: read-only client for the OF5 recorded order-flow API (#699 / #703)
// and the pure mapping the desk draws from it.
//   GET /api/research/recorder/days                               pulled days, verified or not
//   GET /api/research/recorder/{market}/{symbol}/footprint?start&end&timeframe[&row]
//   GET /api/research/recorder/{market}/{symbol}/book?start&end[&row]&every
// Recorded (OF5) — not evidence. Cells and book rows are drawn exactly as
// served; a GAP bar or snapshot is never filled; nothing is computed,
// interpolated or estimated. A day not pulled (404) or not verified (422)
// draws nothing and says so.
import { API_ORIGIN } from "./runtime-config.mjs";

const BASE = "/api/research/recorder";
const CODE = /^[A-Z][A-Z0-9_]{2,63}$/;
const MINUTE_MS = 60_000;
export const DAY_MS = 86_400_000;
export const RECORDER_LABEL = "recorded (OF5) — not evidence";
// The recorded symbols and their stored row sizes (summaries.py FOOTPRINT_ROW / BOOK_ROW).
export const RECORDER_SYMBOLS = Object.freeze({
  BTCUSDT: Object.freeze({ footprintRow: 1, bookRow: 5 }),
  ETHUSDT: Object.freeze({ footprintRow: 0.1, bookRow: 0.5 }),
});
// recorder_api.py TIMEFRAMES (minutes per bar) and limits.
export const RECORDER_TIMEFRAMES = Object.freeze({ "1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": 1440 });
export const MAX_FOOTPRINT_DAYS = 31;
export const MAX_FOOTPRINT_BARS = 2000;
export const MAX_BOOK_SNAPSHOTS = 4320;
export const BOOK_EVERY_SECONDS = 5;
// Book reads are paged in aligned one-hour pages (720 snapshots at 5 s, under the 4320 limit).
export const BOOK_PAGE_MS = 3_600_000;
export const NOT_PULLED_TEXT = "not pulled yet — run recorder-pull";
export const UNVERIFIED_TEXT = "unverified — the pulled summary does not verify; nothing is drawn";
export const OUTSIDE_BOOK_TEXT = "outside recorded book range";

export const recorderMarket = (market) => (market === "futures" || market === "usdm" ? "usdm" : "spot");
export const recordedSymbol = (symbol) => (Object.hasOwn(RECORDER_SYMBOLS, String(symbol ?? "").toUpperCase()) ? String(symbol).toUpperCase() : null);
const iso = (ms) => new Date(ms).toISOString().replace(".000Z", "Z");
export const utcDay = (ms) => new Date(ms).toISOString().slice(0, 10);

async function get(fetcher, path) {
  let response;
  try {
    response = await fetcher(`${API_ORIGIN}${BASE}${path}`, { method: "GET", credentials: "omit", cache: "no-store", headers: { Accept: "application/json" } });
  } catch {
    return { error: { status: 0, code: null, reason: "The local research API is unreachable." } };
  }
  if (!response.ok) {
    let code = null;
    try {
      const problem = await response.json();
      if (typeof problem?.code === "string" && CODE.test(problem.code)) code = problem.code;
    } catch { /* the HTTP status is kept */ }
    return { error: { status: response.status, code } };
  }
  try {
    return { body: await response.json() };
  } catch {
    return { error: { status: response.status, code: null, reason: "unreadable response" } };
  }
}

export const readRecorderDays = (fetcher = globalThis.fetch) => get(fetcher, "/days");
// One UTC day of recorded footprint at the chart's timeframe (default row: the stored one).
export function readRecordedFootprint(fetcher, { market, symbol, timeframe, day }) {
  const start = Date.parse(`${day}T00:00:00Z`);
  return get(fetcher, `/${recorderMarket(market)}/${encodeURIComponent(symbol)}/footprint?start=${encodeURIComponent(iso(start))}&end=${encodeURIComponent(iso(start + DAY_MS))}&timeframe=${encodeURIComponent(timeframe)}`);
}
export function readRecordedBook(fetcher, { market, symbol, start, end, every = BOOK_EVERY_SECONDS }) {
  return get(fetcher, `/${recorderMarket(market)}/${encodeURIComponent(symbol)}/book?start=${encodeURIComponent(iso(start))}&end=${encodeURIComponent(iso(end))}&every=${every}`);
}

// The pulled days as served: Map(day → { verified, reason }).
export function daysFromBody(body) {
  const days = new Map();
  if (body?.label !== RECORDER_LABEL || body?.evidence !== false || !Array.isArray(body?.days)) return null;
  for (const item of body.days) {
    if (typeof item?.day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(item.day)) continue;
    days.set(item.day, { verified: item.verified === true, reason: typeof item.reason === "string" ? item.reason.slice(0, 200) : null });
  }
  return days;
}

// UTC days a time range touches, newest last, at most `max` (the newest ones).
export function utcDays(fromMs, toMs, max = MAX_FOOTPRINT_DAYS) {
  if (!(toMs > fromMs)) return [];
  const days = [];
  for (let t = Math.floor(fromMs / DAY_MS) * DAY_MS; t < toMs; t += DAY_MS) days.push(utcDay(t));
  return days.slice(-max);
}

// Aligned book pages covering [start, end): each inside one UTC day and at
// most MAX_BOOK_SNAPSHOTS snapshots at `every` seconds.
export function bookPages(start, end, every = BOOK_EVERY_SECONDS) {
  const span = Math.min(BOOK_PAGE_MS, MAX_BOOK_SNAPSHOTS * every * 1000);
  const pages = [];
  for (let t = Math.floor(start / span) * span; t < end; t += span) pages.push({ start: t, end: Math.min(t + span, Math.floor(t / DAY_MS) * DAY_MS + DAY_MS) });
  return pages;
}

const NUMBER = /^-?\d+(\.\d+)?$/;
// A served footprint day, checked against the request; else null (drawn: nothing).
export function footprintFromBody(body, { market, symbol, timeframe }) {
  if (body?.label !== RECORDER_LABEL || body?.evidence !== false || body.market !== recorderMarket(market) || body.symbol !== symbol || body.timeframe !== timeframe) return null;
  if (JSON.stringify(body.columns) !== JSON.stringify(["price", "buy_volume", "sell_volume", "buy_trades", "sell_trades"]) || !Array.isArray(body.bars) || !NUMBER.test(String(body.row))) return null;
  const minutes = RECORDER_TIMEFRAMES[timeframe];
  const bars = [];
  for (const bar of body.bars) {
    if (!Number.isInteger(bar?.t) || bar.t % (minutes * MINUTE_MS) !== 0) return null;
    if (bar.status === "GAP") {
      if (!Number.isInteger(bar.gap_minutes) || bar.gap_minutes < 1 || bar.gap_minutes > minutes) return null;
      bars.push({ t: bar.t, status: "GAP", gapMinutes: bar.gap_minutes });
      continue;
    }
    if (bar.status !== "OK" || !Array.isArray(bar.rows)) return null;
    const cells = new Map();
    for (const row of bar.rows) {
      if (!Array.isArray(row) || row.length !== 5 || ![row[0], row[1], row[2]].every((value) => NUMBER.test(String(value)))) return null;
      // bid = sell aggressor volume, ask = buy aggressor volume (as the live footprint).
      cells.set(String(row[0]), { bid: Number(row[2]), ask: Number(row[1]) });
    }
    bars.push({ t: bar.t, status: "OK", cells });
  }
  return { row: Number(body.row), minutes, bars };
}

// A served book page: snapshots exactly as served (OK rows, GAP kept); else null.
export function bookFromBody(body, { market, symbol }) {
  if (body?.label !== RECORDER_LABEL || body?.evidence !== false || body.market !== recorderMarket(market) || body.symbol !== symbol) return null;
  if (JSON.stringify(body.columns) !== JSON.stringify(["price", "bid_size", "ask_size"]) || !Array.isArray(body.snapshots) || !NUMBER.test(String(body.row))) return null;
  const snapshots = [];
  for (const item of body.snapshots) {
    if (!Number.isInteger(item?.t)) return null;
    if (item.status === "GAP") { snapshots.push({ t: item.t, status: "GAP", reason: typeof item.reason === "string" ? item.reason.slice(0, 80) : null }); continue; }
    if (item.status !== "OK" || !Array.isArray(item.rows) || !NUMBER.test(String(item.lo)) || !NUMBER.test(String(item.hi))) return null;
    const rows = [];
    for (const row of item.rows) {
      if (!Array.isArray(row) || row.length !== 3 || !row.every((value) => NUMBER.test(String(value)))) return null;
      rows.push([Number(row[0]), Number(row[1]) + Number(row[2])]);
    }
    snapshots.push({ t: item.t, status: "OK", lo: Number(item.lo), hi: Number(item.hi), rows });
  }
  return { row: Number(body.row), every: Number(body.every_seconds) || BOOK_EVERY_SECONDS, snapshots };
}

// A request's outcome as a day state.
export function dayState(result) {
  if (result?.error?.status === 404 && result.error.code === "RECORDER_DAY_MISSING") return "not-pulled";
  if (result?.error?.status === 422 && result.error.code === "RECORDER_DAY_UNVERIFIED") return "unverified";
  return result?.error ? "error" : "ok";
}

// The recorded store: days, footprint days and book pages, fetched on demand
// (one request per day or page, never past the API limits) and cached; onChange
// redraws. A request already in flight is not repeated; a failed one is
// retried after `retryMs`.
export function createRecorderHistory({ fetcher = globalThis.fetch, onChange = () => {}, now = () => Date.now(), retryMs = 60_000 } = {}) {
  let days = null; // { at, map, error }
  let daysPending = null;
  const footprints = new Map(); // key → { at, state, data }
  const books = new Map();
  const pending = new Set();
  const stale = (entry) => entry && entry.state !== "ok" && now() - entry.at > retryMs;
  const loadDays = () => {
    if (daysPending || (days && now() - days.at < retryMs)) return;
    daysPending = readRecorderDays(fetcher).then((result) => {
      const map = result.body ? daysFromBody(result.body) : null;
      days = { at: now(), map, error: map ? null : (result.error ?? { status: 200, code: null }) };
      daysPending = null;
      onChange();
    });
  };
  const load = (cache, key, request, parse) => {
    if (pending.has(key)) return;
    pending.add(key);
    request().then((result) => {
      const state = dayState(result);
      const data = state === "ok" ? parse(result.body) : null;
      cache.set(key, { at: now(), state: state === "ok" && !data ? "error" : state, data });
      pending.delete(key);
      onChange();
    });
  };
  const summary = () => {
    if (!days) return { status: "loading" };
    if (!days.map) return { status: "error", error: days.error };
    const verified = [...days.map].filter(([, item]) => item.verified).map(([day]) => day);
    return { status: "ready", count: verified.length, last: verified.at(-1) ?? null, unverified: days.map.size - verified.length };
  };
  return {
    days: () => { loadDays(); return summary(); },
    // Recorded footprint for the candles [from, to) of one chart: per day
    // ok / not-pulled / unverified / error, plus the served bars.
    footprint({ market, symbol, timeframe, from, to }) {
      const name = recordedSymbol(symbol);
      if (!name) return { status: "unsupported", reason: "the recorder records BTCUSDT and ETHUSDT only" };
      if (!RECORDER_TIMEFRAMES[timeframe]) return { status: "unsupported", reason: `no recorded footprint for ${timeframe} (served: ${Object.keys(RECORDER_TIMEFRAMES).join(", ")})` };
      loadDays();
      if (!days) return { status: "loading" };
      if (!days.map) return { status: "error", error: days.error };
      const out = { status: "ready", days: [], bars: [], row: RECORDER_SYMBOLS[name].footprintRow, minutes: RECORDER_TIMEFRAMES[timeframe] };
      for (const day of utcDays(from, to)) {
        const listed = days.map.get(day);
        if (!listed) { out.days.push({ day, state: "not-pulled" }); continue; }
        if (!listed.verified) { out.days.push({ day, state: "unverified", reason: listed.reason }); continue; }
        const key = `${recorderMarket(market)}|${name}|${timeframe}|${day}`;
        const entry = footprints.get(key);
        if (!entry || stale(entry)) {
          load(footprints, key, () => readRecordedFootprint(fetcher, { market, symbol: name, timeframe, day }), (body) => footprintFromBody(body, { market, symbol: name, timeframe }));
          out.days.push({ day, state: "loading" });
          continue;
        }
        out.days.push({ day, state: entry.state });
        if (entry.state === "ok") out.bars.push(...entry.data.bars);
      }
      return out;
    },
    // Recorded book snapshots over [from, to) in aligned pages.
    book({ market, symbol, from, to }) {
      const name = recordedSymbol(symbol);
      if (!name || !(to > from)) return { status: "unsupported" };
      loadDays();
      if (!days) return { status: "loading" };
      if (!days.map) return { status: "error", error: days.error };
      const out = { status: "ready", pages: [], snapshots: [], row: RECORDER_SYMBOLS[name].bookRow };
      for (const page of bookPages(from, to)) {
        const day = utcDay(page.start);
        const listed = days.map.get(day);
        if (!listed) { out.pages.push({ ...page, state: "not-pulled" }); continue; }
        if (!listed.verified) { out.pages.push({ ...page, state: "unverified" }); continue; }
        const key = `${recorderMarket(market)}|${name}|${page.start}`;
        const entry = books.get(key);
        if (!entry || stale(entry)) {
          load(books, key, () => readRecordedBook(fetcher, { market, symbol: name, start: page.start, end: page.end }), (body) => bookFromBody(body, { market, symbol: name }));
          out.pages.push({ ...page, state: "loading" });
          continue;
        }
        out.pages.push({ ...page, state: entry.state });
        if (entry.state === "ok") out.snapshots.push(...entry.data.snapshots.filter((item) => item.t >= from && item.t < to));
      }
      return out;
    },
  };
}

// The footprint state the layer draws: recorded bars (cells exactly as served,
// GAP kept) and, where a candle opened after the live view connected or has
// no recorded bar, the live cells. `until` is the end of the last recorded OK
// bar (the recorded → live handover).
export function mergeRecordedFootprint(live, recorded) {
  if (!recorded || recorded.status !== "ready") return live;
  const step = recorded.minutes * MINUTE_MS;
  const cells = new Map();
  const gaps = new Map();
  let until = null;
  for (const bar of recorded.bars) {
    if (bar.status === "OK") { cells.set(bar.t, bar.cells); until = Math.max(until ?? -Infinity, bar.t + step); } else gaps.set(bar.t, bar.gapMinutes);
  }
  const connectedAt = live?.connectedAt ?? null;
  const merged = new Map(cells);
  for (const [open, liveCells] of live?.footprint ?? []) {
    if (!merged.has(open) || (Number.isFinite(connectedAt) && open >= connectedAt)) { merged.set(open, liveCells); gaps.delete(open); }
  }
  return {
    ...(live ?? {}),
    footprint: merged,
    liveConnected: Boolean(live),
    recorded: { cells, gaps, until, row: recorded.row, minutes: recorded.minutes, days: recorded.days, label: RECORDER_LABEL },
  };
}

// One line for the desk: drawn days and the not-pulled / unverified ones.
export function recordedStatusText(recorded, summary = null) {
  if (!recorded) return null;
  if (recorded.status === "unsupported") return `Recorded (OF5): ${recorded.reason}`;
  if (recorded.status === "loading") return "Recorded (OF5): reading…";
  if (recorded.status === "error") return `Recorded (OF5): unavailable (HTTP ${recorded.error?.status ?? "?"}${recorded.error?.code ? ` ${recorded.error.code}` : ""}); nothing is drawn`;
  const count = (state) => recorded.days.filter((item) => item.state === state).length;
  const days = (n) => `${n} day${n === 1 ? "" : "s"}`;
  const parts = [`${RECORDER_LABEL} · ${days(count("ok"))} drawn`];
  if (count("not-pulled")) parts.push(`${days(count("not-pulled"))} ${NOT_PULLED_TEXT}`);
  if (count("unverified")) parts.push(`${days(count("unverified"))} unverified (nothing drawn)`);
  if (count("error")) parts.push(`${days(count("error"))} unreadable (nothing drawn)`);
  if (count("loading")) parts.push(`${count("loading")} reading…`);
  if (summary?.status === "ready") parts.push(`Recorded days: ${summary.count}${summary.last ? ` (last ${summary.last})` : ""}`);
  return parts.join(" · ");
}
