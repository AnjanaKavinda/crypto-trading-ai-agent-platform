// #516 the older note first: two trades in one coin, and what one may say about the other. Pure: no browser. SYNTHETIC data only.
import assert from "node:assert/strict";
import test from "node:test";
import { cardOf, cardsView, differenceCards, summaryView } from "../../apps/web/src/paper-record-state.mjs";
import { allItems, closedEnds, countLine, paperCard, shownItems, withNotes } from "../../apps/web/src/signal-lists.mjs";
import {
  cardCells, cardExtras, cardOrder, chartAllowed, chartNote, chartPlan, chartView, closedCard, guarded, isLocked, markChart, markFacts, markFirst, nextToMark, openedAt, otherNote, readCandles, runningCard, seenNote, signalPage, tradeToMark,
} from "../../apps/web/src/signal-pages.mjs";
import { practicePages } from "./signal-pages-fixture.mjs";
import { A, B, C, HOUR, SHAPES, at, idOf, iso, keyOf, noted, olderWorld } from "./older-note-fixture.mjs";

const settings = { account: "1000", risk: "1" };
const said = (value) => JSON.stringify(value);
// All that the two screens are given about one signal.
function views(one, shape = (body) => body, saved = new Map()) {
  const { now } = one;
  const desk = guarded(withNotes(shape(one.paper, now), saved), now);
  const items = allItems({ practice: practicePages(), paper: desk, vt: one.vt, now });
  const of = (trade) => {
    const item = items.find((other) => other.key === keyOf(trade));
    const rows = readCandles(one.candles(item.coin, item.timeframe));
    const card = cardOf(item.raw, desk, now, saved);
    return { item, small: paperCard(item, desk, items), cells: cardCells(item, items), extras: cardExtras(item, items, true), page: signalPage(item, { items, complete: true, desk, vt: one.vt, settings, now, candles: rows }),
      chart: chartView(item, items, rows, 40, now), plan: chartPlan(item, items, now), notes: chartNote(item, null, items), closed: item.kind === "not-taken" ? null : closedCard(item, items, desk, card, now), // such a signal has no card
      facts: markFacts(item, items), markChart: markChart(item, items, rows, 26), running: runningCard(item, items, now), seen: seenNote(item, items) };
  };
  return { desk, items, of, cards: cardsView(desk, now, saved).cards };
}
const status = (view) => view.small.status.map((part) => part.text).join(" ");
const both = (make) => Promise.all(SHAPES.map(([name, shape]) => make(shape, name)));
const LATE = { now: at("13:30") };
const STATES = [
  ["waiting", { now: at("09:07") }, { stage: "waiting" }], ["entry time passed", { now: at("09:20") }, { stage: "waiting" }], ["entered", LATE, { stage: "entered" }], ["open", LATE, { stage: "open" }],
  ["ended by its stop", LATE, { stage: "ended", exit: "stop" }], ["ended by time", LATE, { stage: "ended", exit: "time" }], ["finished by its stop", LATE, { stage: "finished", exit: "stop" }], ["finished by time", LATE, { stage: "finished", exit: "time" }],
  ["left out", { now: at("09:07") }, { stage: "left-out" }], ["not taken", LATE, { stage: "not-taken" }],
];

test("a later trade is the same letter by letter, whether the older one goes far up or far down: every state, with and without its own note, both APIs (SYNTHETIC)", async () => {
  await both((shape, api) => {
    for (const [name, time, state] of STATES) for (const mark of state.stage === "not-taken" ? [false] : [false, true]) {
      const trade = mark ? noted({ ...B, ...state }) : { ...B, ...state };
      const seen = [0.01, -0.01].map((far) => { const one = views(olderWorld({ ...time, far, trades: [A, trade] }), shape); return { all: one.of(trade), cards: one.cards, desk: one.desk }; });
      const where = `${name}, note ${mark}, ${api}`;
      assert.equal(said(seen[0].all), said(seen[1].all), where);
      assert.equal(said(seen[0].cards), said(seen[1].cards), `cards: ${where}`);
      const { all } = seen[0];
      assert.deepEqual([all.chart, all.plan, all.facts, all.markChart, all.page.show], [null, null, null, null, false], where);
      assert.equal(all.page.first.key, keyOf(A), where);
      assert.doesNotMatch(said([all.page, all.small, all.cells, all.extras, all.closed]), /not known|not sent|Stop was hit|Time was up|\d\.\d\d USDT/, where);
    }
  });
});

test("ended by its stop and ended by time say the same, and the two APIs say the same (SYNTHETIC)", () => {
  const seen = (trade, shape, now = at("13:30")) => { const all = views(olderWorld({ now, trades: [A, trade] }), shape).of(trade); return said({ ...all, item: null }); };
  for (const stage of ["ended", "finished"]) for (const mark of [false, true]) {
    const make = (exit) => { const one = { ...B, stage, exit }; return mark ? noted(one) : one; };
    const four = SHAPES.flatMap(([, shape]) => ["stop", "time"].map((exit) => seen(make(exit), shape)));
    assert.equal(new Set(four).size, 1, `${stage} ${mark}`);
  }
  for (const [name, { now }, state] of STATES) assert.equal(new Set(SHAPES.map(([, shape]) => seen({ ...B, ...state }, shape, now))).size, 1, name);
});

test("the words of the closed card, in each of its states (SYNTHETIC)", () => {
  const closed = (state, now, { mark, status: marks } = {}) => { const trade = mark ? mark({ ...B, ...state }) : { ...B, ...state }; return views(olderWorld({ now, trades: [{ ...A, time: at("08:00", 11) }, trade], change: (b) => { if (marks) b.marks.status = marks; } })).of(trade).closed; };
  const waiting = closed({ stage: "waiting" }, at("09:07"));
  assert.deepEqual([waiting.title, waiting.link.text, waiting.old], ["Mark the older ETH trade first", "Mark the older ETH trade ›", true]);
  assert.equal(waiting.text, "You have an open ETH trade without a note: T1, Buy, yesterday 13:30. This signal came later, so its chart and prices would show how that trade is doing. Chart, prices, strength, checks and the two questions open here as soon as that note is saved.");
  assert.equal(waiting.amber, "The entry of this signal is at 14:45. “In time” means before then, also when this card opens late.");
  const passed = closed({ stage: "entered" }, at("09:20"));
  assert.equal(passed.text, "The entry time 14:45 has passed. After the older note you can still mark this one while its trade is open. Question 1 is then “No, I missed it”.");
  assert.equal(passed.amber, undefined);
  assert.deepEqual([closed({ stage: "left-out" }, at("09:07")).title, closed({ stage: "left-out" }, at("09:07")).amber], ["Mark the older ETH trade first", null]);
  const mine = closed({ stage: "open" }, at("13:30"), { mark: noted });
  assert.deepEqual([mine.title, mine.text, mine.more], ["Note saved 12 Jan, 14:40.", "Seen in time: yes. Would take: yes.", "Result and prices: after your note on the older ETH trade."]);
  const late = closed({ stage: "ended", exit: "stop" }, at("13:30"), { mark: (one) => noted(one, 200, true) });
  assert.deepEqual([late.title, late.text, late.more], ["Note kept, but it counts as “No mark”.", "Seen in time: yes. Would take: yes.", "Result and prices: after your note on the older ETH trade."]);
  const ended = closed({ stage: "ended", exit: "stop" }, at("13:30"));
  assert.deepEqual([ended.title, ended.text, ended.old], ["Ended. The rest after your note", "It ended before your note, so it counts as “No mark”. How it ended, its exit price and its result open after your note on the older ETH trade.", undefined]);
  for (const [marks, why] of [["OFF", /^A note cannot be saved now: saving notes is not set up here\. Until then this card stays closed\.$/], ["UNREADABLE", /the file with your notes is damaged\..*Until then this card stays closed\.$/]]) {
    const off = closed({ stage: "waiting" }, at("09:07"), { status: marks });
    assert.deepEqual([off.title, off.link], ["Figures after your note", null]);
    assert.match(off.text, why);
  }
});

test("the small card of a closed trade: its status by its state, no colour, one link (SYNTHETIC)", async () => {
  await both((shape) => {
    const want = { waiting: "Waiting for the entry, 14:45", "entry time passed": "The entry time 14:45 has passed. The rest after your note", entered: "Entered, 14:45. The rest after your note", open: "Entered, 14:45. The rest after your note" };
    for (const [name, { now }, state] of STATES) {
      const one = views(olderWorld({ now, trades: [A, { ...B, ...state }] }), shape).of(B);
      const text = name === "left out" ? /^Will probably be left out: over 2% at risk on one side\. Certain just after 15:00\.$/ : name === "not taken" ? /^Not taken, signal 12 Jan, 14:30\. Over 2% at risk on one side\. No result\.$/ : new RegExp(`^${want[name] ?? "Ended\\. Result after your note"}$`);
      assert.match(status(one), text, name);
      assert.deepEqual([one.small.needed, one.small.link], [false, { key: keyOf(A), text: "Mark the older ETH trade ›", first: "Mark the older ETH trade first ›" }], name);
      assert.ok(one.small.status.every(({ tone }) => !["win", "loss"].includes(tone)));
      assert.deepEqual(one.cells.map(([, value]) => value.text), ["after your note", "after your note", "–", "–"]);
      assert.deepEqual([one.extras.cost, one.extras.others, one.page.strength.beside], ["cost: after your note", "Other lists: after your note", "after your note"]);
    }
  });
});

test("the full page of a closed trade: one button, no question, no result, no way of ending, no time of the exit (SYNTHETIC)", async () => {
  await both((shape) => {
    const page = (trade, now = at("13:30")) => views(olderWorld({ now, trades: [A, trade] }), shape).of(trade).page;
    const ended = page({ ...B, stage: "finished", exit: "stop" });
    assert.equal(ended.amber, "Your mark is needed for ETH in the Paper record. Save it before you read this ETH page.");
    assert.equal(ended.first.text, "Mark the older ETH trade ›");
    assert.equal(ended.line, "LONG · ended, the rest after your note · signal candle closed 12 Jan, 14:30 (Colombo)");
    assert.equal(ended.plan.cells[0].value.text, "14:45, price after your note");
    assert.deepEqual(ended.times.rows.map(({ name, value }) => [name, value.text]), [["Signal candle closed", "12 Jan, 14:30"], ["Entry", "12 Jan, 14:45"]]);
    assert.equal(ended.answer.kind, "none");
    const open = page({ ...B, stage: "entered" });
    assert.deepEqual([open.answer.kind, open.answer.lines.map((line) => line.text)], ["none", ["The two questions open after your note on the older ETH trade."]]);
    const mine = page(noted({ ...B, stage: "open" }));
    assert.deepEqual([mine.answer.kind, mine.answer.lines[0].text], ["saved", "Seen in time: yes. Would take: yes."]);
  });
});

const PAIRS = [["open", { ...B, stage: "open" }], ["entered", { ...B, stage: "entered" }], ["entry time passed", { ...B, stage: "waiting" }]];
test("a trade with its note says nothing of how the later one goes: page, card and chart are the same far up and far down; the chart ends at the later signal (SYNTHETIC)", async () => {
  await both((shape, api) => {
    for (const older of [A, { ...A, rule: "r2-1h" }]) for (const [name, later] of PAIRS) for (const stage of ["open", "entered"]) {
      const mine = noted({ ...older, stage });
      const other = { ...later, rule: older.rule === "r2-1h" ? "t3-4h" : "r2-1h", time: older.rule === "r2-1h" ? at("12:00") : B.time };
      const now = other.time + 20 * 60_000 + 4 * HOUR;
      const seen = [0.01, -0.01].map((far) => views(olderWorld({ now, far, from: other.time, trades: [mine, other] }), shape).of(mine));
      assert.equal(said(seen[0]), said(seen[1]), `${name} ${stage} ${api}`);
      const { page, chart, small, item, plan, notes } = seen[0];
      const end = chart.candles.at(-1).at + (item.timeframe === "1h" ? HOUR : 4 * HOUR);
      assert.ok(end <= other.time && end > other.time - 4 * HOUR, `${iso(end)} ${iso(other.time)}`);
      assert.ok(chart.curves.every((curve) => curve.parts.flat().every((point) => point.at < chart.candles.length)));
      assert.deepEqual([chart.hidden, chart.words, chart.shape.badge, chart.shape.zone, plan], [true, ["newer", "candles", "after the", "later note"], null, null, null]);
      assert.match(notes[0], /Newer candles are left out on purpose/);
      assert.equal(status({ small }), "Result so far: after your note on the later ETH trade");
      assert.equal(small.link.first, "Mark the later ETH trade first ›");
      assert.equal(page.amber, "Your mark is needed for ETH in the Paper record: a later trade has no note yet. This page shows nothing newer than that trade’s signal.");
      assert.deepEqual([page.first.text, page.first.key, page.locked], ["Mark the later ETH trade ›", keyOf(other), null]);
      if (stage === "open") assert.deepEqual(page.trade.rows.slice(0, 3).map(({ name, value }) => [name, value.text]), ["Result so far", "Price then", "In multiples of the risk"].map((one) => [one, "after your note on the later ETH trade"]));
      // What was fixed before stays.
      assert.match(page.answer.lines[0].text, /Seen in time: yes/);
      assert.match(seen[0].cells[0][1].text, /^[\d,]+\.\d\d$/);
      assert.equal(page.strength.state, "scored");
    }
  });
});

test("the minute of the entry: one second before, the figures; one second after, closed; a note, or the end, opens it again (SYNTHETIC)", async () => {
  await both((shape) => {
    const mine = noted({ ...A, stage: "open" });
    const look = (now, later = { ...B, stage: "waiting" }, first = mine) => { const one = views(olderWorld({ now, trades: [first, later] }), (body) => shape(body, now)); return [one.of(first), one.of(later)]; };
    const before = look(B.time + 15 * 60_000 - 1000)[0];
    assert.match(status(before), /USDT so far/);
    assert.ok(before.plan && before.page.first === null);
    const after = look(B.time + 15 * 60_000 + 1000)[0];
    assert.deepEqual([status(after), after.plan], ["Result so far: after your note on the later ETH trade", null]);
    const now = at("13:30");
    assert.match(status(look(now, noted({ ...B, stage: "open" }))[0]), /USDT so far/, "B has its note");
    assert.match(status(look(now, { ...B, stage: "ended" })[0]), /USDT so far/, "B has ended");
    const end = look(now, { ...B, stage: "open" }, noted({ ...A, stage: "finished", exit: "stop" }))[0];
    assert.match(status(end), /-?[\d.]+ USDT after costs/, "A has ended: its exit and its result stay");
    assert.match(end.page.plan.cells.at(-1).value.text, /Stop was hit/);
    // The older trade ends, or gets its note: the later one opens.
    for (const first of [{ ...A, stage: "ended" }, noted({ ...A, stage: "open" })]) { const open = look(now, { ...B, stage: "open" }, first)[1]; assert.deepEqual([open.closed, open.page.locked, open.small.needed], [null, null, true]); }
  });
});

test("three trades: the oldest comes first; with a note on A its figures wait for B, and C is closed (SYNTHETIC)", async () => {
  await both((shape) => {
    const now = at("13:30");
    const all = [{ ...A, stage: "open" }, { ...B, stage: "open" }, { ...C, stage: "entered" }];
    const state = (trades) => { const one = views(olderWorld({ now, trades }), shape); return trades.map((trade) => { const { item } = one.of(trade); return [isLocked(item, one.items), isLocked(item, one.items) ? tradeToMark(item, one.items) : otherNote(item, one.items)?.key ?? null]; }); };
    assert.deepEqual(state(all), [[false, null], [true, keyOf(A)], [true, keyOf(A)]]);
    assert.deepEqual(state([...all].reverse()), [[true, keyOf(A)], [true, keyOf(A)], [false, null]], "also in another order of the answer");
    assert.deepEqual(state([noted(all[0]), all[1], all[2]]), [[false, keyOf(B)], [false, null], [true, keyOf(B)]]);
    assert.deepEqual(state([noted(all[0]), noted(all[1]), all[2]]), [[false, keyOf(C)], [false, keyOf(C)], [false, null]]);
    // A's chart ends at the earlier of the two signals.
    const one = views(olderWorld({ now, trades: [noted(all[0]), all[1], all[2]] }), shape).of(all[0]);
    assert.ok(one.chart.candles.at(-1).at + 4 * HOUR <= B.time);
  });
});

test("the same signal time: both open; one with a note: its running figures wait, and the word is 'other' (SYNTHETIC)", async () => {
  await both((shape) => {
    const twin = { ...B, time: A.time, stage: "open" };
    const two = views(olderWorld({ now: at("13:30"), trades: [A, twin] }), shape);
    for (const trade of [A, twin]) { const one = two.of(trade); assert.deepEqual([one.closed, one.page.answer.kind, one.small.needed], [null, "ask", true]); }
    const one = views(olderWorld({ now: at("13:30"), trades: [noted(A), twin] }), shape).of(A);
    assert.deepEqual([status(one), one.small.link.first, one.chart.words[3]], ["Result so far: after your note on the other ETH trade", "Mark the other ETH trade first ›", "other note"]);
    assert.match(one.page.amber, /: another trade has no note yet\./);
    assert.match(one.running.text, /^Another ETH trade \(R2, Buy, today 13:30\) is open and has no note yet\./);
  });
});

test("another coin does not change, and an old last check closes no official result (SYNTHETIC)", async () => {
  await both((shape) => {
    const sol = noted({ ...A, coin: "SOLUSDT" });
    const now = at("13:30");
    const alone = views(olderWorld({ now, trades: [sol] }), shape).of(sol);
    const beside = views(olderWorld({ now, trades: [sol, A, { ...B, stage: "open" }] }), shape).of(sol);
    assert.equal(said(beside), said(alone));
    const night = views(olderWorld({ now, trades: [noted(A), noted({ ...B, stage: "open" })], change: (b) => { b.today.status = "NOT_CHECKED"; b.today.reason = "SYNTHETIC"; b.marks.protected_coins = "all"; } }), shape);
    for (const trade of [A, B]) assert.match(status(night.of(trade)), /USDT so far/);
  });
});

test("notes off or damaged, and a page that is null or missing: closed stays closed (SYNTHETIC)", async () => {
  await both((shape) => {
    for (const marks of ["OFF", "UNREADABLE"]) {
      const one = views(olderWorld({ now: at("13:30"), trades: [noted(A), { ...B, stage: "open" }], change: (b) => { b.marks.status = marks; } }), shape);
      const [older, later] = [one.of(A), one.of(B)];
      assert.deepEqual([chartAllowed(older.item, one.items), later.page.show, later.small.link, later.page.first, later.closed.link], [false, false, null, null, null], marks);
      assert.doesNotMatch(said([older.page, later.page, later.cells]), /USDT so far|after costs ·/);
    }
    for (const change of [(row) => { row.page = null; }, (row) => { delete row.page; }]) {
      const one = views(olderWorld({ now: at("13:30"), trades: [A, { ...B, stage: "open" }], change: (b) => b.open_trades.forEach(change) }), shape).of(B);
      assert.equal(one.page.show, false);
      assert.doesNotMatch(said([one.page, one.cells, one.extras]), /not sent|not known/);
    }
  });
});

test("the API's word alone closes too; a name that is not in the list gets no button (SYNTHETIC)", () => {
  const mine = noted(A);
  const word = views(olderWorld({ now: at("13:30"), trades: [mine, noted({ ...B, stage: "open" })], change: (b) => { b.open_trades[1].page = { status: "AFTER_YOUR_NOTE", signal_id_to_mark: idOf(A) }; } })).of(B);
  assert.deepEqual([word.page.show, word.cells[0][1].text, word.page.first.key], [false, "after your note", keyOf(A)]);
  const run = views(olderWorld({ now: at("13:30"), trades: [mine], change: (b) => { b.open_trades[0].running_after_note_on = idOf(B); } })).of(A);
  assert.deepEqual([status(run), run.small.link, run.plan], ["Result so far: after your note on the later ETH trade", null, null]);
});

test("Win and Loss: a closed trade that won and one that lost give the same list and the same number, which follows the filters (SYNTHETIC)", async () => {
  await both((shape) => {
    const filter = { list: "paper", coin: "", timeframe: "", minStars: 0 };
    const line = (exit, show, more = {}) => {
      const one = views(olderWorld({ now: at("13:30"), far: 0.01, trades: [A, { ...B, stage: "finished", exit }, noted({ ...B, coin: "SOLUSDT", stage: "finished", exit: "stop" })], change: (b) => { b.finished_trades.trades.find((row) => row.coin === "SOLUSDT").result_after_costs_1_5x_usdt = "2.22"; } }), shape);
      const chosen = { ...filter, show, ...more };
      const shown = shownItems(one.items, chosen);
      return [countLine(shown, "paper", {}, closedEnds(one.items, chosen)), shown.map((item) => item.key)];
    };
    for (const show of ["WIN", "LOSS", "CLOSED", "ALL"]) assert.deepEqual(line("time", show), line("stop", show), show);
    assert.deepEqual(line("time", "WIN"), ["Shown: 1 paper record (1 after your note)", [keyOf({ ...B, coin: "SOLUSDT" })]]);
    assert.deepEqual(line("time", "LOSS"), ["Shown: 0 paper record (1 after your note)", []]);
    assert.equal(line("time", "WIN", { coin: "SOLUSDT" })[0], "Shown: 1 paper record");
    assert.ok(line("time", "CLOSED")[1].includes(keyOf(B)));
  });
});

test("the order: newest first; the trade to mark first stands before its later cards, at the newest one's place; the words on it (SYNTHETIC)", () => {
  const now = at("12:07");
  const sol = { ...B, coin: "SOLUSDT", time: at("11:00"), stage: "waiting" };
  const order = (trades, saved = new Map()) => { const one = views(olderWorld({ now, trades }), undefined, saved); return { ...one, ids: cardOrder(one.cards, one.items, saved).map((card) => card.id) }; };
  const trades = [{ ...A, stage: "open" }, { ...B, stage: "entered" }, { ...C, stage: "waiting" }, sol];
  const first = order(trades);
  assert.deepEqual(first.ids, [A, B, C, sol].map(idOf));
  const older = first.items.find((item) => item.key === keyOf(A));
  assert.deepEqual(markFirst(older, first.items, now), { title: "Mark this one first.", text: "A newer ETH signal waits for this note. Its entry was at 14:45." });
  const two = order([trades[0], trades[2]]);
  assert.match(markFirst(two.items.find((item) => item.key === keyOf(A)), two.items, now).text, /Its entry is at 17:45\.$/);
  // A's note is saved in this visit: A, B, C stay together, and A leads to B.
  const saved = new Map([[idOf(A), noted(A).mark]]);
  const then = order(trades, saved);
  assert.deepEqual(then.ids, [A, B, C, sol].map(idOf));
  assert.equal(nextToMark(then.items.find((item) => item.key === keyOf(A)), then.items).key, keyOf(B));
  assert.deepEqual(order([A, { ...C, stage: "waiting" }, sol], saved).ids, [A, C, sol].map(idOf));
  // Without a closed card the order is as before.
  assert.deepEqual(order([noted(A), sol, { ...C, stage: "waiting" }]).ids, [C, sol].map(idOf));
});

test("when a card opened: the last note on an older trade, only after this one's entry and only one that counts (SYNTHETIC)", () => {
  const look = (...older) => { const one = views(olderWorld({ now: at("13:30"), trades: [...older, { ...C, stage: "entered" }] })); return openedAt(one.of(C).item, one.items); };
  assert.equal(look(noted(A, 270)), A.time + 270 * 60_000);
  assert.equal(look(noted(A, 270), noted({ ...B, stage: "open" }, 230)), B.time + 230 * 60_000);
  assert.equal(look(noted(A, 20)), null);
  assert.equal(look(noted({ ...A, stage: "ended" }, 270, true)), null);
});

test("'The record differs': the sentence stays, every figure of a closed trade is after the note (SYNTHETIC)", async () => {
  await both((shape) => {
    const make = (price) => { const one = olderWorld({ now: at("13:30"), trades: [A, { ...B, stage: "open" }], change: (b) => { const side = { entry_price: price, stop_price: "2300.10", size_usdt: "137.00", risk_usdt: "4.20", entry_at: iso(at("09:15")) }; b.differences = [{ signal_id: idOf(B), check: side, record: { ...side, entry_price: "2351.11" } }]; } }); return differenceCards(views(one, shape).desk)[0]; };
    const one = make("2349.50");
    assert.deepEqual(one, make("2249.50"));
    assert.equal(one.title, "The record differs from what you saw.");
    assert.match(one.text, /ETH buy, entry after your note, stop after your note, size after your note, loss at the stop after your note\. In the record: ETH buy, entry after your note/);
    assert.doesNotMatch(one.text + one.full, /\d{4}\.\d/);
  });
});

test("the notes table has the row of notes after a later card only when there are some, and adds nothing up (SYNTHETIC)", () => {
  const rows = (count) => { const one = olderWorld({ change: (b) => { b.marks.summary = { ...b.marks.summary, after_later_card: { count, result_after_costs_1_5x_usdt: count ? "-1.23" : null } }; } }); return summaryView(one.paper, one.now).rows; };
  assert.ok(!rows(0).some(({ name }) => /later card/.test(name)));
  assert.deepEqual(rows(2).slice(-2).map(({ name, count, more }) => [name, count, more]).at(0), ["Written after a later card of the same coin", 2, "You may have seen how the trade was going. Not counted in the rows above."]);
  assert.equal(rows(2).at(-1).name, "All finished trades");
});
