// SYNTHETIC worlds for the cards "Your mark is needed" with their reasons (#516): one signal at a moment of its life, its
// figures worked out from the invented candles, the rules' old results as invented sentences. Nothing is market data.
import { signal } from "./signal-lists-fixture.mjs";
import { information, paperPage, strength } from "./signal-pages-fixture.mjs";
import { world } from "./paper-signals-clear-fixture.mjs";

export const HOUR = 3_600_000;
export const SENTENCES = { T1: "T1 on old years: SYNTHETIC +1.11 USDT on 9 trades. Not proven.", R2: "R2 on old years: SYNTHETIC +2.22 USDT on 8 trades. Not proven.", T3: "T3 on old years: SYNTHETIC +3.33 USDT on 7 trades. Not proven." };
export const REASONS = { costs: ["YES", 1, 1, "Stop 1.5% away: costs 4.1% of the risk (SYNTHETIC)"], trend: ["NO", 0, 1, "4h trend down, 1D trend down: trading against it (SYNTHETIC)"], event_risk: ["YES", 1, 1, "No high-impact event in the next 12 h (SYNTHETIC)"] };
const STEP = { "1h": HOUR, "4h": 4 * HOUR };
const iso = (at) => new Date(at).toISOString().replace(".000", "");

// What the API would send for these candles up to the signal: the averages, the distance and the trend strength.
function valuesOf(rule, side, rows) {
  const up = side === "long";
  const last = Number(rows.at(-1).close);
  const ema = (days) => rows.reduce((value, one) => (value === null ? Number(one.close) : value + (Number(one.close) - value) * 2 / (days + 1)), null);
  if (rule === "t1-4h") { const [fast, slow] = [ema(20), ema(50)].sort((a, b) => (up ? b - a : a - b)); return { values: { ema20: fast.toFixed(6), ema50: slow.toFixed(6), atr: "1" } }; }
  if (rule === "t3-4h") return { values: { adx_before: "23.1", adx: "26.4", plus_di: up ? "28.2" : "14.1", minus_di: up ? "14.1" : "28.2" } };
  return { values: { day_average: (last * (up ? 1.012 : 0.988)).toFixed(6), atr: "1", distance_in_atr: up ? "-2.13" : "2.13", ema200_slope: up ? "0.4" : "-0.4" } };
}
// As world(), not marked unless `mark` says so, with everything the new cards show.
export function markWorld({ rule = "r2-1h", side = "long", coin = "BTCUSDT", change = () => {}, mark = false, page: more = {}, ...options } = {}) {
  return world({ rule, side, coin, mark, ...options, change: (b, given) => {
    const all = [...b.today.signals, ...b.open_trades, ...b.finished_trades.trades, ...b.signals_not_taken];
    b.rule_sentences_on_old_years = { ...SENTENCES };
    b.marks.with_reasons = { status: "NEVER_ON", since: null, before: null, after: null };
    for (const row of all) if (row.page?.status === "SHOWN") Object.assign(row.page, { strength: strength(2, REASONS), ...more });
    b.ownCandles = (rows) => { // filled by withValues(), when the candles are there
      const known = rows.filter((one) => Date.parse(one.open_time) + STEP[rule.split("-")[1]] <= Date.parse(given.own.signal_at));
      for (const row of [...b.today.signals, ...b.open_trades, ...b.finished_trades.trades, ...b.signals_not_taken]) if (row.page?.status === "SHOWN" && row.signal_id === given.own.signal_id) Object.assign(row.page, valuesOf(rule, side, known), more);
    };
    change(b, given);
  } });
}
// The same, with the values that belong to its candles.
export function withValues(one, coin = "BTCUSDT") {
  one.paper.ownCandles(one.candles(coin, one.interval).perp_candles);
  delete one.paper.ownCandles;
  return one;
}
// `one` on the candles and prices of a later moment (`late`, a world of the same signal), up to its own time: the invented walk begins
// at another candle for another time, so the same signal at two moments needs the candles of the later one.
export function onCandlesOf(one, late, coin = "BTCUSDT") {
  const swap = (value) => value.toFixed(2);
  const ownCandles = one.paper.ownCandles;
  const text = JSON.stringify(one.paper).replaceAll(swap(one.start), swap(late.start)).replaceAll(swap(one.stop), swap(late.stop));
  const fresh = JSON.parse(text);
  Object.assign(one.paper, fresh, { ownCandles });
  const rows = (name, step) => { const body = late.candles(name, step); const keep = (list) => list.filter((row) => Date.parse(row.open_time) <= one.now); return { ...body, perp_candles: keep(body.perp_candles), mark_candles: keep(body.mark_candles) }; };
  return { ...one, start: late.start, stop: late.stop, candles: rows, coin };
}
// A later signal in the same coin, one hour or more after the trade that waits for its note. `state`: "left-out" or "not-taken".
export function laterSignal(b, { own, prices }, { state = "left-out", rule = "t3-4h", side = "short", at = "2027-01-12T12:00:00Z", sent = false } = {}) {
  const row = { signal_id: `${rule}:${own.coin}:${side}:${at}`, member_key: rule, coin: own.coin, side, signal_at: at };
  const close = (Number(prices.entry_price) * 1.0137).toFixed(2);
  const shown = { ...paperPage(row), strength: strength(2, REASONS), signal_close: close, for_information: { ...information(own.coin, side), entry_price: close, stop_price: (Number(close) * 1.0219).toFixed(2) } };
  row.page = sent ? shown : { status: "AFTER_YOUR_NOTE", signal_id_to_mark: own.signal_id };
  if (state === "not-taken") b.signals_not_taken.push({ ...row, reason: "over 2% at risk on this side" });
  else b.today.signals.push(signal("WAITING_FOR_ENTRY", { ...row, entry_at: iso(Date.parse(at) + HOUR / 4), exact_at: iso(Date.parse(at) + HOUR / 2), likely_reason: "over 2% at risk on this side", about: null, mark: null, can_mark: true }));
  return row;
}
