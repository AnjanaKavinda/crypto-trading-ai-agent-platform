// SYNTHETIC answers for the three lists of the Practice signals panel (#516). Every
// signal, price, result and note is invented; nothing here is market data.
import { ABOUT, BTC, desk, EXACT, NOW, signal } from "./paper-record-fixture.mjs";

export { BTC, NOW, signal };
export const AUTHORITY = { qualification_authorized: false, approval_authorized: false, execution_authorized: false };
export const P = (n) => `00000000-0000-4000-8000-0000000002${String(n).padStart(2, "0")}`;
const NAMES = { S1: "Failed selling at a level", S2: "Sweep and reclaim", S3: "Absorption and stacked zone", S4: "EMA cross (gold)" };
const one = (n, setup, coin, timeframe, side, at, status, outcome = null, more = {}) => ({
  signal_id: P(n), label: "Practice — not validated", rules_version: "practice-signals-v2", market: "usdm", setup, setup_name: NAMES[setup], coin, timeframe, side,
  candle_close_time: at, created_at: at, expires_at: null, level: { name: "prior_day_low", price: "1" }, levels_not_available: [],
  plan: { entry: "100", stop: "98", target: "104", reward_to_risk: "2.00" }, costs: { round_trip_percent: "0.2", share_of_risk_percent: "9.9" },
  stars: 3, points: 5, max_points: 7, status, outcome: outcome && { result: status, at, price: "101", ...outcome }, decision: null, decision_allowed: false, ...more });
const closed = (r, reason) => ({ reason, r_after_costs: r });

// 1 waiting, 2 entered, 3 win, 4 loss, 5 exactly zero, 6 never entered, 7 and 8 S4 (no stars).
export const PRACTICE = [
  one(1, "S2", "ETHUSDT", "4h", "SHORT", "2027-01-12T04:00:00Z", "ACTIVE", null, { stars: 2 }),
  one(2, "S1", "SOLUSDT", "1h", "LONG", "2027-01-12T07:00:00Z", "TRIGGERED"),
  one(3, "S1", "BNBUSDT", "15m", "LONG", "2027-01-11T23:00:00Z", "CLOSED", closed("1.71", "TARGET"), { stars: 4 }),
  one(4, "S3", "LINKUSDT", "1h", "SHORT", "2027-01-11T09:00:00Z", "CLOSED", closed("-1.10", "STOP")),
  one(5, "S1", "ADAUSDT", "1h", "LONG", "2027-01-11T02:00:00Z", "CLOSED", closed("0.00", "TIME_EXIT"), { stars: 2 }),
  one(6, "S2", "AVAXUSDT", "15m", "LONG", "2027-01-12T05:00:00Z", "CANCELLED", closed(null, "NOT_ENTERED_IN_TIME"), { stars: 2 }),
  one(7, "S4", "XAUUSDT", "1d", "LONG", "2027-01-08T00:00:00Z", "TRIGGERED", null, { stars: null, label: "Forward testing", rules_version: "ema-cross-1d v1" }),
  one(8, "S4", "XAUUSDT", "1d", "SHORT", "2027-01-02T00:00:00Z", "CLOSED", { reason: "TREND_TURNED", r_after_costs: null, net_return_percent: "0.84" }, { stars: null, label: "Forward testing", rules_version: "ema-cross-1d v1" }),
];
export const practiceBody = (items = PRACTICE, more = {}) => ({ notice: "SYNTHETIC test fixture: not real signals.", authority: AUTHORITY, rules_version: "practice-signals-v2",
  coins: ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "LINKUSDT", "AVAXUSDT", "XAUUSDT"],
  engine: { disabled_reason: null, status: "RUNNING", updated_at: "2027-01-12T08:06:00Z" }, s4_status: "AVAILABLE", complete: true, items, ...more });

const id = (key, coin, side, at) => `${key}:${coin}:${side}:${at}`;
export const left = (key, coin, side, at, reason) => ({ signal_id: id(key, coin, side, at), member_key: key, coin, side, signal_at: at, reason });
export const NIGHT = left("t3-4h", "DOGEUSDT", "short", "2027-01-11T00:00:00Z", "the signal is outside his hours");
export const BUSY = left("t3-4h", "ADAUSDT", "long", "2027-01-11T08:00:00Z", "a trade was open");
export const K = {
  xrp: "paper:t1-4h:XRPUSDT:long:2027-01-12T08:00:00Z", btc: `paper:${BTC}`, ada: "paper:t3-4h:ADAUSDT:long:2027-01-10T12:00:00Z", sol: "paper:t1-4h:SOLUSDT:short:2027-01-09T16:00:00Z",
  bnb: "paper:t3-4h:BNBUSDT:long:2027-01-08T04:00:00Z", doge: "paper:r2-1h:DOGEUSDT:long:2027-01-07T05:00:00Z", eth: "paper:t1-4h:ETHUSDT:long:2027-01-03T08:00:00Z", xrpOld: "paper:r2-1h:XRPUSDT:short:2027-01-02T06:00:00Z",
  zero: "paper:t3-4h:SOLUSDT:short:2026-12-30T12:00:00Z", btcOld: "paper:r2-1h:BTCUSDT:long:2026-12-29T09:00:00Z", night: `paper:${NIGHT.signal_id}`, busy: `paper:${BUSY.signal_id}`,
  ended: "paper:r2-1h:ETHUSDT:short:2027-01-12T05:00:00Z", entered: "paper:r2-1h:BNBUSDT:long:2027-01-12T06:00:00Z",
};
// The paper record's own fixture, with an exact zero, two signals not taken, one entered and one ended since the update.
export const paperBody = (change = () => {}) => desk((b) => {
  b.finished_trades.trades.find((row) => `paper:${row.signal_id}` === K.zero).result_after_costs_1_5x_usdt = "0.00";
  b.signals_not_taken = [structuredClone(BUSY), structuredClone(NIGHT)];
  const today = (key, coin, side, at, state) => signal(state, { ...left(key, coin, side, at, null), entry_at: at.replace(":00:00Z", ":15:00Z"), ...EXACT });
  b.today.signals.push(today("r2-1h", "BNBUSDT", "long", "2027-01-12T06:00:00Z", "ENTERED"), today("r2-1h", "ETHUSDT", "short", "2027-01-12T05:00:00Z", "ENDED"));
  b.today.exits = [{ signal_id: K.ended.slice(6), exit_at: "2027-01-12T07:15:00Z", exit_price: "2.512", exit_reason: "stop" }];
  change(b);
});
// A record that runs but has had no trade.
export const noTradeBody = (rows, change = () => {}) => desk((b) => {
  b.open_trades = [];
  b.finished_trades = { count: 0, gained: 0, trades: [] };
  Object.assign(b.record.main_result.group, { trades_closed: 0, trades_open: 0 });
  b.today.signals = [];
  b.signals_not_taken = rows;
  change(b);
});
export { ABOUT };

const position = (side, entry, share, result) => ({ close_at: "2027-01-12T00:00:00Z", position: side, share_of_book: share, entry_date: "2026-12-28T00:00:00Z", entry_price: entry, average_entry_price: entry, last_close: "1", open_result_usdt: "1", open_result_pct: result });
export const vtBody = (change = () => {}) => {
  const now = (direction) => ({ status: "AVAILABLE", direction, applies_from: "2026-12-28T00:00:00Z", differs_from_figures: false });
  const body = { label: "Paper record — not proven", status: "RECORDING", status_reason: "Up to date.", authority: AUTHORITY, symbols: ["BTCUSDT", "ETHUSDT"], computed_through: "2027-01-12T00:00:00Z", as_of: "2027-01-12T08:07:00Z",
    coins: [{ symbol: "BTCUSDT", at_last_daily_close: position("long", "44210.50000000", "0.140000", "2.50"), direction_now: now("long") }, { symbol: "ETHUSDT", at_last_daily_close: position("short", "2312.00000000", "0.110000", "-3.90"), direction_now: now("short") }] };
  change(body);
  return body;
};

// Which signal is under which button, by list.
export const TABLE = {
  practice: { ACTIVE: [P(2), P(1), P(7)], CLOSED: [P(6), P(3), P(4), P(5), P(8)], WIN: [P(3), P(8)], LOSS: [P(4)], ALL: [P(2), P(6), P(1), P(3), P(4), P(5), P(7), P(8)] },
  paper: {
    ACTIVE: [K.xrp, K.entered, K.btc, K.ada, K.sol], CLOSED: [K.ended, K.busy, K.night, K.bnb, K.doge, K.eth, K.xrpOld, K.zero, K.btcOld], WIN: [K.bnb, K.btcOld], LOSS: [K.doge, K.eth, K.xrpOld],
    ALL: [K.xrp, K.entered, K.ended, K.btc, K.busy, K.night, K.ada, K.sol, K.bnb, K.doge, K.eth, K.xrpOld, K.zero, K.btcOld],
  },
  VT: { ACTIVE: ["vt:BTCUSDT", "vt:ETHUSDT"], CLOSED: [], WIN: [], LOSS: [], ALL: ["vt:BTCUSDT", "vt:ETHUSDT"] },
};
