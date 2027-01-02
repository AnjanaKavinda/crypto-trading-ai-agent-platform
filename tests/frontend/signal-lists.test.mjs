// #516 owner-answer:practice-signals-lists-panel: which signal is under which button,
// what a hidden trade shows, and what is said when something is missing. SYNTHETIC data.
import assert from "node:assert/strict";
import test from "node:test";
import { loadPractice } from "../../apps/web/src/practice-signals.mjs";
import {
  allItems, coinsOf, countLine, noTradeYet, notTakenLine, paperCard, paperItems, paperNotices, practiceEnd, practiceItem, resultOf, shownItems, vtCard, vtItems, vtNotices,
} from "../../apps/web/src/signal-lists.mjs";
import { cardCells } from "../../apps/web/src/signal-pages.mjs";
import { ABOUT, BUSY, K, left, NIGHT, noTradeBody, NOW, P, paperBody, PRACTICE, practiceBody, signal, TABLE, vtBody } from "./signal-lists-fixture.mjs";

const filter = (more = {}) => ({ show: "ALL", list: "", coin: "", timeframe: "", minStars: 0, ...more });
const all = () => allItems({ practice: practiceBody(), paper: paperBody(), vt: vtBody(), now: NOW });
const keys = (more) => shownItems(all(), filter(more)).map((item) => item.key);
const cells = (item) => cardCells(item, [item]).map(([, value]) => value.text);
const text = (card) => card.status.map((one) => one.text).join(" ");

test("every row of the button table, for each list; one list, newest signal first", () => {
  for (const [list, buttons] of Object.entries(TABLE)) for (const [show, expected] of Object.entries(buttons)) assert.deepEqual(keys({ list, show }), expected, `${list} ${show}`);
  const together = shownItems(all(), filter());
  assert.equal(together.length, 24);
  assert.deepEqual(together.map((item) => item.at), together.map((item) => item.at).sort((a, b) => b - a));
  assert.equal(countLine(together, ""), "Shown: 8 practice (v2 6, gold 2) · 14 paper record · 2 VT-EMA");
  assert.equal(countLine([], "", { paper: "not read" }), "Shown: 0 practice · paper record not read · 0 VT-EMA");
});

test("win, loss and zero come from the exact text; no result is never a zero", () => {
  assert.deepEqual(["0.0001", "-0.0001", "0", "0.00", "-0.00", null, undefined, "", "n/a", 0].map(resultOf), ["WIN", "LOSS", "ZERO", "ZERO", "ZERO", null, null, null, null, null]);
  const zero = all().find((item) => item.key === K.zero);
  assert.equal(text(paperCard(zero, paperBody(), all())), "0.00 USDT after costs · time was up · no win, no loss");
  assert.equal(paperCard(zero, paperBody(), all()).status[0].tone, "muted");
  const end = practiceEnd(practiceItem(PRACTICE[4]));
  assert.deepEqual([end.result, end.tone, end.more], ["0.00R after costs", null, " · no win, no loss"]);
  const unknown = paperBody((b) => { b.finished_trades.trades[0].result_after_costs_1_5x_usdt = null; });
  const item = paperItems(unknown, NOW).find((one) => one.key === K.bnb);
  assert.equal(item.result, null);
  assert.match(text(paperCard(item, unknown, paperItems(unknown, NOW))), /^Result not known/);
  assert.equal(cells(paperItems(paperBody((b) => { b.today.signals[0].about = null; }), NOW).find((one) => one.key === K.xrp))[0], "—");
});

test("strategy, coin, timeframe and stars: stars never remove a paper signal, S4 stays", () => {
  assert.deepEqual(keys({ list: "T1", show: "ALL" }), [K.xrp, K.sol, K.eth]);
  assert.deepEqual(keys({ list: "S4" }), [P(7), P(8)]);
  assert.deepEqual(keys({ coin: "ETHUSDT", show: "ACTIVE" }), [P(1), "vt:ETHUSDT"]);
  assert.deepEqual(keys({ timeframe: "1d" }), [P(7), P(8), "vt:BTCUSDT", "vt:ETHUSDT"]);
  assert.deepEqual(keys({ minStars: 5 }), keys().filter((key) => ![1, 2, 3, 4, 5, 6].some((n) => key === P(n))));
  assert.deepEqual(coinsOf({ practice: null, paper: null, vt: vtBody() }), ["BTCUSDT", "ETHUSDT"]);
  const stored = (value) => loadPractice({ getItem: () => JSON.stringify({ filter: value }) }).filter;
  assert.deepEqual([stored({ show: "WIN", list: "T1" }).show, stored({ show: "WIN", list: "T1" }).list, stored({ show: "BEST", list: "U1" }).show, stored({ list: "U1" }).list], ["WIN", "T1", "ACTIVE", ""]);
});

test("a hidden trade says nothing of its price or result, up or down; with a note it shows the result so far", () => {
  const views = [["45390.5", "-0.87"], ["47111.5", "4.32"]].map(([price, result]) => {
    const body = paperBody((b) => Object.assign(b.open_trades[2], { last_price: price, open_result_after_entry_cost_usdt: result }));
    const item = paperItems(body, NOW).find((one) => one.key === K.btc);
    return JSON.stringify([paperItems(body, NOW), paperCard(item, body, paperItems(body, NOW)), cells(item)]);
  });
  assert.equal(views[0], views[1]);
  assert.doesNotMatch(views[0], /45390|47111|-0\.87|4\.32/);
  const body = paperBody();
  const card = (key) => paperCard(paperItems(body, NOW).find((one) => one.key === key), body, paperItems(body, NOW));
  assert.deepEqual([text(card(K.btc)), card(K.btc).needed], ["Result hidden until you mark it", true]);
  assert.deepEqual([text(card(K.entered)), card(K.entered).needed], ["Result hidden until you mark it", true]);
  assert.deepEqual([text(card(K.xrp)), cells(paperItems(body, NOW).find((one) => one.key === K.xrp))[0]], ["Waiting for the entry, 13:45", `≈${ABOUT.entry_price}0`]);
  assert.deepEqual([text(card(K.ada)), card(K.ada).needed], ["+0.97 USDT so far, up to 05:30", false]);
  assert.equal(text(card(K.ended)), "Stop was hit, between 12:45 and 13:00 · result comes after the update at 07:40");
});

test("not taken: once per signal_id, no result; null and missing are 'not known', never 'none'", () => {
  const both = paperBody((b) => { b.today.signals.push(signal("NOT_TAKEN", BUSY)); });
  assert.equal(paperItems(both, NOW).filter((item) => item.key === K.busy).length, 1);
  assert.deepEqual(notTakenLine(both), { text: "Paper record: 2 signals were not taken.", button: "Show them" });
  const item = paperItems(both, NOW).find((one) => one.key === K.busy);
  assert.deepEqual([cells(item), text(paperCard(item, both, paperItems(both, NOW)))], [["not sent yet", "not sent yet", "–", "–"], "Not taken, signal 11 Jan, 13:30. This rule already had a trade in this coin. No result."]);
  for (const value of [null, undefined]) {
    const body = paperBody((b) => { b.signals_not_taken = value; });
    assert.equal(notTakenLine(body), null);
    assert.ok(paperNotices(body, "ACTIVE", NOW).some((one) => /not known now which signals it did not take/.test(one.title)));
  }
  const none = paperBody((b) => { b.signals_not_taken = []; });
  assert.deepEqual([notTakenLine(none), paperNotices(none, "ACTIVE", NOW)], [null, []]);
});

test("no paper trade yet: the hours sentence only after a real check and with only the two hours reasons", () => {
  const lines = (rows, change) => noTradeYet(noTradeBody(rows, change), NOW)?.lines.join(" ");
  const entry = left("r2-1h", "BTCUSDT", "long", "2027-01-05T17:00:00Z", "the entry is outside his hours");
  assert.equal(lines([NIGHT, entry]), "The record has been running since 29 Dec, 05:30 (Colombo). No signal came in your hours, 08:30 to 22:30. 2 signals came outside them. Next check: 14:30 (Colombo).");
  const small = left("r2-1h", "BTCUSDT", "long", "2027-01-05T08:00:00Z", "under the exchange's minimum");
  assert.match(lines([NIGHT, small]), /2 signals were not taken: 1: The signal came outside 08:30 to 22:30\. 1: Too small for the exchange’s minimum order\./);
  const unchecked = (b) => Object.assign(b.today, { status: "NOT_CHECKED", reason: "SOLUSDT: the newest 15m candle is not in yet." });
  assert.doesNotMatch(lines([NIGHT], unchecked), /in your hours/);
  assert.match(lines([]), /No signal came so far\./);
  assert.match(lines(null), /not known now/);
  assert.doesNotMatch(lines(null), /No signal came/);
  assert.equal(noTradeYet(paperBody(), NOW), null);
  assert.deepEqual(paperNotices(noTradeBody([], unchecked), "ACTIVE", NOW).map((one) => [one.title, one.text]), [["Paper record: new signals not checked.", "Reason: SOLUSDT: the newest 15m candle is not in yet. A signal may have come since then."]]);
  assert.ok(paperNotices(noTradeBody([]), "WIN", NOW).some((one) => one.title === "Paper record: no finished trade yet."));
  assert.ok(paperNotices(paperBody((b) => { b.record.status = "DATA_MISSING"; b.open_trades = null; }), "ALL", NOW).some((one) => /its trades could not be read/.test(one.title)));
});

test("VT-EMA: 'so far', never 'after costs'; flat gives no card; a missing value is not a zero", () => {
  const body = vtBody((b) => { b.coins[1].at_last_daily_close.position = "flat"; });
  const [item, ...rest] = vtItems(body);
  assert.deepEqual([item.key, rest.length], ["vt:BTCUSDT", 0]);
  assert.deepEqual(cells(item), ["44,210.5", "none", "not sent yet", "—"]);
  assert.equal(text(vtCard(item, body)), "+2.50% so far, up to 05:30");
  assert.doesNotMatch(JSON.stringify(vtCard(item, body)), /after costs/);
  const missing = vtBody((b) => { Object.assign(b.coins[0].at_last_daily_close, { open_result_pct: null, share_of_book: null }); });
  assert.deepEqual([text(vtCard(vtItems(missing)[0], missing)), cells(vtItems(missing)[0])[3]], ["Result so far not known", "—"]);
  assert.deepEqual([vtNotices(body, "ACTIVE").length, vtNotices(body, "WIN")[0].title], [0, "VT-EMA: only the direction now."]);
  const unread = vtBody((b) => { b.status = "DATA_MISSING"; b.computed_through = null; b.status_reason = "SYNTHETIC: files missing."; for (const coin of b.coins) coin.at_last_daily_close = null; });
  assert.deepEqual([vtItems(unread).length, vtNotices(unread, "ACTIVE")[0].title], [0, "VT-EMA: its figures cannot be shown now."]);
  const turned = vtBody((b) => Object.assign(b.coins[0].direction_now, { direction: "short", applies_from: "2027-01-12T00:00:00Z", differs_from_figures: true }));
  assert.match(vtCard(vtItems(turned)[0], turned).note, /changed on 12 Jan, 05:30: now SHORT/);
});
