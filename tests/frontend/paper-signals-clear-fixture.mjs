// SYNTHETIC worlds for the clearer drawing of the paper signals (#516): one signal of any rule at any moment of its
// life, on an invented walk, with the owner's own chart settings. Every candle, price and answer is invented.
import { AUTHORITY, paperBody, signal } from "./signal-lists-fixture.mjs";
import { note, EXACT } from "./paper-record-fixture.mjs";
import { information, paperPage, vtPages, walkBody } from "./signal-pages-fixture.mjs";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
export const SIGNAL_AT = Date.parse("2027-01-12T08:00:00Z");
export const ENTRY_AT = SIGNAL_AT + 15 * MINUTE;
export const RULES = { "r2-1h": ["1h", 24], "t3-4h": ["4h", 48], "t1-4h": ["4h", 240] };
const iso = (at) => new Date(at).toISOString().replace(".000", "");
const seen = note(true, true, iso(ENTRY_AT + MINUTE));

// `stage`: waiting, passed (its entry time has come, the price has not), entered, open, ended, taken-not, left-out.
// `minutes`: the page's time, after the entry. `mark`: a saved note. `far`: how much the last candles move, as a share.
export function world({ rule = "r2-1h", side = "long", stage = "entered", minutes = 1, mark = !["waiting", "left-out", "not-taken"].includes(stage), coin = "BTCUSDT", far = 0, exit = 7 * HOUR, information: sent = true, change = () => {} } = {}) {
  const [interval] = RULES[rule];
  const now = ENTRY_AT + minutes * MINUTE;
  const bodies = {};
  const body = (name, step) => (bodies[`${name} ${step}`] ??= { ...walkBody(name, step, { now, count: 500, size: step === "1d" ? 0.02 : 0.004, steer: (at, length) => (name === coin && far && at >= ENTRY_AT - length + 1 ? far : 0) }), as_of: iso(now - MINUTE), provenance: [{ fetched_at: iso(now - MINUTE) }] });
  const candles = body(coin, interval).perp_candles;
  const start = Number(candles.findLast((one) => Date.parse(one.open_time) < SIGNAL_AT).close);
  const stop = start * (side === "long" ? 0.985 : 1.015);
  const prices = { entry_price: start.toFixed(2), stop_price: stop.toFixed(2) };
  const own = { signal_id: `${rule}:${coin}:${side}:${iso(SIGNAL_AT)}`, member_key: rule, coin, side, signal_at: iso(SIGNAL_AT), entry_at: iso(ENTRY_AT), mark: mark ? seen : null, can_mark: !mark };
  const sizes = { size_usdt: "137.00", risk_usdt: "4.65" };
  const page = (row, more = {}) => ({ ...paperPage(row, more), signal_close: start.toFixed(2) });
  const paper = paperBody((b) => {
    Object.assign(b, { open_trades: [], signals_not_taken: [] });
    b.finished_trades = { count: 0, gained: 0, trades: [] };
    b.today.signals = [];
    b.today.exits = [];
    const info = sent ? { ...information(coin, side), ...prices } : null;
    if (["waiting", "passed"].includes(stage)) b.today.signals.push(signal("WAITING_FOR_ENTRY", { ...own, about: { ...prices, ...sizes } }));
    if (stage === "left-out") b.today.signals.push(signal("WAITING_FOR_ENTRY", { ...own, likely_reason: "a trade was open" }));
    if (stage === "entered") b.today.signals.push(signal("ENTERED", { ...own, ...EXACT, ...prices }));
    if (stage === "open") b.open_trades.push({ ...own, ...prices, ...sizes, last_price: "1", open_result_after_entry_cost_usdt: "0.11", latest_exit_at: iso(ENTRY_AT + RULES[rule][1] * HOUR) });
    if (stage === "ended") { const row = candles.findLast((one) => Date.parse(one.open_time) <= ENTRY_AT + exit); b.finished_trades = { count: 1, gained: 0, trades: [{ ...own, ...prices, ...sizes, exit_at: iso(ENTRY_AT + exit), exit_price: Number(row.open).toFixed(2), exit_reason: "time", result_after_costs_1_5x_usdt: "-1.11" }] }; }
    if (stage === "not-taken") { const { entry_at: _, mark: __, can_mark: ___, ...row } = own; b.signals_not_taken.push({ ...row, reason: "a trade was open" }); }
    for (const row of [...b.today.signals, ...b.open_trades, ...b.finished_trades.trades]) row.page = page(row, stage === "left-out" ? { for_information: info } : {});
    for (const row of b.signals_not_taken) row.page = page(row, { for_information: info });
    change(b, { own, prices, page });
  });
  return { key: `paper:${own.signal_id}`, interval, start, stop, now, paper, vt: vtPages(), candles: body, bodies };
}

// Every key level there can be, around a price: most of them close together, as on his own chart.
const NAMES = ["prior_day_high", "prior_day_low", "prior_day_vah", "prior_day_poc", "prior_day_val", "hours48_high", "hours48_low", "hours48_vah", "hours48_poc", "hours48_val", "prior_week_high", "prior_week_low", "today_high", "today_low"];
export const allLevels = (coin, start, now) => ({ notice: "SYNTHETIC", authority: AUTHORITY, label: "Key levels (signal engine)", note: "SYNTHETIC", rules_version: "practice-signals-v1", as_of: iso(now - 5 * MINUTE),
  items: [{ coin, status: "CURRENT", reason: null, left_out: [], today_forming: null, levels: NAMES.map((name, index) => ({ name, group: name.replace(/_(high|low|poc|vah|val)$/, ""), label: `SYNTHETIC ${name}`, calculation: "SYNTHETIC",
    period: { start: iso(now - 48 * HOUR), end: iso(now - 24 * HOUR) }, price: (start * (1 + 0.0021 * (index - 6.5))).toFixed(2), used_by: { trigger: [], second_level: [], target: [] }, inputs_sha256: "0".repeat(64) })) }] });
