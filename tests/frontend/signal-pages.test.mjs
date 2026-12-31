// #516 full signal pages: what stands on each page and card, and what a hidden trade must not show. SYNTHETIC data.
import assert from "node:assert/strict";
import test from "node:test";
import { allItems, paperCard, withNotes } from "../../apps/web/src/signal-lists.mjs";
import { cardCells, cardExtras, chartNote, chartPlan, chartView, practicePrice, price, readCandles, signalPage, strengthOf } from "../../apps/web/src/signal-pages.mjs";
import { spread } from "../../apps/web/src/paper-signal-chart.mjs";
import { BTC, K, NOW, P, paperBody, practiceBody, vtBody } from "./signal-lists-fixture.mjs";
import { note } from "./paper-record-fixture.mjs";
import { AFTER, futuresBody, information, KINDS, LATER, NOT_SCORED, paperPages, practicePages, strength, vtPages } from "./signal-pages-fixture.mjs";

const LOCKED = `paper:${LATER.signal_id}`;
const settings = { account: "1000", risk: "1" };
function world({ paper = paperPages(), vt = vtPages(), practice = practicePages(), moved = {}, at = NOW, count = 300 } = {}) {
  const desk = withNotes(paper);
  const items = allItems({ practice, paper: desk, vt, now: at });
  const page = (key, now = at) => {
    const item = items.find((one) => one.key === key);
    const candles = readCandles(futuresBody(item.coin, item.timeframe, { count, ...moved }));
    return { item, status: item.list === "paper" ? paperCard(item, desk) : null, view: signalPage(item, { items, complete: true, desk, vt, settings, now, candles }), chart: chartView(item, items, candles, 40, now), plan: chartPlan(item, items, now), card: [cardCells(item, items), cardExtras(item, items, true)] };
  };
  return { items, page };
}
const said = (value) => JSON.stringify(value);

test("every kind of page has every part; what the rule does not have is said in words", () => {
  const { page } = world();
  for (const [name, key] of KINDS) {
    const { view } = page(key);
    for (const part of ["heading", "label", "line", "happening"]) assert.ok(view[part], `${name} ${part}`);
    for (const part of ["plan", "levels", "volume", "trade", "answer", "checks", "size", "times", "others"]) assert.ok(view[part], `${name} ${part}`);
    for (const [part, box] of [["levels", [...view.levels.words, ...(view.levels.rows ?? [])]], ["volume", view.volume.words], ["trade", [...view.trade.rows, ...view.trade.lines]], ["size", [...view.size.rows, ...view.size.lines]], ["others", view.others.said]]) assert.ok(box.length, `${name}: ${part} says something`);
    assert.doesNotMatch(said(view), /undefined|NaN|Infinity|null (USDT|%)|★|win rate|\[object/, name);
  }
  const vt = page("vt:BTCUSDT").view;
  assert.match(said(vt.plan), /if the next daily close is below 43,320\.0 \(5\.0% down from the last close\)/);
  assert.match(said(vt.size), /from the last price/);
  assert.match(vt.levels.foot, /counted from the entry[\s\S]*The size box counts from the last price/);
  assert.deepEqual(vt.levels.columns, ["Level", "Source", "Price", "Move", "USDT*"]);
  assert.match(said(page(P(7)).view.size), /No safe size can be worked out/);
  const r2 = page(K.btc).view;
  assert.deepEqual(r2.checks.rows.map((row) => row.name), ["Distance", "Longer trend", "Your hours", "Costs", "Event risk"], "no trend and volume checks for R2");
  assert.match(said(r2.levels), /this record keeps no 1-minute prices[\s\S]*candles are missing/);
});

test("each kind of card has its costs, its label and line, and the other lists; without `page`: not sent yet", () => {
  const { page } = world();
  const card = (key) => { const extra = page(key).card[1]; return [extra.cost, extra.label, extra.line, extra.others]; };
  assert.deepEqual(card("vt:ETHUSDT"), ["cost 0.16% for in and out", "Paper record — not proven", "No stop and no target. It ends when the trend turns.", "Other lists: S2 SHORT, with this one"]);
  for (const key of [K.xrp, K.ada, K.btc]) assert.deepEqual(card(key).slice(0, 3), ["cost 8.9% of the risk", "Lead — nothing passed", "Followed on paper only. No target price."], key);
  assert.deepEqual(card(K.busy).slice(0, 3), ["cost 8.9% of the risk", "Not taken by the record", null]);
  assert.equal(page(K.busy).status.status[0].text, "Not taken, signal 11 Jan, 13:30. This rule already had a trade in this coin. No result.");
  assert.deepEqual(card(P(7)), ["cost 0.16% for in and out", null, null, null]);
  assert.match(card(K.eth)[3], /^Other lists: S2 SHORT, against this one; VT-EMA SHORT, against this one$/);
  const bare = world({ paper: paperBody(), vt: vtBody(), practice: practiceBody() });
  for (const key of [K.ada, K.busy, "vt:BTCUSDT"]) assert.equal(bare.page(key).card[1].cost, "cost: not sent yet", key);
  for (const key of [K.ada, K.btc, K.busy, "vt:BTCUSDT", P(7)]) assert.match(said(bare.page(key).view), /not sent yet/, key);
});

test("a hidden trade, up or down: the same page, card and chart; the chart ends at the signal's candle", () => {
  const from = Date.parse("2027-01-11T11:00:00Z");
  const seen = [["47111.5", "4.32", 0.03], ["44390.5", "-3.87", -0.03]].map(([last_price, open_result_after_entry_cost_usdt, after]) => {
    const { page, items } = world({ paper: paperPages((b) => Object.assign(b.open_trades[2], { last_price, open_result_after_entry_cost_usdt })), moved: { from, after } });
    const { view, chart, plan, card } = page(K.btc);
    assert.equal(plan, null);
    assert.equal(view.show, false);
    assert.deepEqual([chart.hidden, chart.own, chart.shape.badge, chart.shape.zone, chart.shape.exit, chart.to], [true, chart.candles.length - 1, null, null, null, null]);
    assert.ok(chart.candles.every((one) => one.at + 3_600_000 <= from));
    return said([view, chart, card, page(LOCKED), items.filter((one) => one.list === "paper")]);
  });
  assert.equal(seen[0] === seen[1], true);
  assert.doesNotMatch(seen[0], /(?<![\d.])(47,?111|44,?390|4\.32(?!\d)|3\.87(?!\d))/);
});

test("a signal not taken after a hidden trade in its coin carries nothing, with or without the API's own word; after the note it opens", () => {
  const open = information("BTCUSDT", "short");
  // The API's `page` missing its guard: the screen still shows no price.
  for (const page of [AFTER, null, { status: "SHOWN", for_information: open, costs: { share_of_risk_percent: "7.7" } }]) {
    const one = world({ paper: paperPages((b) => { b.signals_not_taken.at(-1).page = page; }) }).page(LOCKED);
    assert.deepEqual([one.chart, one.plan, one.view.show, one.view.mark], [null, null, false, `paper:${BTC}`]);
    assert.deepEqual(one.card[0].map(([, value]) => value.text), ["after your note", "after your note", "–", "–"]);
    assert.equal(one.card[1].cost, "cost: after your note");
    assert.doesNotMatch(said([one.view, one.card]), /45,?600|47,?424|7\.7/);
    assert.deepEqual([...new Set(one.view.checks.rows.filter((row) => row.name !== "Your hours").map((row) => row.state))], ["?"]);
  }
  const marked = (b) => { b.open_trades[2].mark = note(true, true, "2027-01-11T11:20:00Z"); b.signals_not_taken.at(-1).page = { status: "SHOWN", values: {}, costs: null, for_information: open }; };
  const after = world({ paper: paperPages(marked) }).page(LOCKED);
  assert.deepEqual([after.view.show, after.view.amber, after.view.locked], [true, null, null]);
  assert.deepEqual([after.chart.shape.dashed, after.chart.shape.zone, after.chart.shape.badge.words[1]], [true, null, "not taken"]);
  // Notes OFF: every open trade counts as hidden, also one with a note.
  const off = world({ paper: paperPages((b) => { marked(b); b.marks.status = "OFF"; }) });
  assert.deepEqual([off.page(K.btc).view.show, off.page(K.ada).view.show, off.page(LOCKED).view.show], [false, false, false]);
});

test("the amber line stands on the VT-EMA page of the hidden coin only, whatever the price does", () => {
  const { page } = world();
  assert.equal(page("vt:BTCUSDT").view.amber, "Your mark is needed for BTC in the Paper record. Save it before you read this BTC page: its chart, last price and result can show how your open trade is doing.");
  assert.deepEqual([page("vt:ETHUSDT").view.amber, page(P(7)).view.amber, page(K.btc).view.amber], [null, null, null]);
});

test("while a trade waits for its entry its chart is there; a missing stop and a turning price that cannot be are said, never made up", () => {
  const { page } = world({ paper: paperPages((b) => { b.signals_not_taken[0].page.for_information.stop_price = null; }), vt: vtPages((b) => { b.coins[0].page.turning_price = null; }) });
  assert.equal(page(K.xrp).view.show, true);
  assert.ok(page(K.xrp).chart.candles.length > 10);
  assert.match(said(page(K.busy).view.plan), /could not be worked out/);
  assert.match(said(page("vt:BTCUSDT").view.plan), /no price above zero can turn it at the next close/);
  assert.equal(page("vt:BTCUSDT").card[0][2][1].text, "none");
});

test("prices: the coin's smallest step, the full value in the tooltip; a practice price gets no added zeros", () => {
  assert.deepEqual([["BTCUSDT", "45620.123456"], ["ETHUSDT", "2300"], ["XRPUSDT", "2.43612"], ["DOGEUSDT", "0.3119149"]].map(([coin, value]) => price(coin, value).text), ["45,620.1", "2,300.00", "2.4361", "0.31191"]);
  assert.equal(price("BTCUSDT", "45620.123456").title, "45620.123456");
  assert.deepEqual([practicePrice("BTCUSDT", "45620.123"), practicePrice("BTCUSDT", "45620"), practicePrice("ETHUSDT", "2300.100"), practicePrice("BTCUSDT", "106.0"), practicePrice("ETHUSDT", null)], ["45620.1", "45620", "2300.10", "106.0", null]);
  assert.deepEqual(spread([10, 12, 60], 13), [10, 23, 60]);
});

test("the size box of VT-EMA: the amount at the turning price is a gain or a loss by the side and the two prices", () => {
  // Position by the rule: 14% of 1,000 USDT = 140 USDT. SYNTHETIC prices.
  const turns = (side, last, turning, more = {}) => {
    const { page } = world({ vt: vtPages((b) => { b.coins[0].at_last_daily_close.position = side; Object.assign(b.coins[0].page, { last_close: last, turning_price: turning, ...more }); }) });
    const row = page("vt:BTCUSDT").view.size.rows.find((one) => one.name.startsWith("If it goes to"));
    return [row.value.text, row.tone];
  };
  assert.deepEqual(turns("long", "90", "91.925"), ["+2.99 USDT", "win"]);
  assert.deepEqual(turns("long", "90", "88.075"), ["−2.99 USDT", "loss"]);
  assert.deepEqual(turns("short", "90", "88.075"), ["+2.99 USDT", "win"]);
  assert.deepEqual(turns("short", "90", "91.925"), ["−2.99 USDT", "loss"]);
  assert.deepEqual(turns("long", "90", null), ["One daily close cannot turn it now.", undefined]);
  assert.equal(turns("long", "90", null, { problem: "SYNTHETIC problem.", ema20: null, ema50: null })[0], "not known");
});

test("a signal that still says waiting after its entry time is hidden like an open trade, until the note is saved", () => {
  const entry = Date.parse("2027-01-12T08:15:00Z");
  const from = Date.parse("2027-01-12T08:00:00Z"); // every candle after the signal
  const late = (after) => {
    const one = world({ at: entry + 5 * 3_600_000, moved: { from: from - 4 * 3_600_000, after: 0 } });
    const candles = [...readCandles(futuresBody("XRPUSDT", "4h")), { at: from, open: "9", high: String(9 + after), low: "8", close: "9", volume: "1" }];
    const item = one.items.find((row) => row.key === K.xrp);
    return { ...one.page(K.xrp), chart: chartView(item, one.items, candles, 40), vt: one.items };
  };
  const [up, down] = [late(1), late(2)];
  assert.equal(up.item.raw.state, "WAITING_FOR_ENTRY");
  assert.deepEqual([up.view.show, up.plan, up.chart.hidden, up.chart.own], [false, null, true, up.chart.candles.length - 1]);
  assert.equal(said([up.view, up.chart, up.card]), said([down.view, down.chart, down.card]));
  assert.ok(up.chart.candles.every((one) => one.at < from));
  assert.deepEqual([up.status.needed, up.status.status[0].text], [true, "Result hidden until you mark it"]);
  assert.match(said(up.view.trade), /hidden until you save your note/);
  // Exactly from its entry time on, and also when that time is not known.
  assert.deepEqual([world({ at: entry - 1 }).page(K.xrp).view.show, world({ at: entry }).page(K.xrp).view.show], [true, false]);
  assert.equal(world({ paper: paperPages((b) => { b.today.signals[0].entry_at = null; }) }).page(K.xrp).view.show, false);
  // With the note it is open again, and nothing says that the entry is still to come.
  const noted = world({ at: entry + 1000, paper: paperPages((b) => { b.today.signals[0].mark = note(true, true, "2027-01-12T08:05:00Z"); }) }).page(K.xrp);
  assert.deepEqual([noted.view.show, noted.chart.hidden], [true, false]);
  assert.doesNotMatch(said([noted.view, noted.status]), /[Ww]aiting for the entry|before the entry|entry comes/);
});

test("'Other lists' names another rule of the Paper record that waits or is open; a hidden trade names none, however the others end", () => {
  const others = (one, key) => one.page(key).card[1].others;
  // T1 waits in XRP and T3 is open there with a note: each names the other. An ended one is not named.
  const both = world({ paper: paperPages((b) => { Object.assign(b.open_trades.find((row) => `paper:${row.signal_id}` === K.ada), { coin: "XRPUSDT", side: "short" }); }) });
  assert.deepEqual([others(both, K.xrp), others(both, K.ada)], ["Other lists: T3 SHORT, against this one", "Other lists: T1 LONG, against this one"]);
  assert.doesNotMatch(others(both, K.xrp), /R2/);
  const signal = (status, outcome) => ({ ...practicePages().items[1], signal_id: P(9), coin: "BTCUSDT", side: "SHORT", status, outcome });
  const cases = [signal("TRIGGERED", null), signal("CLOSED", { result: "CLOSED", at: "2027-01-12T07:30:00Z", reason: "TARGET", r_after_costs: "1.7" })].map((one) => {
    const { page } = world({ practice: { ...practicePages(), items: [...practicePages().items, one] }, vt: vtPages((b) => { if (one.outcome) b.coins[0].at_last_daily_close.position = "short"; }) });
    return [K.btc, LOCKED].map((key) => { const { view, card, status } = page(key); return { card, status, view }; });
  });
  assert.equal(said(cases[0]), said(cases[1]));
  for (const { card, view } of cases[0]) assert.deepEqual([card[1].others, view.others.said], ["Other lists: after your note", ["Other lists: after your note."]]);
  const marked = world({ paper: paperPages((b) => { b.open_trades[2].mark = note(true, true, "2027-01-11T11:20:00Z"); }) });
  assert.match(others(marked, K.btc), /^Other lists: VT-EMA LONG, (with|against) this one$/);
});

test("the average curves: from 250 candles on, only the visible part, never past a hidden trade's candle; the figures stay the API's", () => {
  const { page } = world();
  const DRAWN = "Curves are drawn from public candles, for display only.";
  for (const key of ["vt:BTCUSDT", P(7), K.sol]) {
    const { chart } = page(key);
    assert.deepEqual([chart.note, chart.curves.map((one) => one.className)], [DRAWN, ["fast", "slow"]], key);
    for (const one of chart.curves) assert.deepEqual(one.parts.map((points) => points.length), [chart.candles.length], key);
  }
  // EMA20 by hand over the same candles.
  const closes = readCandles(futuresBody("BTCUSDT", "1d")).map((one) => Number(one.close));
  const ema = closes.reduce((value, close) => value + (close - value) * 2 / 21);
  assert.ok(Math.abs(page("vt:BTCUSDT").chart.curves[0].parts[0].at(-1).value - ema) < 1e-6);
  const few = world({ count: 249 }).page("vt:BTCUSDT").chart;
  assert.deepEqual([few.curves, few.note], [[], "No curve of the average is drawn: it needs at least 250 candles, and 249 are there."]);
  assert.deepEqual([page(K.ada).chart.curves, page(K.ada).chart.note], [[], null], "T3 has no average");
  // R2, hidden: the day's average starts new at 00:00 UTC and ends with the signal's candle.
  const { item, chart } = page(K.btc);
  assert.equal(chart.note, DRAWN);
  const points = chart.curves[0].parts.at(-1);
  assert.equal(points.at(-1).at, chart.own);
  assert.equal(new Date(chart.candles[points[0].at].at).toISOString().slice(11), "00:00:00.000Z");
  const day = chart.candles.slice(points[0].at);
  const volume = day.reduce((sum, one) => sum + Number(one.volume), 0);
  assert.ok(Math.abs(points.at(-1).value - day.reduce((sum, one) => sum + (Number(one.high) + Number(one.low) + Number(one.close)) / 3 * Number(one.volume), 0) / volume) < 1e-6);
  const items = world().items;
  const bare = readCandles(futuresBody("BTCUSDT", "1h")).map((one) => ({ ...one, volume: undefined }));
  assert.deepEqual([chartView(item, items, bare, 40).curves, chartView(item, items, bare, 40).note], [[], "No curve of the average is drawn: candles or volumes of the day are missing."]);
  // The API sends no figure: it is said so, though the curve is there.
  const none = world({ vt: vtBody() });
  const vt = none.page("vt:BTCUSDT");
  assert.deepEqual([vt.chart.curves.length, vt.chart.shape.averages.map((one) => one.text)], [2, ["EMA20", "EMA50"]], "without a figure only the name");
  assert.match(chartNote(vt.item, null).join(" "), /EMA20 and EMA50: not sent yet/);
  assert.match(said(vt.view), /EMA20 and EMA50 not sent yet/);
});

test("signal strength: only what is sent, each state its square; anything else is 'not sent yet', never 0", () => {
  const item = (page, more = {}) => ({ key: "paper:x", list: "paper", kind: "open", coin: "SOLUSDT", at: 1, raw: { mark: {}, page }, ...more });
  const of = (sent, more) => { const one = item({ status: "SHOWN", strength: sent }, more); return strengthOf(one, [one]); };
  assert.deepEqual(of(strength(0, { costs: ["NOT_KNOWN", 0, 1, "a"], event_risk: ["NO", 0, 1, "b"] })).squares, ["off", "off", "unknown"]);
  assert.deepEqual(of(strength(3)).squares, ["on", "on", "on"], "the number sent is shown, not one added up here");
  const lines = of(strength(1, { costs: ["YES", 1, 1, "a"], event_risk: ["NOT_KNOWN", 0, 1, "b"] })).rows;
  assert.deepEqual(lines.map((row) => [row.key, row.squares.join(), row.spoken]), [["costs", "on", "1 of 1 points"], ["level", "na,na", "does not count"], ["trend", "off", "0 of 1 points"], ["event_risk", "unknown", "not known"], ["order_flow", "na,na", "does not count"]]);
  for (const sent of [undefined, null, {}, { status: "NEW" }, { ...strength(2), points: null }, { ...strength(2), out_of: null }, { ...strength(2), parts: null }]) {
    const view = of(sent);
    assert.deepEqual([view.state, view.beside, view.rows.length, view.squares], ["not-sent", "not sent yet", 0, undefined]);
    assert.doesNotMatch(said(view), /\d/);
  }
  assert.equal(strengthOf(item(null), []).state, "not-sent");
  assert.equal(of(NOT_SCORED, { list: "vt" }).state, "not-scored");
  assert.equal(of(strength(2), { list: "flow" }), null, "order flow: nothing");
  // The screen's own look at a later signal not taken: no points, also when they were sent.
  const hidden = item(null, { key: "paper:old", raw: {} });
  const later = item({ status: "SHOWN", strength: strength(2) }, { kind: "not-taken", at: 2 });
  assert.deepEqual(Object.keys(strengthOf(later, [hidden, later])), ["title", "state", "beside", "note", "rows"]);
});

test("costs in USDT and gold's result so far (SYNTHETIC): the figure sent, 'not sent yet' without it, never 0; every other row as before", () => {
  const sent = { in: "0.0933", out: "0.0911", out_is_about: true, round_trip: "0.1844", counted_round_trip: "0.2932", funding_included: false };
  const rows = (key, costs_usdt, more = () => {}) => world({ paper: paperPages((b) => { for (const row of [...b.open_trades, ...b.finished_trades.trades, ...b.today.signals, ...b.signals_not_taken]) if (costs_usdt !== undefined && row.page) row.page.costs_usdt = costs_usdt; more(b); }) }).page(key).view.trade.rows.map(({ name, value, tone }) => [name, value.text, tone]);
  const cost = (list) => list.filter(([name]) => /^(Entry cost|Costs, at)/.test(name));
  assert.deepEqual(cost(rows(K.sol, sent)), [["Entry cost, counted already", "−0.14 USDT", undefined]]);
  assert.deepEqual(cost(rows(K.ada, { ...sent, in: "0.10" })), [["Entry cost, counted already", "−0.15 USDT", undefined]]);
  assert.deepEqual(cost(rows(K.eth, sent)), [["Costs, at 1.5 times", "−0.29 USDT", undefined]]);
  assert.deepEqual(cost(rows(K.zero, sent)), [["Costs, at 1.5 times", "−0.29 USDT", undefined]], "finished without a note: its result stands there too");
  for (const missing of [undefined, null, {}, { in: null, counted_round_trip: null }]) {
    assert.deepEqual([cost(rows(K.sol, missing)), cost(rows(K.eth, missing))], [[["Entry cost, counted already", "not sent yet", undefined]], [["Costs, at 1.5 times", "not sent yet", undefined]]]);
  }
  const others = (list) => list.filter(([name]) => !/^(Entry cost|Costs, at)/.test(name));
  for (const key of [K.sol, K.ada, K.eth, K.zero]) assert.deepEqual(others(rows(key, sent)), others(rows(key, undefined)), key);
  // No cost in USDT for an open trade without its note, nor before the entry, just after it, just ended or not taken.
  for (const key of [K.btc, K.xrp, K.entered, K.ended, K.busy, LOCKED]) {
    const one = world({ paper: paperPages((b) => { for (const row of [...b.open_trades, ...b.finished_trades.trades, ...b.today.signals, ...b.signals_not_taken]) if (row.page) row.page.costs_usdt = sent; }) }).page(key);
    assert.deepEqual(cost(one.view.trade.rows.map(({ name }) => [name])), [], key);
    assert.doesNotMatch(said([one.view, one.card, one.chart, one.plan, one.status]), /0\.0933|0\.0911|0\.1844|0\.2932|−0\.14 USDT|−0\.29 USDT/, key);
  }
  const gold = (change) => { const practice = practicePages(); change(practice.items.find((one) => one.signal_id === P(7)).page); return world({ practice }).page(P(7)).view.trade.rows.map(({ name, value, tone }) => [name, value.text, tone]); };
  const name = "Since the entry, after costs";
  const before = gold(() => {});
  for (const [value, text, tone] of [["1.84", "+1.84%", "win"], ["-0.5", "−0.50%", "loss"], ["-1.236", "−1.24%", "loss"], ["0.00", "0.00%", undefined], [null, "none yet, or not known", undefined]]) {
    const list = gold((page) => { page.result_so_far_percent = value; });
    assert.deepEqual(list.find((one) => one[0] === name), [name, text, tone]);
    assert.deepEqual(list.filter((one) => one[0] !== name), before.filter((one) => one[0] !== name), "funding and price as before");
  }
  assert.deepEqual(before.find((one) => one[0] === name), [name, "not sent yet", undefined]);
});
