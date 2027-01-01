// Paper record: the words and figures, on SYNTHETIC answers only (paper-record-fixture.mjs).
import assert from "node:assert/strict";
import test from "node:test";
import {
  cardsView, checkView, dayYearClock, daysView, differenceCards, endingText, extraLines, figure, groupView, leftOutView, markCells, minus, openEnding, openNote,
  openTrades, progressView, readDesk, sectionOpen, shortLines, signed, statusView, storedSections, summaryView,
} from "../../apps/web/src/paper-record-state.mjs";
import { ABOUT, BTC, desk, EXACT, longDesk, note, NOW, signal, STATES, XRP } from "./paper-record-fixture.mjs";

const card = (body, id, saved, now = NOW) => cardsView(body, now, saved).cards.find((one) => one.id === id);
const nowOf = (state) => (state.now ? Date.parse(state.now) : NOW);

test("figures keep every digit, carry their sign, and no value is never a zero", () => {
  assert.equal(figure("45390.50"), "45,390.50");
  assert.equal(figure("0.07215000"), "0.07215000");
  assert.equal(figure("-1234567.10"), "−1,234,567.10");
  assert.equal(figure(null), "No value");
  assert.deepEqual(signed("-0.00"), { text: "0.00", tone: "flat" });
  assert.deepEqual(signed("2.67", " USDT"), { text: "+2.67 USDT", tone: "up" });
  assert.deepEqual(signed(null), { text: "No value", tone: "flat" });
  assert.equal(minus("995.33", "752.55"), "242.78");
  assert.equal(minus("750", "752.55"), "-2.55");
  assert.equal(minus(null, "1"), null);
});

test("how a trade ended, in the board's words", () => {
  assert.deepEqual(["stop", "time", "own exit", "group stop", "discontinued"].map(endingText), ["Stop was hit", "Time was up", "The trend turned", "Safety stop", "Ended by your decision"]);
});

test("every state of the board has its own words at the top, and never a judgement", () => {
  for (const [kind, state] of Object.entries(STATES)) {
    const view = statusView(desk(state.change), nowOf(state));
    assert.equal(view.kind, kind);
    assert.equal(view.title, state.title);
    assert.doesNotMatch(JSON.stringify(view), /passed|failed/i, kind);
    assert.equal(view.figures, !["not-started", "faulty"].includes(kind), kind);
  }
  assert.equal(statusView(desk(STATES["ended-by-owner"].change), NOW).link, "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-1234567890");
  assert.equal(statusView(desk((b) => { b.record.status = "SOMETHING_NEW"; }), NOW).kind, "faulty", "an unknown status shows no figures");
  assert.throws(() => readDesk({ label: "x" }));
  assert.throws(() => readDesk(null));
});

test("missing prices: one candle, several days, and more than the API lists", () => {
  const text = (one) => statusView(desk((b) => { b.record.faults.missing_prices = { ADAUSDT: one }; }), NOW).text;
  assert.match(text({ missing_15m_candles: 1, first: ["2027-01-06T04:00:00Z"] }), /For ADA, 1 price candle was missing on 6 Jan\./);
  assert.match(text({ missing_15m_candles: 2, first: ["2027-01-06T04:00:00Z", "2027-01-08T04:00:00Z"] }), /2 price candles were missing on 6 Jan and 8 Jan\./);
  assert.match(text({ missing_15m_candles: 30, first: ["2027-01-06T04:00:00Z"] }), /30 price candles were missing, the first on 6 Jan\./);
});

test("progress: day 14 of 731; day 1 while the first day runs", () => {
  const { text, share, started, report, judgement } = progressView(desk().record);
  assert.deepEqual([text, started, report, judgement], ["Day 14 of 731", "29 Dec 2026", "29 Dec 2027", "29 Dec 2028"]);
  assert.ok(Math.abs(share - 14 / 731) < 1e-9);
  assert.equal(progressView(desk(STATES["first-day"].change).record).text, "Day 1 of 731");
});

test("an open trade without a note: its last price and result are in no part of what the screen gets", () => {
  for (const change of [() => {}, (b) => { b.today.status = "NOT_CHECKED"; b.open_trades[2].can_mark = false; }, (b) => { b.marks.status = "UNREADABLE"; b.open_trades[2].can_mark = false; }, (b) => { b.marks.status = "OFF"; b.open_trades[2].can_mark = false; }]) {
    const body = desk(change);
    const row = openTrades(body).find((one) => one.signal_id === BTC);
    assert.equal(row.hidden, true);
    assert.doesNotMatch(JSON.stringify([row, cardsView(body, NOW)]), /45390|-0\.87|−0\.87|45,390/);
    assert.notEqual(card(body, BTC).kind, "too-late", "too late only when the trade has really ended");
  }
  const shown = openTrades(desk((b) => { b.open_trades[2].mark = note(true, true, "2027-01-12T08:00:00Z"); }))[2];
  assert.deepEqual([shown.hidden, shown.last_price], [false, "45390.5"]);
});

test("cannot be marked now: hidden, with the reason; the two questions only when can_mark is true", () => {
  assert.equal(card(desk(), BTC).kind, "ask");
  const waits = desk((b) => { b.today.status = "NOT_CHECKED"; b.today.reason = "SOLUSDT: the newest 15m candle is not in yet."; b.open_trades[2].can_mark = false; });
  assert.equal(card(waits, BTC).kind, "blocked");
  assert.match(card(waits, BTC).text, /must wait[\s\S]*SOLUSDT: the newest 15m candle/);
  const damaged = desk((b) => { b.marks.status = "UNREADABLE"; b.marks.summary = null; b.marks.saved = null; b.open_trades[2].can_mark = false; });
  assert.match(card(damaged, BTC).text, /damaged\. This does not mean that you have no notes/);
  assert.match(summaryView(damaged, NOW).problem, /cannot be read/);
  assert.equal(markCells({ mark: null, exit_at: "2027-01-10T04:15:00Z" }, damaged).seen, "Notes cannot be read", "never “No mark” when the notes cannot be read");
});

test("a new signal: about, then exact, then left out; a probable “left out” has no figures", () => {
  const about = card(desk(), XRP);
  assert.deepEqual([about.about, about.figures[0], about.age], [true, ABOUT.entry_price, "New today, 13:30"]);
  assert.match(about.estimate, /The exact figures come just after 14:00/);
  const exact = card(desk((b) => { b.today.signals = [signal("ENTERED", { ...EXACT, can_mark: true })]; }), XRP);
  assert.deepEqual([exact.about, exact.figures[0], exact.estimate], [false, EXACT.entry_price, null]);
  const likely = card(desk((b) => { b.today.signals = [signal("WAITING_FOR_ENTRY", { likely_reason: "over 100% of the book in open positions", can_mark: true })]; }), XRP);
  assert.deepEqual([likely.kind, likely.figures], ["ask", null]);
  assert.match(likely.likely, /probably leave this signal out\. Reason: over 100% of the account in open trades/);
  const out = desk((b) => { b.today.signals = [signal("NOT_TAKEN", { reason: "over 100% of the book in open positions", mark: note(true, true, "2027-01-12T08:05:00Z", "not_taken") })]; });
  assert.equal(card(out, XRP), undefined);
  assert.match(leftOutView(out).cards[0].text, /over 100% of the account in open trades\. There is no paper trade, so there is no result\. Your note is kept, but has no result/);
});

test("buy and sell, each rule: the sentence is turned around", () => {
  const why = (key, side) => { const body = desk((b) => { b.today.signals = [{ ...signal("ENTERED", EXACT), member_key: key, side }]; }); return card(body, XRP).why; };
  assert.match(why("t1-4h", "long"), /crossed above the slow one\. The rule expects a rise/);
  assert.match(why("t1-4h", "short"), /crossed below the slow one\. The rule expects a fall/);
  assert.match(why("r2-1h", "short"), /far above the average price of the day\. The rule expects it to come back down/);
  assert.match(why("t3-4h", "short"), /points down\. The rule expects a fall\. It ends after 48 hours/);
  assert.match(card(desk(), BTC).why, /It ends today at 16:45, or at the stop\./);
});

test("a trade in today.exits stands as ended: exit time, price and reason, no old result; no note is too late", () => {
  const ended = (more) => desk((b) => { b.today.exits = [{ signal_id: BTC, exit_at: "2027-01-12T08:45:00Z", exit_price: "44069", exit_reason: "stop" }]; Object.assign(b.open_trades[2], { can_mark: false, ...more }); });
  const row = openTrades(ended())[2];
  assert.deepEqual(openEnding(row, NOW), { title: "Stop was hit", sub: "12 Jan, between 14:15 and 14:30" });
  assert.equal("open_result_after_entry_cost_usdt" in row, false);
  assert.equal(card(ended(), BTC).kind, "too-late");
  assert.match(card(ended(), BTC).how, /Exit price 44,069\.0\. The result in USDT comes with the next update at 07:40\./);
  const late = card(ended({ mark: note(true, true, "2027-01-12T08:55:00Z", "ended_before_saved") }), BTC);
  assert.equal(late.title, "Note kept, but it counts as “No mark”.");
  assert.match(late.text, /The stop was hit between 14:15 and 14:30, and you saved at 14:25\. The app could see the stop only after the 14:30 candle\./);
  assert.equal(markCells({ mark: note(true, true, "2027-01-12T08:55:00Z", "ended_before_saved") }, desk()).seen, "No mark");
});

test("the signal check: “Nothing to mark” only after a real check, otherwise always the reason", () => {
  const view = (status, reason = null, more = {}) => checkView(desk((b) => { Object.assign(b.today, { status, reason, ...more }); }), 0, NOW);
  assert.deepEqual([view("CHECKED").title, view("CHECKED").text], ["Nothing to mark.", "Last checked today at 13:31. The next signals can come at 14:30."]);
  for (const status of ["CHECKING", "NOT_CHECKED", "OFF"]) assert.doesNotMatch(JSON.stringify(view(status, "a reason")), /Nothing to mark|no signals/i);
  assert.match(view("NOT_CHECKED", "The newest candle of SOL is missing").text, /Reason: The newest candle of SOL is missing\. A signal may have come since then/);
  assert.match(view("NOT_CHECKED", "The first check since the start has not finished yet.", { checked_at: null }).text, /Not checked yet since the app was started/);
  assert.match(view("NOT_CHECKED", "a reason", { checked_at: "2027-01-09T08:01:00Z" }).text, /^Last checked on 9 Jan at 13:31\./);
  assert.equal(checkView(desk(), 2, NOW), null);
});

test("signals not taken: only new ones are added to the record's counts, night signals are only counted", () => {
  const night = signal("NOT_TAKEN", { signal_id: "t1-4h:ADAUSDT:long:2027-01-12T00:00:00Z", signal_at: "2027-01-12T00:00:00Z", reason: "the signal is outside his hours" });
  const counts = (body) => Object.fromEntries(leftOutView(body).rows.map((row) => [row.text, row.count]));
  const body = desk((b) => { b.today.signals = [night, signal("NOT_TAKEN", { reason: "no candle at the entry" })]; });
  assert.equal(counts(body)["The signal came outside 08:30 to 22:30"], 32);
  assert.equal(counts(body)["No price at the entry"], 1);
  assert.equal(counts(body)["Over 2% at risk on one side"], 0);
  assert.deepEqual(leftOutView(body).cards.map((one) => one.title), ["The record did not take this signal."]);
  // After the morning update the last check still reaches back to yesterday: the record has those signals already.
  const morning = desk((b) => { b.today.since = "2027-01-11T00:00:00Z"; b.today.signals = [{ ...night, signal_at: "2027-01-11T00:00:00Z" }]; });
  assert.equal(counts(morning)["The signal came outside 08:30 to 22:30"], 31);
  assert.deepEqual(leftOutView(desk((b) => { STATES["first-day"].change(b); b.today.since = "2026-12-29T00:00:00Z"; })).rows, [], "no zeros before the first figures");
});

test("after the morning update a trade in the record is not shown a second time as a new signal", () => {
  const body = desk((b) => { b.today.since = "2027-01-11T00:00:00Z"; b.today.signals = [{ ...signal("ENTERED", { ...EXACT, can_mark: true }), signal_id: BTC }]; });
  assert.equal(cardsView(body, NOW).cards.filter((one) => one.id === BTC).length, 1);
});

test("the record differs from what was shown: both versions, only while the API says so", () => {
  const gone = desk((b) => { b.differences = [{ signal_id: XRP, check: { entry_at: "x", ...EXACT }, record: null }]; b.marks.without_trade = [{ signal_id: XRP, ...note(true, true, "2027-01-12T08:05:00Z", "not_in_record") }]; });
  assert.match(differenceCards(gone)[0].text, /Shown on 12 Jan: XRP buy, entry 2\.4370\. In the record: no trade\. The record is the one that counts\. Your note is kept\./);
  const other = desk((b) => { b.differences = [{ signal_id: XRP, check: EXACT, record: { ...EXACT, size_usdt: "170" } }]; });
  assert.match(differenceCards(other)[0].text, /size 166\.00\. In the record: XRP buy, size 170/);
  assert.deepEqual(differenceCards(desk((b) => { b.differences = null; })), []);
});

test("notes: the sentence with the real number until the 24 months are done", () => {
  const say = (count, now = NOW) => summaryView(desk((b) => { b.marks.summary.all.count = count; }), now).note;
  assert.match(say(6), /6 finished trades so far\. The record is judged only after 24 months, not before\.$/);
  assert.match(say(1), /1 finished trade so far\./);
  assert.doesNotMatch(say(200, Date.parse("2028-12-29T00:00:00Z")), /so far|judged/);
});

test("group, days and extra lines come from the API's fields; a missing value is said, not zero", () => {
  const view = groupView(desk());
  assert.deepEqual([view.result.text, view.fall, view.trades, view.gained, view.stop], ["−4.67 USDT", "11.88 USDT", "6 finished, 3 open", "3 of 6 finished trades gained", "752.55 USDT"]);
  assert.match(view.stopNote, /Room left: 242\.78\./);
  const holes = groupView(desk((b) => { b.record.main_result.group.result_after_costs_1_5x_usdt = null; b.record.main_result.group.largest_fall_usdt = null; b.safety_stop = null; b.finished_trades = null; }));
  assert.deepEqual([holes.result.text, holes.fall, holes.stop], ["No value", "No value", "No value"]);
  assert.equal(groupView(desk(STATES["no-trade"].change)).trades, "No trade yet");
  assert.equal(daysView(desk().record).points.length, 15);
  assert.equal(daysView(desk().record).days.find((one) => one.value === "998.01").source, "Worked out later from the stored candles");
  const lines = extraLines(desk().record);
  assert.equal(lines.length, 8);
  assert.deepEqual([lines[5].result.count, lines[5].without.value.text, lines[7].result.value.text], ["no finished trade yet", "−5.49", "−0.31%"]);
  assert.match(openNote(desk(), openTrades(desk())), /If the new XRP signal becomes a trade[\s\S]*whose result is hidden/);
});

const NIGHT = "the signal is outside his hours";
const LEFT = { reason: "over 2% at risk on this side" };
const linesOf = (body, now = NOW, saved = new Map()) => shortLines(body, now, saved);

test("short lines: the words of the rules, with the numbers from the data", () => {
  assert.deepEqual(linesOf(desk()), {
    need: "No note is missing",
    group: "Result, largest fall, safety stop and the account chart",
    rules: "New trend, Back to the average, Strong trend",
    open: "Prices, end and result so far of each open trade",
    finished: "Prices, end and result of each finished trade",
    marks: "5 of 6 finished trades have your mark",
    left: "39 signals so far",
    extra: "8 extra lines",
    judged: "Once, on 29 December 2028",
  });
  // Today's card is said by itself and not counted twice; a night signal has no card.
  assert.equal(linesOf(desk((b) => { b.today.signals = [signal("NOT_TAKEN", LEFT)]; })).left, "39 signals so far, and 1 today");
  assert.equal(linesOf(desk((b) => { b.today.signals = [signal("NOT_TAKEN", { reason: NIGHT })]; })).left, "40 signals so far");
  assert.equal(linesOf(desk((b) => { b.record.main_result.group.skipped = { [NIGHT]: 1 }; })).left, "1 signal so far");
  assert.equal(linesOf(desk((b) => { b.marks.summary.all.count = 2; })).marks, "1 of 2 finished trades has your mark");
});

test("short lines: no line when its number is not known, never a 0 in its place", () => {
  const first = linesOf(desk(STATES["first-day"].change));
  assert.deepEqual([first.marks, first.left, first.extra], [null, null, null]);
  assert.equal(first.judged, "Once, on 29 December 2028");
  assert.equal(linesOf(desk(STATES["no-trade"].change)).marks, null, "no finished trade yet");
  for (const change of [(b) => { b.marks.summary = null; }, (b) => { b.marks.status = "UNREADABLE"; }, (b) => { delete b.marks.summary.no_mark; }]) assert.equal(linesOf(desk(change)).marks, null);
  assert.equal(linesOf(desk((b) => { b.record.review.judgement = null; })).judged, null);
  for (const status of ["CHECKING", "NOT_CHECKED", "OFF"]) assert.equal(linesOf(desk((b) => { b.today.status = status; })).need, null, status);
});

test("short lines never hold a result, a price or how a trade ended, in any state", () => {
  for (const [kind, state] of Object.entries(STATES)) {
    const body = desk(state.change);
    const said = Object.values(linesOf(body)).filter(Boolean).join(" | ");
    assert.doesNotMatch(said, /[-−+]\d|\d[.,]\d|USDT|%|gained|lost|hit|Time was up/, kind);
    // Other results and prices, the same lines.
    const other = desk((b) => { state.change(b); for (const one of [...(b.open_trades ?? []), ...(b.finished_trades?.trades ?? [])]) Object.assign(one, { last_price: "1", exit_price: "2", exit_reason: "stop", open_result_after_entry_cost_usdt: "3", result_after_costs_1_5x_usdt: "4" }); });
    assert.deepEqual(linesOf(other), linesOf(body), kind);
  }
});

test("stored choices: only true and false for known sections; anything else is the first visit", () => {
  assert.deepEqual(storedSections('{"rules":true,"group":false}'), { rules: true, group: false });
  for (const text of [null, "", "{", "[]", "null", "3", '"open"', '{"rules":"yes","other":true}']) assert.deepEqual(storedSections(text), {}, String(text));
  const keys = ["need", "group", "rules", "open", "finished", "marks", "left", "extra", "judged"];
  assert.deepEqual(keys.filter((key) => sectionOpen(key, {})), ["need", "group", "open"]);
  assert.equal(sectionOpen("group", { group: false }), false);
});

test("short line of the marks: not beside a trade that ended without a note", () => {
  const ended = (mark) => desk((b) => { b.today.signals = []; b.today.exits = [{ signal_id: BTC, exit_at: "2027-01-12T08:00:00Z", exit_price: "44069", exit_reason: "stop" }]; Object.assign(b.open_trades[2], { mark, can_mark: false }); });
  assert.equal(card(ended(null), BTC).kind, "too-late");
  assert.equal(linesOf(ended(null)).need, null);
  assert.equal(linesOf(ended(note(true, true, "2027-01-11T11:20:00Z"))).need, "No note is missing");
});

test("signals not taken: “today” is today's Colombo date; an older card is in the first number", () => {
  // 00:30 in Colombo on 13 Jan: the record's day has not closed, so a card of 12 Jan is still shown.
  const left = (at) => ({ ...signal("NOT_TAKEN", LEFT), signal_id: `t1-4h:XRPUSDT:long:${at}`, signal_at: at });
  const at = (...signals) => desk((b) => { b.record.as_of = "2027-01-12T19:00:00Z"; b.today.signals = signals.map(left); });
  for (const [body, says, column] of [
    [at("2027-01-12T08:00:00Z"), "40 signals so far", 40],
    [at("2027-01-12T08:00:00Z", "2027-01-12T18:30:00Z"), "40 signals so far, and 1 today", 41], // 18:30 UTC is 00:00 in Colombo
  ]) {
    assert.equal(linesOf(body, Date.parse(body.record.as_of)).left, says);
    assert.equal(leftOutView(body).rows.reduce((sum, row) => sum + row.count, 0), column);
  }
});

test("dates show the year only when the table has more than 365 days", () => {
  for (const [count, years] of [[14, false], [365, false], [366, true]]) {
    const view = daysView(longDesk(count).body.record);
    assert.deepEqual([view.days.length, view.points.length, view.years], [count, count + 1, years]);
  }
  assert.equal(dayYearClock(Date.parse("2028-01-28T00:00:00Z")), "28 Jan 2028, 05:30");
  assert.equal(dayYearClock(NaN), "time not known");
});
