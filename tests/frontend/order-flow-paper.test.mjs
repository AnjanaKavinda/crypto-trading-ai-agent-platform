// #516 order-flow cards and pages: what may be said. Every answer is SYNTHETIC.
import assert from "node:assert/strict";
import test from "node:test";
import { feedView, flowBox, flowCard, flowChart, flowEmpty, flowItems, flowMarks, flowPage, flowPlan, flowShape, monthlyTables, readFlow, saveSeen, why } from "../../apps/web/src/order-flow-paper.mjs";
import { readCandles } from "../../apps/web/src/signal-pages.mjs";
import { fits } from "../../apps/web/src/signal-lists.mjs";
import { NOW } from "./signal-lists-fixture.mjs";
import { ended, feed, flowBody, flowSignal, keyOf, open, priceMoved, STATES, withPage } from "./order-flow-fixture.mjs";
import { futuresBody } from "./signal-pages-fixture.mjs";

const body = flowBody();
const items = flowItems(body);
const item = (name, from = items) => from.find((one) => one.key === keyOf(name));
const card = (name, more = {}, from = body) => flowCard(item(name, flowItems(from)), { items: [], complete: true, feed: feedView(from, NOW), now: NOW, ...more });
const lines = (name, more, from) => card(name, more, from).lines.map((one) => [one.name, one.refused ?? one.result, one.sub ?? null, one.costs]);
const said = (name, more, from) => card(name, more, from).status.map((one) => one.text);
const candles = readCandles(futuresBody("BTCUSDT", "15m", { count: 1000 }));
const page = (name, more = {}, from = body) => flowPage(item(name, flowItems(from)), { items: [], complete: true, body: from, feed: feedView(from, NOW), settings: { account: "1000", risk: "1" }, now: NOW, candles, ...more });

test("one signal is one card; every state of a trade is said as it is", () => {
  assert.equal(new Set(items.map((one) => one.key)).size, STATES.length);
  assert.deepEqual(lines("waiting"), [["Close stop", "–", "waiting", "20%"], ["Wide stop", "–", "waiting", "10%"]]);
  assert.equal(card("waiting").entry.text, "≈2,300.00");
  assert.deepEqual(card("waiting").time, ["time limit", "12 hours"]);
  assert.deepEqual(lines("open"), [["Close stop", "about +0.34", "open", "20%"], ["Wide stop", "about +0.17", "open", "10%"]]);
  assert.deepEqual(lines("one-ended").map((one) => one.slice(1, 3)), [["about +6.27", "target, 09:31"], ["about +1.27", "open"]]);
  assert.ok(said("one-ended").includes("The close-stop trade has ended, the wide one is still open."));
  assert.deepEqual(lines("same"), [["Same trade", "about +0.88", "open", "9.4%"]]);
  assert.deepEqual(said("ended-about"), ["After costs.", "Final after the morning check."]);
  assert.deepEqual(lines("back").map((one) => one.slice(1, 3)), [["not known", "until the check"], ["not known", "until the check"]]);
  assert.deepEqual(lines("final").map((one) => one.slice(1, 3)), [["−4.99", "stop, 14:57"], ["+0.14", "time was up"]]);
  assert.deepEqual(said("final"), ["Final, after costs."]);
  assert.deepEqual(said("changed"), ["Final, after costs.", "Live before: about +1.45 and +1.09"]);
  assert.deepEqual(lines("not-confirmed").map((one) => one.slice(1, 3)), [["–", "not counted"], ["–", "not counted"]]);
  assert.doesNotMatch(JSON.stringify([card("not-confirmed"), page("not-confirmed").stops]), /6\.66|7\.77/);
  assert.deepEqual(lines("result-unknown")[1].slice(1, 3), ["not known", "data missing"]);
  assert.equal(card("not-taken").notTaken, "Not taken: the stop would be 2.3% away. The limit is 2%. No result.");
  assert.deepEqual([card("late").late, card("found").late], ["Published 48 seconds after the signal.", "You could not have taken this one. Found only by the morning check."]);
});

test("a wide stop above 10% is refused: its percent, no result, never a loss or a missed win", () => {
  for (const name of ["wide-refused", "win"]) {
    assert.deepEqual(lines(name)[1], ["Wide stop", "not taken, costs above 10%", null, "12.5%"]);
    const box = page(name).stops[1];
    assert.deepEqual([box.bar, box.rows.length, box.result.value], [null, 1, undefined]);
    assert.doesNotMatch(JSON.stringify([card(name), box]), /missed|would have/i);
  }
});

test("Win and Loss follow the close stop, only when final; what is not counted stands in neither", () => {
  const under = (show) => items.filter((one) => fits(one, { show, list: "flow" })).map((one) => one.key.replace("flow:SYNTHETIC-", "")).sort();
  assert.deepEqual(under("WIN"), ["changed", "found", "win"]);
  assert.deepEqual(under("LOSS"), ["final"]); // its wide stop won
  assert.equal(under("ALL").length, STATES.length);
  assert.ok(["ended-about", "not-confirmed", "result-unknown", "marks", "not-taken"].every((name) => under("CLOSED").includes(name)));
});

test("fixed sentences: with, without and not known order flow; the group decides the tag", () => {
  assert.equal(why(item("open")), "Heavy selling below yesterday’s low did not push the price further. It came back inside.");
  assert.equal(why(item("price-only")), "Two lows in the buying zone of a rise, the second higher. The order flow was not there.");
  assert.equal(why(item("not-known")), "The price broke yesterday’s low and stayed below. If the order flow was there, is not known yet.");
  assert.deepEqual(["open", "not-known", "late", "price-only"].map((name) => [card(name).tag, card(name).look, card(name).pills[0][0]]),
    [["Order flow", "with", "Order flow: yes"], ["Order flow?", "unknown", "Order flow: not known yet"], ["Order flow", "late", "Order flow: yes"], ["Price only", "price", "Order flow: no"]]);
  assert.equal(card("found").lines[0].tone, undefined); // grey
});

test("Seen only where the API allows it, never on one he could not have taken", () => {
  assert.equal(card("open").seen.ask, true);
  assert.equal(card("final").seen, null);
  const late = flowBody((b) => { b.signals.find((one) => one.id.endsWith("-late")).can_be_seen = true; });
  assert.equal(card("late", {}, late).seen, null);
  assert.equal(card("open", { seen: { saved: NOW } }).seen.at, "Seen 13:37:00");
  assert.deepEqual(card("open", { seen: { problem: "SYNTHETIC reason." } }).seen, { ask: true, busy: false, problem: "SYNTHETIC reason." });
});

test("the feed: an answer older than 15 seconds counts as lost, and open trades stand still", () => {
  assert.equal(feedView(body, NOW).state, "OK");
  assert.equal(feedView(body, NOW + 13_000).state, "OK");
  assert.equal(feedView(body, NOW + 15_000).state, "LOST");
  const view = card("open", { feed: feedView(body, NOW + 15_000) });
  assert.equal(view.lines[0].sub, "stands still");
  assert.match(view.status[0].text, /^Live feed lost since /);
  assert.equal(page("open", { feed: feedView(body, NOW + 15_000) }).stops[0].bar, null);
  const only = flowBody((b) => { b.feed.coins.ETHUSDT.trades.lost_since = NOW - 60_000; });
  assert.deepEqual([card("open", {}, only).lines[0].sub, card("same", {}, only).lines[0].sub], ["open", "stands still"]);
  assert.equal(feedView(flowBody((b) => { b.feed.coins.BTCUSDT.book.lost_since = NOW; }), NOW).state, "BOOK");
});

test("no signal is said only when the feed ran, the laptop was on and the check has run", () => {
  const empty = (change = () => {}) => { const b = flowBody(change, []); return flowEmpty(b, [], "mine", NOW).title; };
  assert.equal(empty(), "No signal yet.");
  for (const change of [(b) => { b.feed.state = "LOST"; }, (b) => { b.feed.state = "NOT_RUNNING"; }, (b) => { b.feed.off = { from: NOW - 9e6, until: NOW - 7e6 }; }, (b) => { b.last_check = NOW - 40 * 3_600_000; }, (b) => { b.last_check = null; }, (b) => { b.missing_data = [{ from: NOW - 9e6, until: NOW - 7e6 }]; }]) assert.equal(empty(change), "Nothing is shown here.");
});

test("the box says every state of the list and of its feed", () => {
  const text = (change = () => {}, signals) => { const view = flowBox(flowBody(change, signals), { now: NOW, items }); return [view.title, ...view.lines.map((one) => `${one.title} ${one.text}`)].join(" | "); };
  assert.equal(flowBox(null, { now: NOW, error: { status: 404 } }).title, "Order flow: not started yet");
  assert.equal(flowBox(null, { now: NOW, error: { status: 500 } }).title, "Order flow: could not be read.");
  for (const [change, expected] of [[() => {}, /^live feed: trades and order book OK$/], [(b) => { b.feed.state = "LOST"; b.feed.since = NOW - 60_000; }, /Live feed lost since .*No signal is not the same as nothing happened/], [(b) => { b.feed.coins.BTCUSDT.book.lost_since = NOW; }, /Order book lost since .*no paper trade is made/],
    [(b) => { b.feed = feed({ off: { from: NOW - 9e6, until: NOW - 7e6 } }); }, /The laptop was off from /], [(b) => { b.feed.waiting_for = ["SYNTHETIC order book"]; }, /Just started\. .*SYNTHETIC order book/], [(b) => { b.feed.clock_difference_ms = -2400; }, /The clock is 2\.4 seconds off/], [(b) => { b.last_check = null; }, /The morning check has not run yet/],
    [(b) => { b.missing_data = [{ from: NOW - 9e6, until: NOW - 7e6 }]; }, /Saved data missing: /], [(b) => { b.status = "ENDED"; b.until = NOW; b.reason = "SYNTHETIC"; }, /This list has ended\..*Reason: SYNTHETIC/], [(b) => { b.status = "NOT_STARTED"; }, /not started\..*your yes to the start/], [(b) => { b.status = "WAITING_FOR_THE_START"; }, /waiting for the start/],
    [(b) => { b.status = "UNREADABLE"; b.reason = "SYNTHETIC"; }, /cannot be read now\..*Reason: SYNTHETIC/], [(b) => { b.status = "REHEARSAL"; b.signals = []; b.counts = null; b.rehearsal = { patterns_found: 4 }; }, /Rehearsal\..*patterns found: 4/]]) assert.match(text(change), expected);
  assert.match(flowBox(body, { now: Date.parse("2027-02-01T03:00:00Z"), items }).lines.map((one) => one.title).join(), /No signals on the 1st of a month/);
});

test("the page: both stops with their bars, honest costs, a capped size, and what is not sent", () => {
  const view = page("open");
  assert.deepEqual(view.stops.map((one) => [one.state, one.bar.place, one.result.value]), [["open, followed live", 0.4, "about +0.34 USDT"], ["open, followed live", 0.3, "about +0.17 USDT"]]);
  // 0.010 BTC at 45,600: 456 USDT. Stop 0.8% = 3.648, costs 20% of it, at 1.5 times 1.0944.
  assert.deepEqual(view.stops[0].rows.map((one) => one.value.text), ["45,235.2", "46,329.6", "0.010 BTC, 456 USDT", "about −4.74 USDT", "about +6.20 USDT", "20%"]);
  const check = (name) => view.checks.rows.find((one) => one.name === name);
  assert.deepEqual([check("Close stop").state, check("Wide stop").state, check("Event risk").text], ["–", "✓", "not sent yet"]);
  assert.match(check("Close stop").text, /20% of its price loss\. Above the 10% that practice signals allow\. You approved this exception for this list$/);
  assert.match(view.size.lines[0].text, /round-trip cost 0\.16%.*The close stop’s position was capped at your account of 1,000 USDT/);
  assert.equal(view.size.rows.find((one) => one.name.startsWith("Loss")).value.text, "−9.60 USDT");
  assert.deepEqual(view.levels.missing, [["The levels in the way", "not sent yet"]]);
  assert.deepEqual(view.faster.rows.map((one) => one.cells[0].text), ["2 seconds", "30 seconds", "60 seconds"]);
  assert.equal(view.volume.rows.length, 5);
  assert.equal(page("same").stops.length, 1);
  const sent = flowBody((b) => { b.signals = b.signals.map(withPage); });
  assert.ok(page("open", {}, sent).levels.rows.length > 4);
  assert.match(page("open", {}, sent).checks.rows.at(-1).text, /no high-impact event/);
  assert.deepEqual(page("waiting").stops.map((one) => one.result.text), ["No result before the entry.", "No result before the entry."]);
});

test("about and final are never mixed, and nothing says “in time”", () => {
  for (const [name] of STATES) {
    const view = page(name);
    for (const one of view.stops) if (one.state === "final") assert.doesNotMatch(one.result.value ?? "", /about/); else if (one.result?.value) assert.match(one.result.value, /^(about|not known)/);
    assert.doesNotMatch(JSON.stringify([view, card(name)]), /in time|v2\b|★|win rate/i, name);
    if (!name.startsWith("open")) continue;
    assert.match(view.line, /published within 30 seconds/);
  }
  assert.match(page("late").line, /published later/);
});

test("the chart: the signal's own candle, wide lines dashed; a refused stop is not drawn", () => {
  const plan = flowPlan(item("open"));
  assert.deepEqual(plan.lines.map((one) => [one.name, one.dashed]), [["wide target", true], ["close target", false], ["entry", false], ["close stop", false], ["wide stop", true]]);
  assert.ok(plan.own <= item("open").at && item("open").at - plan.own <= 900_000);
  assert.deepEqual(flowPlan(item("wide-refused")).lines.map((one) => one.name), ["close target", "entry", "close stop"]);
  const drawn = flowChart(item("open"), candles, 60);
  assert.deepEqual([drawn.candles[drawn.own].at, drawn.marks.length], [plan.own, 1]);
});

test("a price alone changes no shape and no amber line; the monthly table adds nothing together", () => {
  assert.equal(flowShape(priceMoved(body, "9.99", 0.9)), flowShape(body));
  const hidden = { list: "paper", kind: "open", coin: "BTCUSDT", key: "paper:x", active: true, raw: { side: "long" } };
  assert.deepEqual(flowMarks([hidden]), ["Your mark is needed for BTC in the Paper record. Save it before you look at BTC here."]);
  assert.equal(page("open", { items: [hidden] }).amber, "Your mark is needed for BTC in the Paper record. Save it before you read this BTC page: its chart and result can show how your open trade is doing.");
  assert.equal(page("open", { items: [{ ...hidden, raw: { side: "long", mark: {} } }] }).amber, null);
  assert.deepEqual(monthlyTables(body).map((one) => [one.title, one.rows.length]), [["Close stop", 3], ["Wide stop", 3]]);
});

test("the two requests: the answer is checked, and a refused Seen gives the API's own sentence", async () => {
  const reply = (status, answer) => async () => ({ status, json: async () => answer });
  assert.equal((await readFlow(reply(200, body))).status, "RUNNING");
  await assert.rejects(readFlow(reply(404, {})), { status: 404 });
  await assert.rejects(readFlow(reply(200, { status: "RUNNING" })));
  assert.deepEqual(await saveSeen(reply(201, { seen_at: 5 }), "a"), { seen_at: 5 });
  for (const [status, code] of [[409, "ALREADY_SEEN"], [409, "TOO_LATE_FOR_SEEN"], [404, "UNKNOWN_SIGNAL"], [503, "SEEN_OFF"], [503, "NOT_SAVED"]]) assert.deepEqual(await saveSeen(reply(status, { code, detail: `SYNTHETIC ${code}` }), "a"), { problem: `SYNTHETIC ${code}` });
  assert.ok((await saveSeen(async () => { throw new Error("off"); }, "a")).problem);
  assert.ok(flowItems({ signals: [flowSignal("x", { close: open("1") }), { id: 4 }] }).length === 1);
});

test("the levels: all not known just after a signal, then all twelve; the reason is said once", () => {
  const names = ["prior_day_high", "prior_day_low", "prior_day_poc", "prior_day_vah", "prior_day_val", "prior_week_high", "prior_week_low", "prior_week_poc", "prior_week_vah", "prior_week_val", "hours48_high", "hours48_low"];
  const event_risk = { status: "KNOWN", high_impact_ahead: false, hours: 12, event: null, reason: null };
  const sent = (levels) => page("open", {}, flowBody((b) => { b.signals.find((one) => one.id.endsWith("-open")).page = { levels, event_risk }; })).levels;
  const early = sent({ values: {}, not_known: Object.fromEntries(names.map((name) => [name, "CANDLES_MISSING"])) });
  assert.equal(early.missing.length, 1);
  assert.equal(early.missing[0][0].split(", ").length, 12);
  assert.equal(early.missing[0][1], "not known: candles are missing");
  const later = sent({ values: Object.fromEntries(names.map((name, at) => [name, String(45_700 + at)])), not_known: {} });
  assert.deepEqual([later.missing, later.rows.length - early.rows.length], [[], 12]);
});

test("an assumed exit cost is a small note at its own trade, live and final", () => {
  const at = NOW - 3_600_000;
  const run = (final) => flowBody(() => {}, [flowSignal("a", { minutes: 300, close: (() => { const one = ended("1.20", "target", at, final); (one.final ?? one.about).exit_cost_assumed = true; return one; })(), wide: ended("0.40", "time", at, final) })]);
  for (const body of [run(null), run("1.20")]) {
    assert.deepEqual(card("a", {}, body).marks, ["exit cost assumed"]);
    assert.deepEqual(page("a", {}, body).stops.map((one) => one.note), ["exit cost assumed", null]);
    assert.match(page("a", {}, body).faster.rows[0].cells[1].text, /, exit cost assumed$/);
    assert.doesNotMatch(page("a", {}, body).faster.rows[0].cells[2].text, /assumed/);
  }
  assert.deepEqual(card("open").marks, []);
});

test("a time that is not known any more is said so: never 'found by the check' or 'never published'", () => {
  const body = flowBody((b) => { const one = b.signals.find((row) => row.id.endsWith("-late")); Object.assign(one, { alert: "time not known" }); Object.assign(one.times, { decided: null, published: null }); });
  assert.equal(card("late", {}, body).late, "You could not have taken this one. It is not known when it was published.");
  const times = (view) => ["Decided", "Published"].map((name) => view.times.rows.find((one) => one.name === name).value.text);
  assert.deepEqual(times(page("late", {}, body)), ["not known", "not known"]);
  assert.deepEqual(times(page("found")), ["found by the check", "never"]);
});

test("the last check belongs to an earlier run: no final figure, and the check has not run yet", () => {
  const body = flowBody((b) => { Object.assign(b, { last_check: null, missing_data: null }); for (const one of b.signals) { Object.assign(one, { final: null, outcome: null }); for (const trade of one.trades) trade.final = null; } });
  assert.deepEqual(lines("final", {}, body).map((one) => one[1]), ["about −4.99", "about +0.14"]);
  assert.deepEqual(said("final", {}, body), ["After costs.", "Final after the morning check."]);
  assert.match(page("final", {}, body).line, /ended, about/);
  assert.deepEqual([item("final", flowItems(body)).result, flowEmpty(body, [], "mine", NOW).title], [null, "Nothing is shown here."]);
  assert.match(flowBox(body, { now: NOW, items: [] }).lines.map((one) => one.title).join(), /The morning check has not run yet/);
});

test("stopped: ended from that time on, while open trades still run on and are followed", () => {
  const box = (change, list) => { const body = flowBody((b) => { Object.assign(b, { status: "ENDED", stopped_at: NOW - 3_600_000, until: NOW + 86_400_000 }); change?.(b); }); return flowBox(body, { now: NOW, items: list }); };
  const running = box(null, items);
  assert.deepEqual([running.feed, running.state, running.lines[0].title], [true, "ok", "This list has ended."]);
  assert.match(running.lines[0].text, /^On 12 Jan, 12:37 \(Colombo\)\. No new signals\. Open trades still end by their rules\./);
  assert.match(box((b) => { b.feed.state = "LOST"; b.feed.since = NOW - 60_000; }, items).lines[1].title, /^Live feed lost since /);
  const over = box(null, items.filter((one) => !one.active));
  assert.deepEqual([over.feed, over.lines.length], [false, 1]);
  assert.doesNotMatch(over.lines[0].text, /Open trades/);
  assert.equal(flowBox(flowBody((b) => { b.stopped_at = null; }), { now: NOW, items }).title, "live feed: trades and order book OK");
});
