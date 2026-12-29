// SYNTHETIC answers of GET /api/research/hand-paper-record/desk, shaped like the API
// (hand_paper_record.py, hand_record_desk.py, hand_signal_check.py, hand_paper_marks.py).
// Every price, result, note and date after 29 Dec 2026 is invented for the tests.
export const LABEL = "Lead — followed on paper, nothing passed";
export const NOW = Date.parse("2027-01-12T08:07:00Z"); // 13:37 in Colombo
const SHA = `5616feb9${"0".repeat(50)}3d7d27`;
const id = (key, coin, side, at) => `${key}:${coin}:${side}:${at}`;

export const note = (seen, take, at, reason = null) => ({ seen_in_time: seen, would_take: take, marked_at: at, counts: reason === null, reason });

const row = (key, coin, side, at, entry, [price, stop, size, risk], more = {}) => ({
  signal_id: id(key, coin, side, at), member_key: key, coin, side, signal_at: at, entry_at: entry,
  entry_price: price, stop_price: stop, size_usdt: size, risk_usdt: risk, mark: null, can_mark: false, ...more });

export const BTC = id("r2-1h", "BTCUSDT", "long", "2027-01-11T11:00:00Z");
export const XRP = id("t1-4h", "XRPUSDT", "long", "2027-01-12T08:00:00Z");

const openRows = () => [
  row("t3-4h", "ADAUSDT", "long", "2027-01-10T12:00:00Z", "2027-01-10T12:15:00Z", ["0.7215", "0.684", "96.00", "4.99"],
    { last_price: "0.7302", open_result_after_entry_cost_usdt: "0.97", latest_exit_at: "2027-01-12T12:15:00Z", mark: note(true, false, "2027-01-10T12:20:00Z") }),
  row("t1-4h", "SOLUSDT", "short", "2027-01-09T16:00:00Z", "2027-01-09T16:15:00Z", ["182.4", "188.1", "146.00", "4.52"],
    { last_price: "178.9", open_result_after_entry_cost_usdt: "2.67", latest_exit_at: "2027-01-19T16:15:00Z", mark: note(true, true, "2027-01-09T16:20:00Z") }),
  row("r2-1h", "BTCUSDT", "long", "2027-01-11T11:00:00Z", "2027-01-11T11:15:00Z", ["45620", "44069", "137.00", "4.65"],
    { last_price: "45390.5", open_result_after_entry_cost_usdt: "-0.87", latest_exit_at: "2027-01-12T11:15:00Z", can_mark: true }),
];
const done = (key, coin, side, at, entry, figures, exit, price, why, result, mark) => row(key, coin, side, at, entry, figures,
  { exit_at: exit, exit_price: price, exit_reason: why, result_after_costs_1_5x_usdt: result, mark });
const finishedRows = () => [
  done("t3-4h", "BNBUSDT", "long", "2027-01-08T04:00:00Z", "2027-01-08T04:15:00Z", ["612.4", "584.8", "110.00", "4.96"], "2027-01-10T04:15:00Z", "621.8", "time", "1.29", note(true, true, "2027-01-08T04:20:00Z")),
  done("r2-1h", "DOGEUSDT", "long", "2027-01-07T05:00:00Z", "2027-01-07T05:15:00Z", ["0.312", "0.2992", "122.00", "4.99"], "2027-01-08T05:15:00Z", "0.3098", "time", "-1.26", note(false, true, "2027-01-07T09:00:00Z")),
  done("t1-4h", "ETHUSDT", "long", "2027-01-03T08:00:00Z", "2027-01-03T08:15:00Z", ["2412", "2342.1", "171.00", "4.97"], "2027-01-05T20:45:00Z", "2342.1", "stop", "-5.49", note(true, true, "2027-01-03T08:20:00Z")),
  done("r2-1h", "XRPUSDT", "short", "2027-01-02T06:00:00Z", "2027-01-02T06:15:00Z", ["2.418", "2.51", "132.00", "5.00"], "2027-01-02T21:00:00Z", "2.51", "stop", "-5.39", note(true, false, "2027-01-02T06:20:00Z")),
  done("t3-4h", "SOLUSDT", "short", "2026-12-30T12:00:00Z", "2026-12-30T12:15:00Z", ["188.6", "197.7", "94.00", "4.53"], "2027-01-01T12:15:00Z", "183.2", "time", "2.48", null),
  done("r2-1h", "BTCUSDT", "long", "2026-12-29T09:00:00Z", "2026-12-29T09:15:00Z", ["44880", "43399", "135.00", "4.44"], "2026-12-30T09:15:00Z", "45310", "time", "0.92", note(true, true, "2026-12-29T09:20:00Z")),
];

export const signal = (state, more = {}) => row("t1-4h", "XRPUSDT", "long", "2027-01-12T08:00:00Z", "2027-01-12T08:15:00Z", [null, null, null, null],
  { about: null, exact_at: "2027-01-12T08:30:00Z", reason: null, likely_reason: null, state, ...more });
export const ABOUT = { entry_price: "2.436", stop_price: "2.363", size_usdt: "167.00", risk_usdt: "5.00" };
export const EXACT = { entry_price: "2.437", stop_price: "2.364", size_usdt: "166.00", risk_usdt: "4.97" };

const VALUES = ["1000.30", "1001.54", "1002.57", "1003.40", "998.01", "996.28", "994.21", "992.52", "992.52", "991.88", "991.52", "992.71", "994.64", "995.33"];
const money = (result, closed, open) => ({ result_after_costs_1_5x_usdt: result, result_after_costs_1_5x_pct: "0.00", result_after_costs_1x_usdt: result,
  above_the_market_closed_trades_usdt: "0.00", largest_fall_usdt: "11.88", trades_closed: closed, trades_open: open, skipped: {} });
const set = (trades, each) => ({ trades, result_per_trade_1_5x_usdt: each });

export function mainResult() {
  const names = { "t1-4h": "T1 on 4h, its own exit and stop", "r2-1h": "R2 on 1h, 24 hours", "t3-4h": "T3 on 4h, 48 hours" };
  return {
    book_usdt: "1000",
    group: { ...money("-4.67", 6, 3), skipped: { "a trade was open": 4, "the entry is outside his hours": 3, "the signal is outside his hours": 31, "under the exchange's minimum": 1 }, largest_position_usdt: "171.00", largest_risk_on_a_side_usdt: "9.96", present_positions: [] },
    members: [{ key: "t1-4h", name: names["t1-4h"], ...money("-2.82", 1, 1) }, { key: "r2-1h", name: names["r2-1h"], ...money("-6.59", 3, 1) }, { key: "t3-4h", name: names["t3-4h"], ...money("4.75", 2, 1) }],
    trend_and_volume_mark: { members: { [names["t1-4h"]]: { with: set(0, null), without: set(1, "-5.49") }, [names["t3-4h"]]: { with: set(1, "1.29"), without: set(1, "2.48") } } },
    lines: [["t5-4h", "-3.42", 2, 0], ["group-btc-not-falling", "-4.67", 6, 3], ["t1-4h-sells", "2.67", 0, 1], ["r2-1h-sells", "-5.39", 1, 0], ["t3-4h-sells", "2.48", 1, 0]].map(([key, result, closed, open]) => ({ key, name: key, for_information_only: true, ...money(result, closed, open) })),
  };
}

// The board's main example: recording, day 14.
export function desk(change = () => {}) {
  const start = Date.parse("2026-12-29T00:00:00Z");
  const body = {
    label: LABEL,
    record: {
      label: LABEL, record_id: "hand-paper-record-v1", as_of: "2027-01-12T08:07:00Z", status: "RECORDING", status_reason: "Up to date.",
      freeze: { sha256: SHA, start: "2026-12-29T00:00:00Z" }, computed_through: "2027-01-12T00:00:00Z", last_update: "2027-01-12T02:10:00Z",
      main_result: mainResult(),
      all_hours_view: { group: { result_after_costs_1_5x_pct: "-0.31" }, members: [{ trades_closed: 40, trades_open: 5 }] },
      stop: null, discontinued: [], faults: { missing_prices: {} }, limitations: [],
      review: { report_for_information: "2027-12-29", judgement: "2028-12-29", judged: false },
      days: VALUES.map((value, place) => ({ date: new Date(start + place * 864e5).toISOString().slice(0, 10), close_at: new Date(start + (place + 1) * 864e5).toISOString().replace(".000", ""), group_value_usdt: value, source: place === 4 ? "not running (computed later from the stored candles)" : "recorded by the daily run" })),
    },
    reason_code: null, trades_problem: null,
    open_trades: openRows(), finished_trades: { count: 6, gained: 3, trades: finishedRows() },
    safety_stop: { highest_value_usdt: "1003.40", stop_value_usdt: "752.55" },
    today: { status: "CHECKED", reason: null, checked_at: "2027-01-12T08:01:30Z", candles_to: "2027-01-12T08:00:00Z", next_check_at: "2027-01-12T09:00:00Z", since: "2027-01-12T00:00:00Z",
      signals: [signal("WAITING_FOR_ENTRY", { about: { ...ABOUT }, can_mark: true })], exits: [] },
    differences: [],
    marks: { status: "ON", saved: 7, without_trade: [], summary: Object.fromEntries([["seen_would_take", 3, "-3.28"], ["seen_would_not_take", 1, "-5.39"], ["missed", 1, "-1.26"], ["no_mark", 1, "2.48"], ["all", 6, "-7.45"]].map(([key, count, result]) => [key, { count, result_after_costs_1_5x_usdt: result }])) },
  };
  change(body);
  return body;
}

// Before the first figures.
export const early = (status, code, reason) => (body) => {
  Object.assign(body.record, { status, status_reason: reason, computed_through: null, main_result: null, all_hours_view: null, faults: null, days: [] });
  delete body.record.last_update;
  Object.assign(body, { reason_code: code, open_trades: null, finished_trades: null, safety_stop: null, differences: null });
  body.today.signals = [];
  body.marks.summary = null;
  body.marks.saved = 0;
};

export const STATES = {
  "not-started": { change: (b) => { early("NOT_FROZEN", "NO_FREEZE_RECORD", "No freeze record yet.")(b); b.record.freeze = null; b.record.review = null; b.today.status = "NOT_CHECKED"; b.today.reason = "The record has no freeze record."; b.today.signals = null; }, title: "The paper record has not been started.", says: [/There is nothing to show/, /No freeze record yet\./] },
  "first-day": { now: "2026-12-29T08:07:00Z", change: (b) => { early("WAITING_FOR_FIRST_DAY", "FIRST_DAY_RUNNING", "The first day closes at 2026-12-30T00:00:00Z.")(b); Object.assign(b.today, { checked_at: "2026-12-29T08:01:30Z", next_check_at: "2026-12-29T09:00:00Z", since: "2026-12-29T00:00:00Z" }); }, title: "Started. No result yet.", says: [/from 29 Dec, 05:30 to 30 Dec, 05:30\. The first figures come on 30 Dec, after the update at 07:40/] },
  "first-missing": { now: "2026-12-30T01:00:00Z", change: early("DATA_MISSING", "FIRST_DAY_NOT_IN", "No input covers the first day (2026-12-29T00:00:00Z)."), title: "No result yet. The first day is not in.", says: [/Its prices arrive with the update at 07:40/] },
  "no-trade": { change: (b) => { const r = b.record.main_result; for (const one of [r.group, ...r.members, ...r.lines]) Object.assign(one, { trades_closed: 0, trades_open: 0, result_after_costs_1_5x_usdt: "0.00", largest_fall_usdt: "0.00" }); r.trend_and_volume_mark.members = Object.fromEntries(Object.keys(r.trend_and_volume_mark.members).map((k) => [k, { with: set(0, null), without: set(0, null) }])); b.record.all_hours_view.members = [{ trades_closed: 0, trades_open: 0 }]; b.record.days.forEach((d) => { d.group_value_usdt = "1000.00"; }); b.open_trades = []; b.finished_trades = { count: 0, gained: 0, trades: [] }; b.safety_stop = { highest_value_usdt: "1000.00", stop_value_usdt: "750.00" }; b.today.signals = []; for (const g of Object.values(b.marks.summary)) Object.assign(g, { count: 0, result_after_costs_1_5x_usdt: "0.00" }); }, title: "Recording. No trade so far.", says: [/signals at night are left out/] },
  "newer-missing": { now: "2027-01-13T01:00:00Z", change: (b) => { b.record.status = "DATA_MISSING"; b.reason_code = "NEWER_DAY_NOT_IN"; }, title: "Figures only up to 12 Jan, 05:30.", says: [/The update runs at 07:40\. Missing days are never guessed/] },
  faulty: { change: (b) => { early("DATA_MISSING", "FILES_UNREADABLE", "The record's files are missing or invalid (StudyError: a synthetic fault).")(b); }, title: "The record cannot be shown now.", says: [/no figures instead of wrong ones/, /a synthetic fault/] },
  "ended-by-stop": { now: "2027-08-04T08:00:00Z", change: (b) => { b.record.status = "STOPPED"; b.reason_code = "STOPPED_75_PERCENT"; b.record.stop = { at: "2027-08-03T00:00:00Z", reason: "STOPPED_75_PERCENT", final: true }; b.open_trades = []; b.today.status = "ENDED"; b.today.signals = []; }, title: "Ended for good on 3 Aug 2027.", says: [/at 75% of its highest value or lower/, /No new signals and no new marks/] },
  "ended-by-owner": { now: "2027-08-04T08:00:00Z", change: (b) => { b.record.status = "STOPPED"; b.reason_code = "DISCONTINUED"; b.record.stop = { at: "2027-08-03T00:00:00Z", reason: "DISCONTINUED (issuecomment-1234567890)", final: true }; b.open_trades = []; b.today.status = "ENDED"; b.today.signals = []; }, title: "Ended by your decision on 3 Aug 2027.", says: [/The record cannot pass/, /Your decision on #516/] },
  report: { now: "2027-12-29T01:00:00Z", change: () => {}, title: "12 months are done. This is a report, not a judgement.", says: [/does not work out the judgement/] },
  "judgement-due": { now: "2028-12-29T01:00:00Z", change: () => {}, title: "24 months are done. The judgement is due.", says: [/made once, and recorded on #516/] },
  "prices-missing": { change: (b) => { b.record.faults.missing_prices = { SOLUSDT: { missing_15m_candles: 3, first: ["2027-01-06T04:00:00Z", "2027-01-06T04:15:00Z", "2027-01-06T04:30:00Z"] } }; }, title: "Recording. A few prices were missing.", says: [/For SOL, 3 price candles were missing on 6 Jan\. The last known price was used, as the plan says\./] },
  recording: { change: () => {}, title: "Recording. Too early to judge.", says: [/Figures up to 12 Jan, 05:30 Colombo/] },
};

// SYNTHETIC: a record of `count` days with an invented wave of values. The page's own clock is `now`.
export function longDesk(count, change = () => {}) {
  const start = Date.parse("2026-12-29T00:00:00Z");
  const iso = (at) => new Date(at).toISOString().replace(".000", "");
  const now = start + count * 864e5 + 8 * 36e5;
  return { now, body: desk((b) => {
    b.record.days = Array.from({ length: count }, (_, place) => ({ date: iso(start + place * 864e5).slice(0, 10), close_at: iso(start + (place + 1) * 864e5), group_value_usdt: (1000 + 18 * Math.sin(place / 23) + 4 * Math.cos(place / 3)).toFixed(2), source: "recorded by the daily run" }));
    // The totals fit these values.
    const values = [1000, ...b.record.days.map((one) => Number(one.group_value_usdt))];
    const top = Math.max(...values);
    b.record.main_result.group.result_after_costs_1_5x_usdt = (values.at(-1) - 1000).toFixed(2);
    b.record.main_result.group.largest_fall_usdt = Math.max(...values.map((value, place) => Math.max(...values.slice(0, place + 1)) - value)).toFixed(2);
    b.safety_stop = { highest_value_usdt: top.toFixed(2), stop_value_usdt: (top * 0.75).toFixed(2) };
    Object.assign(b.open_trades[2], { mark: note(true, true, "2027-01-11T11:20:00Z"), can_mark: false });
    b.record.computed_through = iso(start + count * 864e5);
    b.record.as_of = iso(now);
    b.today.signals = [];
    change(b);
  }) };
}
