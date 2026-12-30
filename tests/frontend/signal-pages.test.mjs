// #516 full signal pages: what stands on each page and card, and what a hidden trade must not show. SYNTHETIC data.
import assert from "node:assert/strict";
import test from "node:test";
import { allItems, withNotes } from "../../apps/web/src/signal-lists.mjs";
import { cardCells, cardExtras, chartPlan, chartView, practicePrice, price, readCandles, signalPage } from "../../apps/web/src/signal-pages.mjs";
import { spread } from "../../apps/web/src/signal-page-view.mjs";
import { BTC, K, NOW, P, paperBody, practiceBody, vtBody } from "./signal-lists-fixture.mjs";
import { note } from "./paper-record-fixture.mjs";
import { AFTER, futuresBody, information, KINDS, LATER, paperPages, practicePages, vtPages } from "./signal-pages-fixture.mjs";

const LOCKED = `paper:${LATER.signal_id}`;
const settings = { account: "1000", risk: "1" };
function world({ paper = paperPages(), vt = vtPages(), practice = practicePages(), moved = {} } = {}) {
  const desk = withNotes(paper);
  const items = allItems({ practice, paper: desk, vt });
  const page = (key, now = NOW) => {
    const item = items.find((one) => one.key === key);
    const candles = readCandles(futuresBody(item.coin, item.timeframe, moved));
    return { item, view: signalPage(item, { items, complete: true, desk, vt, settings, now, candles }), chart: chartView(item, items, candles, 40), plan: chartPlan(item, items), card: [cardCells(item, items), cardExtras(item, items, true)] };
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
  assert.deepEqual(card("vt:ETHUSDT"), ["cost 0.16% for in and out", "Paper record — not proven", "No stop and no target. It ends when the trend turns.", "Other lists: S2 SHORT, the same way"]);
  for (const key of [K.xrp, K.ada, K.btc]) assert.deepEqual(card(key).slice(0, 3), ["cost 8.9% of the risk", "Lead — nothing passed", "Followed on paper only. No target price."], key);
  assert.deepEqual(card(K.busy).slice(0, 3), ["cost 8.9% of the risk", "Lead — nothing passed", "Not taken by the record. No result."]);
  assert.deepEqual(card(P(7)), ["cost 0.16% for in and out", null, null, "Other lists: —"]);
  assert.match(card(K.eth)[3], /^Other lists: S2 SHORT, against this one · VT-EMA SHORT, against this one$/);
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
    assert.deepEqual([chart.hidden, chart.own, chart.marks.length], [true, chart.candles.length - 1, 0]);
    assert.ok(chart.candles.every((one) => one.at + 3_600_000 <= from));
    return said([view, chart, card, page(LOCKED), items.filter((one) => one.list === "paper")]);
  });
  assert.equal(seen[0] === seen[1], true);
  assert.doesNotMatch(seen[0], /47111|44390|4\.32|3\.87|47,111|44,390/);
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
  assert.ok(after.chart.lines.every((line) => line.dashed));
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
