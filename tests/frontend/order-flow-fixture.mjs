// SYNTHETIC answers of GET /api/research/order-flow-paper (#516): every state of the design's
// States board. Every signal, price, result and time is invented; nothing is market data.
import { NOW } from "./signal-lists-fixture.mjs";
import { BASE } from "./signal-pages-fixture.mjs";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
export const PRICE_AT = NOW - 4_000;
const DAY_START = Math.floor(NOW / (24 * HOUR)) * 24 * HOUR;

// A price `percent` of the way in the trade's favour (or against it), as text.
const move = (coin, side, percent) => (BASE[coin] * (1 + (side === "buy" ? 1 : -1) * percent / 100)).toFixed(2);
const figure = (value, more = {}) => ({ reason: null, ended_at: null, result_1x_usdt: value, result_1_5x_usdt: value, ...more });
export const open = (value, place = 0.4) => ({ state: "OPEN", about: figure(value, { price_at: PRICE_AT, place }), final: null, is_final: false });
export const ended = (value, reason, at, final = null) => ({ state: "ENDED", about: figure(value, { reason, ended_at: at }), final: final === null ? null : figure(final, { reason, ended_at: at }), is_final: final !== null });
export const waiting = { state: "WAITING", entered_at: null, about: null, final: null, is_final: false };
export const unknown = (reason = null) => ({ state: "RESULT_NOT_KNOWN", reason, about: null, final: null, is_final: false });
export const refused = { state: "REFUSED_OVER_THE_CAP", reason: "costs above 10%", cost_percent: "12.5", about: null, final: null, is_final: false };
export const notTaken = (reason) => ({ state: "NOT_TAKEN", reason, entry: null, stop: null, target: null, entered_at: null, limit_at: null, size: null, cost_percent: null, about: null, final: null, is_final: false });

const PARTS = {
  OF1: [{ name: "SYNTHETIC heavy selling in the minute after the break", value: "412", limit: "265", state: "yes", known: 7, needed: 7, reason: null }, { name: "SYNTHETIC move of the price", value: "6", limit: "12", state: "yes", known: 7, needed: 7, reason: null }],
  OF2: [{ name: "SYNTHETIC heavy buying both times", value: "188", limit: "120", state: "yes", known: 7, needed: 7, reason: null }],
  OF3: [{ name: "SYNTHETIC heavy buying at the break", value: "301", limit: "244", state: "yes", known: 7, needed: 7, reason: null }, { name: "SYNTHETIC orders above the level", value: "18", limit: "30", state: "yes", known: 24, needed: 24, reason: null }],
};
// One signal with its eight trades. `close` and `wide`: what is different at 120 seconds.
export function flowSignal(id, { strategy = "OF1", coin = "BTCUSDT", side = "buy", minutes = 240, group = "WITH_ORDER_FLOW", close = open("0.34"), wide = open("0.17", 0.3), same = false, ...more } = {}) {
  const at = NOW - minutes * MINUTE;
  const trade = (kind, delay) => {
    const percent = kind === "wide" ? 1.6 : 0.8;
    const base = { delay_seconds: delay, stop_kind: kind, same_trade: same, reason: null, planned_entry_at: at + delay * 1000, entered_at: at + delay * 1000, entry: BASE[coin].toFixed(2), stop: move(coin, side, same ? -1.7 : -percent), target: move(coin, side, same ? 3.4 : 2 * percent),
      limit_at: at + 12 * HOUR + delay * 1000, size: kind === "wide" ? "0.005" : "0.010", cost_percent: same ? "9.4" : kind === "wide" ? "10" : "20" };
    return { ...base, ...(kind === "wide" && !same ? wide : close) };
  };
  const trades = [2, 30, 60, 120].flatMap((delay) => ["close", "wide"].map((kind) => trade(kind, delay)));
  const own = trades.filter((one) => one.delay_seconds === 120);
  const active = own.some((one) => ["WAITING", "OPEN"].includes(one.state));
  const taken = own.filter((one) => ["ENDED", "RESULT_NOT_KNOWN"].includes(one.state));
  const final = !active && taken.length > 0 && taken.every((one) => one.is_final);
  const value = own[0].final?.result_1_5x_usdt;
  return { id: `SYNTHETIC-${id}`, event: `SYNTHETIC-event-${id}`, strategy, coin, side, d: 1, flag: true, pattern: true, volume: true, trend_4h: "up", btc_28d: "up", provisional: false, group, parts: PARTS[strategy], in_his_hours: true,
    alert: "published within 30 seconds", times: { pattern_complete: at, input_ready: at + 900, decided: at + 1_100, published: at + 2_800, seen: null, planned_entry: at + 120_000 }, tab: active ? "ACTIVE" : "CLOSED",
    outcome: final && more.confirmed !== false ? (!/[1-9]/.test(value) ? "EVEN" : value.startsWith("-") ? "LOSS" : "WIN") : null, final, confirmed: final ? true : null, in_the_check: final, live_flag: true, marks: [], beside_open_trade: null, can_be_seen: active, trades, ...more };
}
const late = (minutes, seconds) => { const at = NOW - minutes * MINUTE; return { pattern_complete: at, input_ready: at + 900, decided: at + 1_100, published: at + seconds * 1000, seen: null, planned_entry: at + 120_000 }; };
const found = (minutes) => ({ ...late(minutes, 1), decided: null, published: null });
const part = (state, more = {}) => [{ ...PARTS.OF3[0], state, ...more }];
const old = 26 * 60;
const at = (minutes) => NOW - minutes * MINUTE;
// Every state of the board: [name, signal].
export const STATES = [
  ["waiting", flowSignal("waiting", { coin: "ETHUSDT", side: "sell", minutes: 1, close: waiting, wide: waiting, beside_open_trade: "against" })],
  ["open", flowSignal("open", { minutes: 241 })],
  ["one-ended", flowSignal("one-ended", { strategy: "OF2", side: "sell", minutes: 300, close: ended("6.27", "target", at(246)), wide: open("1.27", 0.6) })],
  ["same", flowSignal("same", { strategy: "OF2", coin: "ETHUSDT", minutes: 330, same: true, close: open("0.88"), in_his_hours: false })],
  ["ended-about", flowSignal("ended-about", { coin: "ETHUSDT", minutes: 360, close: ended("-4.99", "stop", at(180)), wide: ended("-4.96", "stop", at(40)) })],
  ["back", flowSignal("back", { minutes: 242, tab: "ACTIVE", close: unknown("What happened from 13:20 to 13:34 is not known until the check."), wide: unknown("What happened from 13:20 to 13:34 is not known until the check."), can_be_seen: false })],
  ["not-taken", flowSignal("not-taken", { strategy: "OF2", side: "sell", minutes: 1320, close: notTaken("the stop would be 2.3% away. The limit is 2%"), wide: notTaken("the stop would be 2.3% away. The limit is 2%") })],
  ["provisional", flowSignal("provisional", { minutes: 243, provisional: true })],
  ["wide-refused", flowSignal("wide-refused", { minutes: 244, close: { ...open("0.06"), cost_percent: "25" }, wide: refused })],
  ["late", flowSignal("late", { minutes: 245, group: "COULD_NOT_HAVE_TAKEN", alert: "late", times: late(245, 48), can_be_seen: false })],
  ["final", flowSignal("final", { coin: "ETHUSDT", minutes: old, close: ended("-4.99", "stop", at(old - 200), "-4.99"), wide: ended("0.14", "time", at(old - 720), "0.14") })],
  ["changed", flowSignal("changed", { strategy: "OF3", minutes: old + 60, alert: "changed", marks: ["changed by the check"], close: ended("1.45", "time", at(old - 660), "1.33"), wide: ended("1.09", "time", at(old - 660), "1.00") })],
  ["not-confirmed", flowSignal("not-confirmed", { coin: "ETHUSDT", minutes: old + 90, confirmed: false, close: ended("6.66", "target", at(old - 200), "6.66"), wide: ended("7.77", "time", at(old - 630), "7.77") })],
  ["result-unknown", flowSignal("result-unknown", { strategy: "OF3", minutes: old + 120, in_the_check: true, close: ended("-4.83", "stop", at(old - 60), "-4.83"), wide: unknown() })],
  ["found", flowSignal("found", { coin: "ETHUSDT", minutes: old + 150, group: "COULD_NOT_HAVE_TAKEN", alert: "not alerted", times: found(old + 150), close: ended("6.50", "target", at(old - 60), "6.50"), wide: ended("2.43", "time", at(old - 570), "2.43"), can_be_seen: false })],
  ["marks", flowSignal("marks", { minutes: old + 180, marks: ["repaired from public trades", "exit cost assumed", "book part differed"], close: ended("0", "time", at(old - 540), "0"), wide: ended("1.00", "time", at(old - 540), "1.00") })],
  ["win", flowSignal("win", { coin: "ETHUSDT", side: "sell", minutes: old + 400, in_his_hours: false, close: ended("3.08", "time", at(old - 320), "3.08"), wide: refused })],
  ["price-only", flowSignal("price-only", { strategy: "OF2", coin: "ETHUSDT", minutes: 200, group: "PRICE_PATTERN_ONLY", parts: part("no", { name: "SYNTHETIC heavy selling at the second low", value: "31", limit: "120" }), can_be_seen: false })],
  ["not-known", flowSignal("not-known", { strategy: "OF3", side: "sell", minutes: 100, group: "ORDER_FLOW_NOT_KNOWN", parts: [...part("yes"), ...part("unknown", { name: "SYNTHETIC orders below the level", value: null, known: 9, needed: 24, reason: "The order book is not long enough yet" })], close: open("-2.94", 0.1), wide: open("-1.47", 0.2), can_be_seen: false })],
];
export const keyOf = (name) => `flow:SYNTHETIC-${name}`;
export const feed = (more = {}) => ({ state: "OK", since: null, waiting_for: null, coins: Object.fromEntries(["BTCUSDT", "ETHUSDT"].map((coin) => [coin, { trades: { lost_since: null }, book: { lost_since: null } }])), last_message_at: PRICE_AT, running_since: NOW - 5 * HOUR, clock_difference_ms: 40, clock_checked_at: NOW - HOUR, as_of: NOW - 1_000, off: null, ...more });
export const flowBody = (change = () => {}, signals = STATES.map(([, one]) => one)) => {
  const body = structuredClone({ label: "SYNTHETIC label.", notice: "SYNTHETIC notice of the order-flow list.", by_hand: "SYNTHETIC: “By hand” is an entry 120 seconds after the signal: an assumption, not his measured speed.", table_note: "SYNTHETIC note of the table.", status: "RUNNING", reason: null, mode: "LIVE", from: Date.parse("2027-01-01T00:00:00Z"), until: null, approval: "SYNTHETIC",
    last_check: DAY_START + 2 * HOUR, missing_data: [], feed: feed(), counts: null, signals: [...signals].sort((a, b) => b.times.pattern_complete - a.times.pattern_complete), rehearsal: null, broken_log_lines: 0,
    monthly_table: ["close", "wide"].flatMap((stop_kind) => ["OF1", "OF2", "OF3"].map((strategy) => ({ strategy, stop_kind, with: 6, without: 11, difference: null }))) });
  const count = (list) => Object.fromEntries(["WITH_ORDER_FLOW", "ORDER_FLOW_NOT_KNOWN", "COULD_NOT_HAVE_TAKEN", "PRICE_PATTERN_ONLY"].map((group) => [group, list.filter((one) => one.group === group).length]));
  body.counts = { his_hours: count(body.signals.filter((one) => one.in_his_hours)), all_hours: count(body.signals) };
  change(body);
  return body;
};
// The same signals after the price moved: only what follows the price is different.
export const priceMoved = (body, value, place) => { const next = structuredClone(body); for (const one of next.signals) for (const trade of one.trades) if (trade.state === "OPEN") Object.assign(trade.about, { result_1x_usdt: value, result_1_5x_usdt: value, place }); return next; };
export const withPage = (signal) => ({ ...signal, page: { levels: { values: { prior_day_high: String(BASE[signal.coin] * 1.012), hours48_low: String(BASE[signal.coin] * 0.995) }, not_known: { prior_day_vah: "CANDLES_MISSING" } }, event_risk: { status: "KNOWN", high_impact_ahead: false, hours: 12, event: null, reason: null } } });
