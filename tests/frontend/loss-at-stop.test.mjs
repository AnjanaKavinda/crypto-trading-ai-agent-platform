// #516 "Loss at the stop with costs": when the line is there, what it says, and when it goes. Every trade, price and figure is SYNTHETIC.
import assert from "node:assert/strict";
import test from "node:test";
import { allItems, withNotes } from "../../apps/web/src/signal-lists.mjs";
import { guarded, hourlyMoves, lossAtStop, lossFigures, markFacts, signalPage } from "../../apps/web/src/signal-pages.mjs";
import { P } from "./signal-lists-fixture.mjs";
import { practicePages } from "./signal-pages-fixture.mjs";
import { A, B, asNewApi, at, keyOf, noted, olderWorld } from "./older-note-fixture.mjs";
import { lossOf, withLoss } from "./loss-at-stop-fixture.mjs";

const settings = { account: "1000", risk: "1" };
function pageOf(one, key, shape = withLoss) {
  const desk = guarded(withNotes(shape(one.paper, one.now)), one.now);
  const items = allItems({ practice: practicePages(), paper: desk, vt: one.vt, now: one.now });
  const item = items.find((given) => given.key === key);
  const { trade } = signalPage(item, { items, complete: true, desk, vt: one.vt, settings, now: one.now, candles: null });
  return { loss: lossAtStop(item, items), trade, item, items };
}
const rowsOf = ({ trade }) => trade.rows.filter((row) => row.edge).map((row) => [row.name, row.value.text]);
const both = (loss) => [["Costs, if the stop is hit", `about −${loss.costs} USDT`], ["Loss at the stop with costs", `about −${loss.total} USDT`]];
const off = (body) => { const b = withLoss(body); b.marks.status = "OFF"; return b; };
const broken = (body) => { const b = withLoss(body); b.marks.status = "UNREADABLE"; return b; };

test("the line in every state of a paper signal (SYNTHETIC)", () => {
  const own = lossOf(0);
  const later = at("13:30");
  const SHOWN = [["waiting", { trades: [B], now: at("09:07") }], ["waiting, its entry time has passed", { trades: [B], now: at("09:20") }], ["waiting, noted", { trades: [noted(B)], now: at("09:12") }],
    ...["entered", "open"].flatMap((stage) => [[`${stage}, no note`, { trades: [{ ...B, stage }], now: later }], [`${stage}, noted`, { trades: [noted({ ...B, stage })], now: later }],
      [`${stage}, notes off`, { trades: [{ ...B, stage }], now: later }, off], [`${stage}, noted, notes off`, { trades: [noted({ ...B, stage })], now: later }, off], [`${stage}, notes cannot be read`, { trades: [{ ...B, stage }], now: later }, broken]])];
  for (const [said, given, shape] of SHOWN) {
    const seen = pageOf(olderWorld(given), keyOf(B), shape);
    assert.deepEqual(rowsOf(seen), both(own), said);
    assert.equal(seen.trade.lines.filter((line) => line.text === "Costs are fees and slippage, counted 1.5 times. Not included: funding, and a price jump past the stop. So the real loss can be larger.").length, 1, said);
    const names = seen.trade.rows.map((row) => row.name);
    assert.equal(names.indexOf("Costs, if the stop is hit"), names.indexOf("Loss at the stop, before costs") + 1, said);
  }
  // Left out, not taken and ended: no line; the API still sends the block for an ended trade.
  for (const stage of ["left-out", "not-taken", "ended", "finished"]) for (const mark of [false, true]) {
    if (mark && stage === "not-taken") continue;
    const trade = { ...B, stage };
    const seen = pageOf(olderWorld({ trades: [mark ? noted(trade) : trade], now: later }), keyOf(B));
    assert.deepEqual([seen.loss, rowsOf(seen)], [null, []], stage);
    assert.doesNotMatch(JSON.stringify(seen.trade), /with costs|counted 1\.5 times\. Not|price jump/, stage);
    if (["left-out", "not-taken"].includes(stage)) assert.deepEqual(seen.trade.rows.filter((row) => ["Size", "Loss at the stop, before costs"].includes(row.name)).map((row) => row.value.text), ["–", "–"]);
  }
  for (const key of ["vt:BTCUSDT", P(7)]) { const seen = pageOf(olderWorld({ trades: [B] }), key); assert.deepEqual([seen.loss, rowsOf(seen)], [null, []], key); }
});

test("closed until the older note: no line and no figure in any state; the trade whose running figures wait keeps its line (SYNTHETIC)", () => {
  for (const shape of [withLoss, (body, now) => asNewApi(withLoss(body), now)]) {
    for (const stage of ["waiting", "left-out", "entered", "open", "ended", "finished", "not-taken"]) {
      const one = olderWorld({ trades: [A, { ...B, stage }], now: at("13:30") });
      const seen = pageOf(one, keyOf(B), shape);
      assert.deepEqual([seen.loss, rowsOf(seen)], [null, []], stage);
      assert.doesNotMatch(JSON.stringify(seen.trade), new RegExp(Object.values(lossOf(1)).filter((text) => typeof text === "string").map((text) => text.replace(".", "\\.")).join("|")), stage);
      assert.equal(markFacts(seen.item, seen.items), null);
    }
    const waits = pageOf(olderWorld({ trades: [noted(A), { ...B, stage: "open" }], now: at("13:30") }), keyOf(A), shape);
    assert.deepEqual(rowsOf(waits), both(lossOf(0)));
    assert.match(JSON.stringify(waits.trade), /after your note on the later ETH trade/);
  }
});

test("the name is not in the answer, or a figure is not one: 'not sent yet', never 0 and never the loss before costs (SYNTHETIC)", () => {
  const shapes = [(body) => body, (body) => withLoss(body, { block: () => null }), (body) => withLoss(body, { block: () => ({ planned: "4.99", costs: null, total: "5.29" }) }), (body) => withLoss(body, { block: () => ({ planned: "4.99", costs: "x", total: "5.29" }) })];
  for (const shape of shapes) for (const stage of ["waiting", "entered", "open"]) {
    const seen = pageOf(olderWorld({ trades: [{ ...B, stage }], now: at("09:07") }), keyOf(B), shape);
    assert.deepEqual(rowsOf(seen), [["Loss at the stop with costs", "not sent yet"]], stage);
    assert.doesNotMatch(JSON.stringify(seen.trade), /5\.29|price jump/);
  }
  assert.equal(lossFigures(undefined), null);
  assert.deepEqual(lossFigures({ planned: "4.99", costs: "0.30", total: "5.30" }), { planned: "4.99", costs: "0.30", total: "5.30" }, "as sent, never worked out again");
});

test("waiting to entered: the 'about' figures, then those from the exact entry, and still 'about' (SYNTHETIC)", () => {
  const exact = { planned: "5.01", costs: "0.33", total: "5.34" };
  const waiting = pageOf(olderWorld({ trades: [B], now: at("09:07") }), keyOf(B));
  const entered = pageOf(olderWorld({ trades: [{ ...B, stage: "entered" }], now: at("09:31") }), keyOf(B), (body) => withLoss(body, { block: () => ({ ...lossOf(0), ...exact, about_entry: false }) }));
  assert.deepEqual([rowsOf(waiting), rowsOf(entered)], [both(lossOf(0)), both(exact)]);
});

test("R2's distance: above 2 it never reads 2.0; cut, not rounded, at the first decimals that show it (SYNTHETIC)", () => {
  const CASES = { "2.04": "2.04", "2.004": "2.004", "2.05": "2.1", "2.13": "2.1", "-2.04": "2.04", "2.049": "2.04", "2.0009999": "2.0009", "2": "2.0", "2.000": "2.0", "1.96": "2.0", "1.99": "2.0", "-3.5": "3.5", "12.04": "12.0" };
  for (const [sent, text] of Object.entries(CASES)) assert.equal(hourlyMoves(sent), text, sent);
  for (const sent of ["2.04", "2.004", "2.05", "2.13", "-2.04"]) {
    const one = olderWorld({ trades: [{ ...B, side: sent.startsWith("-") ? "long" : "short" }], now: at("09:07"), change: (b) => { Object.assign(b.today.signals[0].page.values, { distance_in_atr: sent, day_average: "2310.5" }); } });
    const key = keyOf({ ...B, side: sent.startsWith("-") ? "long" : "short" });
    const { item, items } = pageOf(one, key);
    const view = signalPage(item, { items, complete: true, desk: one.paper, vt: one.vt, settings, now: one.now, candles: null });
    const text = CASES[sent];
    const facts = markFacts(item, items);
    for (const sentence of [view.happening, facts.why.join("")]) assert.ok(sentence.includes(`That is ${text} hourly moves `), `${sent}: ${sentence}`);
    for (const { checks } of [view, facts]) assert.ok(checks.rows.find((row) => row.name === "Distance").text.startsWith(`${text} hourly moves from the day’s average`), sent);
  }
});
