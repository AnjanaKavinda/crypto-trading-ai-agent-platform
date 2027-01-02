// #516 the counts of the practice signals: one word for one thing, and every sum fits. SYNTHETIC data only.
import assert from "node:assert/strict";
import test from "node:test";
import { SHOWS, allItems, closedEnds, countLine, fits, shownItems, withNotes } from "../../apps/web/src/signal-lists.mjs";
import { loadPractice, recordRow } from "../../apps/web/src/practice-signals.mjs";
import { V1, V2, averageUsdt, bothLines, onlyLines, sumsLine, versionsText, wordsLine } from "../../apps/web/src/practice-statistics.mjs";
import { guarded } from "../../apps/web/src/signal-pages.mjs";
import { resultsByGroup } from "../../apps/web/src/signal-groups.mjs";
import { A, B, HOUR, noted, olderWorld } from "./older-note-fixture.mjs";
import { P, PRACTICE, paperBody } from "./signal-lists-fixture.mjs";
import { ITEMS, goldRow, listOf, recordOf, signalOf, some } from "./practice-statistics-fixture.mjs";

const filter = (more = {}) => ({ show: "ALL", list: "S2", coin: "", timeframe: "", minStars: 0, ...more });
const text = (parts) => parts && parts.map((part) => part.text).join("");
// Both lines, as the panel asks for them.
function lines(items, given = {}, { complete = true, paper = null } = {}) {
  const chosen = filter(given);
  const all = allItems({ practice: listOf(items), paper });
  const own = all.filter((item) => item.list === "practice" && fits(item, { ...chosen, show: "ALL" }));
  return [countLine(shownItems(all, chosen), chosen.list, {}, closedEnds(all, chosen), chosen.show), text(sumsLine(own, { alone: Boolean(chosen.list), complete }))];
}

test("32, 37 and 69: every sum fits, in the list and in the table (SYNTHETIC)", () => {
  assert.deepEqual(lines(ITEMS), ["Shown: 69 practice (v1 32, v2 37)", "With these filters: 29 win · 15 loss · 25 cancelled · 0 open"]);
  const [v1, v2] = [recordOf("v1"), recordOf("v2")];
  for (const [record, sums] of [[v1, [32, 0, 11, 21, 10, 11]], [v2, [37, 0, 14, 23, 19, 4]]]) {
    const row = recordRow(record.by_setup[1]);
    assert.deepEqual([row.signals, row.open, row.cancelled, row.n, row.wins, row.losses], sums);
    assert.equal(row.signals, row.open + row.cancelled + row.n);
    assert.equal(row.n, row.wins + row.losses + row.zeros);
  }
  const listed = (count) => () => count;
  assert.deepEqual(onlyLines(v1, v2, V1).map((one) => one.strong + one.text), ["This table shows only v1: 32 of the 69 S2 signals. The other 37 are in v2."]);
  assert.deepEqual(onlyLines(v2, v1, V2).map((one) => one.strong + one.text), ["This table shows only v2: 37 of the 69 S2 signals. The other 32 are in v1."]);
  const line = "S2 in both versions: 69 signals = 25 cancelled + 44 closed (29 win, 15 loss).";
  const rest = " No average for both together, because their targets differ.";
  assert.deepEqual(bothLines(v1, v2, listed(69)).map((one) => text(one.parts)), [`${line} The same 69 as in the list.${rest}`]);
  for (const other of [null, 68, 70]) assert.equal(text(bothLines(v2, v1, listed(other))[0].parts), line + rest);
  // One open and one exact zero.
  const more = [recordOf("v1", { s2: { win: 1, loss: 2, zero: 1, cancelled: 1, open: 1 } }), recordOf("v2", { s2: { win: 1 } })];
  assert.equal(text(bothLines(...more)[0].parts), `S2 in both versions: 7 signals = 1 cancelled + 5 closed (2 win, 2 loss, 1 zero), 1 open.${rest}`);
  assert.deepEqual([onlyLines(more[1], more[0], V2)[0].text, onlyLines(more[0], more[1], V1)[0].text], [" The other 6 are in v1.", " The other 1 is in v2."]);
  assert.equal(wordsLine(v1), "Signals = open + cancelled + closed. Closed = win + loss. Win: above zero after costs. Cancelled: never entered, so no win and no loss.");
  assert.match(wordsLine(more[0]), /Closed = win \+ loss \+ zero\. /);
});

test("the button changes line 1 only; each filter, alone and together, changes both (SYNTHETIC)", () => {
  const whole = lines(ITEMS)[1];
  assert.equal(lines(ITEMS, { show: "WIN" })[0], "Shown: 29 practice, wins only (v1 10, v2 19)");
  assert.equal(lines(ITEMS, { show: "LOSS" })[0], "Shown: 15 practice, losses only (v1 11, v2 4)");
  assert.equal(lines(ITEMS, { show: "CLOSED" })[0], "Shown: 69 practice (v1 32, v2 37)");
  assert.equal(lines(ITEMS, { show: "ACTIVE" })[0], "Shown: 0 practice");
  for (const [show] of SHOWS) assert.equal(lines(ITEMS, { show })[1], whole, show);
  const counted = (given) => { const own = ITEMS.filter((one) => (!given.coin || one.coin === given.coin) && (!given.timeframe || one.timeframe === given.timeframe) && one.stars >= (given.minStars ?? 0));
    const of = (fit) => own.filter(fit).length;
    return own.length ? `With these filters: ${of((one) => one.outcome.r_after_costs === "1.2300")} win · ${of((one) => one.outcome.r_after_costs === "-1.0100")} loss · ${of((one) => one.status === "CANCELLED")} cancelled · 0 open` : null; };
  const seen = new Set();
  for (const coin of ["", "ETHUSDT"]) for (const timeframe of ["", "1h", "4h"]) for (const minStars of [0, 3]) for (const [show] of SHOWS) {
    const given = { coin, timeframe, minStars };
    const line = lines(ITEMS, { ...given, show })[1];
    assert.equal(line, counted(given), JSON.stringify(given));
    seen.add(line);
  }
  assert.ok(seen.size >= 6);
  assert.equal(lines(ITEMS, { list: "S1" })[1], null, "no practice signal in the choice: no line 2");
  assert.equal(lines(ITEMS, { list: "practice" })[1], whole);
});

test("zero, +0.001R and -0.001R, cancelled, gold in percent, and the versions (SYNTHETIC)", () => {
  const items = [signalOf("v1", "CLOSED", "0.0000"), signalOf("v1", "CLOSED", "0.0010"), signalOf("v2", "CLOSED", "-0.0010"), signalOf("v2", "CANCELLED"), signalOf("v2", "TRIGGERED")];
  assert.deepEqual(lines(items), ["Shown: 5 practice (v1 2, v2 3)", "With these filters: 1 win · 1 loss · 1 zero · 1 cancelled · 1 open"]);
  assert.equal(lines(items, { show: "WIN" })[0], "Shown: 1 practice, wins only (v1 1)");
  const gold = PRACTICE.filter((one) => one.setup === "S4"); // one open, one closed with +0.84%
  const unknown = { ...gold[1], signal_id: P(9), outcome: { ...gold[1].outcome, net_return_percent: null } };
  assert.deepEqual(lines([...gold, unknown], { list: "S4" }), ["Shown: 3 practice (gold 3)", "With these filters: 1 win · 0 loss · 0 cancelled · 1 open"], "a gold end without a known return is in no count");
  const all = allItems({ practice: listOf([...some("v1", { win: 2 }), gold[0], signalOf("something-new", "ACTIVE")]) });
  assert.equal(versionsText(all), " (v1 2, gold 1, other 1)");
  assert.equal(versionsText([]), "");
  const row = recordRow(goldRow({ signals: 3, open: 1, n: 1, wins: 1 }));
  assert.deepEqual([row.signals, row.open, row.cancelled, row.n, row.wins, row.losses], [3, 1, 0, 1, 1, 0], "as sent, never worked out from the signals");
});

test("more lists at once, a list that is not complete, and a saved 'CLOSED' (SYNTHETIC)", () => {
  const paper = withNotes(paperBody());
  assert.deepEqual(lines(ITEMS, { list: "" }, { paper }), ["Shown: 69 practice (v1 32, v2 37) · 14 paper record · 0 VT-EMA", "Practice only: 29 win · 15 loss · 25 cancelled · 0 open"]);
  assert.match(lines(ITEMS, { list: "", show: "WIN" }, { paper })[0], /^Shown: 29 practice, wins only \(v1 10, v2 19\) · 2 paper record · 0 VT-EMA$/);
  assert.match(lines(ITEMS, {}, { complete: false })[1], /^Of the newest signals loaded: 29 win/);
  assert.equal(lines([])[1], null);
  assert.deepEqual(SHOWS.find(([value]) => value === "CLOSED"), ["CLOSED", "Ended"]);
  const saved = loadPractice({ getItem: () => JSON.stringify({ filter: { show: "CLOSED", list: "S2" } }) });
  assert.deepEqual([saved.filter.show, saved.filter.list], ["CLOSED", "S2"]);
});

test("a paper trade without a note, far up and far down: the lines are equal, letter by letter, under each button and choice (SYNTHETIC)", () => {
  const pairs = [[{ ...A, stage: "open" }, { ...B, stage: "finished" }], [noted({ ...A, stage: "open" }), { ...B, stage: "open" }]];
  for (const trades of pairs) for (const show of SHOWS.map(([value]) => value)) for (const list of ["", "paper", "practice"]) {
    const seen = [0.02, -0.02].map((far) => { const one = olderWorld({ trades, now: B.time + 6 * HOUR, far }); return lines(ITEMS, { show, list }, { paper: guarded(withNotes(one.paper), one.now) }); });
    assert.deepEqual(seen[0], seen[1], `${show} ${list}`);
  }
  const one = olderWorld({ trades: pairs[0], now: B.time + 6 * HOUR });
  assert.equal(lines(ITEMS, { show: "WIN", list: "paper" }, { paper: guarded(withNotes(one.paper), one.now) })[0], "Shown: 0 paper record (1 after your note)", "as before");
});

test("29 and 30 closed: below 30 nothing but counts; from 30 on the average, also in USDT, exact to the cent (SYNTHETIC)", () => {
  const sent = { judgement: "judgeable", win_percent: "55.5", win_percent_range: ["40.0", "70.0"], average_r_after_costs: "0.77" };
  const low = recordRow({ ...recordOf("v1", { s2: { win: 16, loss: 13 } }).by_setup[1], ...sent });
  assert.deepEqual([low.won, low.average, low.judged, low.judgement], ["—", "—", false, "too few to judge: 29 / 30 closed"], "also when the answer carries them");
  const high = recordRow(recordOf("v1", { s2: { win: 17, loss: 13 } }).by_setup[1]);
  assert.deepEqual([high.won, high.average, high.judged], ["56.7% (39.2–72.6%)", "+0.12R", true]);
  assert.equal(averageUsdt("0.12", { account: "1000", risk: "0.5" }), "about +0.60 USDT at 5 USDT risk");
  assert.equal(averageUsdt("0.12", { account: "2000", risk: "1" }), "about +2.40 USDT at 20 USDT risk");
  assert.equal(averageUsdt("-0.07", { account: "1500", risk: "0.5" }), "about −0.53 USDT at 7.50 USDT risk", "0.525, rounded to the cent");
  assert.equal(averageUsdt("0.00", { account: "1000", risk: "1" }), "about 0.00 USDT at 10 USDT risk");
  assert.equal(averageUsdt("1.15", { account: "250000", risk: "1" }), "about +2,875.00 USDT at 2,500 USDT risk");
  for (const value of [null, undefined, "", "x"]) assert.equal(averageUsdt(value, { account: "1000", risk: "1" }), null);
  const group = (count) => resultsByGroup(Array.from({ length: count }, () => signalOf("v1", "CLOSED", "0.5000")), new Map());
  assert.match(group(29), /: single 29 \(too few to judge\) · grouped 0 \(too few to judge\)$/);
  assert.doesNotMatch(group(29), /avg|0\.5/);
  assert.match(group(30), /: single 30, avg 0\.50 R · grouped 0/);
});

test("a field that is missing is no zero; one version not read: neither line (SYNTHETIC)", () => {
  const [v1, v2] = [recordOf("v1"), recordOf("v2")];
  for (const name of ["wins", "losses", "zeros", "cancelled", "open", "n"]) {
    const less = structuredClone(v1);
    delete less.by_setup[1][name];
    assert.equal(recordRow(less.by_setup[1])[name], null, name);
    assert.deepEqual(bothLines(less, v2), [], name);
  }
  const bare = structuredClone(v1);
  delete bare.by_setup[1].signals;
  assert.deepEqual([onlyLines(bare, v2, V1), bothLines(bare, v2)], [[], []]);
  for (const none of [null, undefined, {}]) assert.deepEqual([onlyLines(v1, none, V1), bothLines(v1, none)], [[], []]);
  assert.deepEqual(onlyLines(recordOf("v1", { s2: {} }), v2, V1), [], "signals in one version only");
  assert.doesNotMatch(JSON.stringify([onlyLines(v1, v2, V1), bothLines(recordOf("v1", { s2: { win: 20, loss: 15 } }), recordOf("v2", { s2: { win: 20, loss: 15 } }))]), /%|0\.12|judge/);
});
