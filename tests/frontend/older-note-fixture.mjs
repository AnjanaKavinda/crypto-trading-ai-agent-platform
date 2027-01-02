// SYNTHETIC worlds for "the older note first" (#516): two or three trades of the Paper record in one coin, on an invented walk,
// as the API sends them today and as the newer one does. Every candle, price, result and note is invented; nothing is market data.
import { note } from "./paper-record-fixture.mjs";
import { AUTHORITY, paperBody, signal } from "./signal-lists-fixture.mjs";
import { information, paperPage, strength, vtPages, walkBody } from "./signal-pages-fixture.mjs";
import { REASONS, SENTENCES } from "./paper-mark-fixture.mjs";

const MINUTE = 60_000;
export const HOUR = 60 * MINUTE;
export const at = (time, day = 12) => Date.parse(`2027-01-${day}T${time}:00Z`);
export const iso = (time) => new Date(time).toISOString().replace(".000", "");
const HOLD = { "r2-1h": 24, "t3-4h": 48, "t1-4h": 240 };
export const idOf = ({ rule, coin = "ETHUSDT", side = "long", time }) => `${rule}:${coin}:${side}:${iso(time)}`;
export const keyOf = (one) => `paper:${idOf(one)}`;
// A: T1, Buy, 12 Jan 13:30 (Colombo), entry 13:45. B: R2, Buy, 14:30, entry 14:45. C: T3, Sell, 17:30, entry 17:45.
export const A = { rule: "t1-4h", time: at("08:00"), stage: "open" };
export const B = { rule: "r2-1h", time: at("09:00"), stage: "waiting" };
export const C = { rule: "t3-4h", side: "short", time: at("12:00"), stage: "waiting" };
// A note saved some minutes after the signal; `late`: one that came too late.
export const noted = (one, minutes = 10, late = false) => ({ ...one, mark: note(true, true, iso(one.time + minutes * MINUTE), late ? "the trade had ended" : null) });

// `far`: how much each candle after `from` moves, as a share: the trade without a note goes far up or far down.
// A trade's `stage`: waiting (also after its entry time), left-out, entered, open, ended, finished, not-taken; `exit`: stop or time.
export function olderWorld({ trades = [A, B], now = at("09:07"), far = 0, from = at("08:15"), change = () => {} } = {}) {
  const bodies = {};
  const candles = (coin, step) => (bodies[`${coin} ${step}`] ??= { ...walkBody(coin, step, { now, count: 500, size: step === "1d" ? 0.02 : 0.004, steer: (open, length) => (coin === "ETHUSDT" && far && open >= from - length + 1 ? far : 0) }), as_of: iso(now - MINUTE), provenance: [{ fetched_at: iso(now - MINUTE) }] });
  const priceAt = (coin, time) => Number(candles(coin, "1h").perp_candles.findLast((one) => Date.parse(one.open_time) < time).close);
  const paper = paperBody((b) => {
    Object.assign(b, { open_trades: [], signals_not_taken: [], differences: [], rule_sentences_on_old_years: { ...SENTENCES } });
    b.today.signals = [];
    b.today.exits = [];
    const finished = [];
    for (const trade of trades) {
      const { rule, coin = "ETHUSDT", side = "long", time, stage, mark = null, exit = "time" } = trade;
      const entry = time + 15 * MINUTE;
      const [start, last] = [priceAt(coin, time), priceAt(coin, now)];
      const prices = { entry_price: start.toFixed(2), stop_price: (start * (side === "long" ? 0.985 : 1.015)).toFixed(2), size_usdt: (137 + start / 1000).toFixed(2), risk_usdt: (4 + start / 10000).toFixed(2) };
      const gain = ((last - start) * (side === "long" ? 1 : -1) / start * 137).toFixed(2);
      const row = { signal_id: idOf(trade), member_key: rule, coin, side, signal_at: iso(time), entry_at: iso(entry), exact_at: iso(entry + 15 * MINUTE), latest_exit_at: iso(entry + HOLD[rule] * HOUR), mark, can_mark: !mark && !["ended", "finished", "not-taken"].includes(stage) };
      row.page = { ...paperPage(row), strength: strength(2, { ...REASONS, costs: ["YES", 1, 1, `Stop ${(start / 1000).toFixed(3)}% away (SYNTHETIC)`] }), signal_close: start.toFixed(2),
        for_information: ["left-out", "not-taken"].includes(stage) ? { ...information(coin, side), entry_price: start.toFixed(2), stop_price: prices.stop_price } : null };
      const ends = exit === "stop" ? entry + 75 * MINUTE : entry + 3 * HOUR;
      const out = { exit_at: iso(ends), exit_price: exit === "stop" ? prices.stop_price : priceAt(coin, ends).toFixed(2), exit_reason: exit };
      const running = { last_price: last.toFixed(2), last_close: last.toFixed(2), open_result_after_entry_cost_usdt: gain, open_result_pct_of_trade: (Number(gain) / 1.37).toFixed(2), funding_so_far_usdt: "-0.01", funding_counted_to: iso(now - HOUR) };
      if (["waiting", "left-out"].includes(stage)) b.today.signals.push(signal("WAITING_FOR_ENTRY", { ...row, entry_price: null, stop_price: null, size_usdt: null, risk_usdt: null, about: stage === "waiting" ? prices : null, likely_reason: stage === "left-out" ? "over 2% at risk on this side" : null }));
      if (stage === "entered") b.today.signals.push(signal("ENTERED", { ...row, ...prices }));
      if (stage === "open") b.open_trades.push({ ...row, ...prices, ...running });
      if (stage === "ended") { b.today.signals.push(signal("ENDED", { ...row, ...prices })); b.today.exits.push({ signal_id: row.signal_id, ...out }); }
      if (stage === "finished") finished.push({ ...row, ...prices, ...out, result_after_costs_1_5x_usdt: exit === "stop" ? "-4.90" : gain });
      if (stage === "not-taken") { const { entry_at: _, exact_at: __, latest_exit_at: ___, mark: ____, can_mark: _____, ...rest } = row; b.signals_not_taken.push({ ...rest, reason: "over 2% at risk on this side" }); }
    }
    finished.sort((one, other) => Date.parse(other.exit_at) - Date.parse(one.exit_at)); // as the server does
    b.finished_trades = { count: finished.length, gained: finished.filter((one) => !one.result_after_costs_1_5x_usdt.startsWith("-")).length, trades: finished };
    b.record.main_result.group.result_after_costs_1_5x_usdt = far < 0 ? "-9.99" : "9.99"; // the record's own sums follow the trades
    change(b);
  });
  return { paper, vt: vtPages(), candles, now, far, from };
}

const RUNNING = ["last_price", "last_close", "open_result_after_entry_cost_usdt", "open_result_pct_of_trade", "funding_so_far_usdt", "funding_counted_to"];
const FIGURES = [...RUNNING, "entry_price", "stop_price", "size_usdt", "risk_usdt", "about", "result_after_costs_1_5x_usdt", "trend_and_volume", "exit_price", "exit_reason", "exit_at"];
const empty = (row, names) => { for (const name of names) if (name in row) row[name] = null; };
// The same answer as the newer API sends it (PR 900): a closed trade without its figures, and the running figures of a trade with its note.
export function asNewApi(body, now) {
  const b = structuredClone(body);
  const on = b.marks.status === "ON";
  const gone = new Set(b.today.exits.map((one) => one.signal_id));
  const all = [...b.open_trades, ...b.today.signals].filter((row) => !gone.has(row.signal_id) && row.state !== "ENDED");
  const hidden = all.filter((row) => !(on && row.mark) && Date.parse(row.entry_at) <= now).sort((one, other) => Date.parse(one.signal_at) - Date.parse(other.signal_at));
  const first = (row) => hidden.find((one) => one.coin === row.coin && Date.parse(one.signal_at) < Date.parse(row.signal_at));
  const shut = new Map();
  for (const row of [...b.open_trades, ...b.today.signals, ...b.finished_trades.trades, ...b.signals_not_taken]) {
    const older = first(row);
    if (older) {
      shut.set(row.signal_id, older.signal_id);
      empty(row, FIGURES);
      row.page = { status: "AFTER_YOUR_NOTE", signal_id_to_mark: older.signal_id };
      if ("can_mark" in row) row.can_mark = false;
    } else if (all.includes(row)) {
      const other = row.mark && on ? hidden.find((one) => one.coin === row.coin && one.signal_id !== row.signal_id) : null;
      row.running_after_note_on = other?.signal_id ?? null;
      if (other) empty(row, RUNNING);
    }
  }
  for (const one of b.today.exits) if (shut.has(one.signal_id)) empty(one, FIGURES);
  for (const one of b.differences) if (shut.has(one.signal_id)) for (const side of [one.check, one.record]) if (side) empty(side, FIGURES);
  if (b.marks.summary) b.marks.summary.after_later_card ??= { count: 0, result_after_costs_1_5x_usdt: null };
  b.marks.older_note_first = { status: "NEVER_ON" };
  return b;
}
export const SHAPES = [["the API of today", (body) => body], ["the newer API", asNewApi]];
export { AUTHORITY, note };
