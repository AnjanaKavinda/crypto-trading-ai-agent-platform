// #516 order-flow cards and pages: what may be said. Every answer is SYNTHETIC.
import assert from "node:assert/strict";
import test from "node:test";
import { feedView, flowBox, flowCard, flowChart, flowEmpty, flowItems, flowMarks, flowPage, flowPlan, flowShape, readFlow, saveSeen, why } from "../../apps/web/src/order-flow-paper.mjs";
import { candlesFrom, lostDays, monthlyTable, paymentsText, rehearsalTables, usdtResult } from "../../apps/web/src/order-flow-words.mjs";
import { readCandles } from "../../apps/web/src/signal-pages.mjs";
import { fits } from "../../apps/web/src/signal-lists.mjs";
import { NOW } from "./signal-lists-fixture.mjs";
import { ended, feed, flowBody, flowSignal, keyOf, monthly, open, priceMoved, rehearsal, STATES, withPage } from "./order-flow-fixture.mjs";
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
  assert.equal(card("not-taken").notTaken, "Not taken: the stop would be more than 2% away. No result.");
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
  assert.equal(why(item("price-only")), "Two lows in the buying zone of a rise, the second higher. Heavy selling at the second test was not there.");
  assert.equal(why(item("not-known")), "The price broke yesterday’s low and stayed below. Thin buy orders in the book, on the side the break runs into, are not known.");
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
  for (const change of [(b) => { b.feed.state = "LOST"; }, (b) => { b.feed.state = "NOT_RUNNING"; }, (b) => { b.feed.off = [{ from: NOW - 9e6, to: NOW - 7e6 }]; }, (b) => { b.last_check = "2027-01-10"; }, (b) => { b.last_check = null; }, (b) => { b.missing_data = [{ day: "2027-01-11", coin: "BTCUSDT", lost_seconds: { trades: 60, book: 0, bids: 0, asks: 0 }, raw_files_lost: false }]; }]) assert.equal(empty(change), "Nothing is shown here.");
});

test("the box says every state of the list and of its feed", () => {
  const text = (change = () => {}, signals) => { const view = flowBox(flowBody(change, signals), { now: NOW, items }); return [view.title, ...view.lines.map((one) => `${one.title} ${one.text}`)].join(" | "); };
  assert.equal(flowBox(null, { now: NOW, error: { status: 404 } }).title, "Order flow: not started yet");
  assert.equal(flowBox(null, { now: NOW, error: { status: 500 } }).title, "Order flow: could not be read.");
  for (const [change, expected] of [[() => {}, /^live feed: trades and order book OK$/], [(b) => { b.feed.state = "LOST"; b.feed.since = NOW - 60_000; }, /Live feed lost since .*No signal is not the same as nothing happened/], [(b) => { b.feed.coins.BTCUSDT.book.lost_since = NOW; }, /Order book lost since .*no paper trade is made/],
    [(b) => { b.feed = feed({ off: [{ from: NOW - 9e6, to: NOW - 7e6 }] }); }, /The laptop was off from 11:07 to 11:40\./], [(b) => { b.feed.waiting_for = "SYNTHETIC sentence of the program."; }, /The program is waiting: SYNTHETIC sentence of the program\.$/], [(b) => { b.feed.clock_difference_ms = -2400; }, /The clock is 2\.4 seconds off/], [(b) => { b.last_check = null; }, /The morning check has not run yet/],
    [(b) => { b.missing_data = [{ day: "2027-01-11", coin: "BTCUSDT", lost_seconds: { trades: 4500, book: 30, bids: null, asks: 0 }, raw_files_lost: true }]; }, /Saved data missing: 11 Jan, BTC\. Lost: trades 1 h 15 min, order book 30 s\. The raw files of the day are lost\. Not a quiet time/], [(b) => { b.status = "ENDED"; b.until = "2027-01-12"; b.reason = "SYNTHETIC"; }, /This list has ended\..*Reason: SYNTHETIC/], [(b) => { b.status = "NOT_STARTED"; }, /not started\..*your yes to the start/], [(b) => { b.status = "WAITING_FOR_THE_START"; }, /waiting for the start/],
    [(b) => { b.status = "UNREADABLE"; b.reason = "SYNTHETIC"; }, /cannot be read now\..*Reason: SYNTHETIC/], [(b) => { b.status = "REHEARSAL"; b.signals = []; b.counts = null; b.rehearsal = rehearsal; }, /Rehearsal\. Only the numbers are shown, no signal and no result\. Published: 4, 3 of them within 30 seconds\. Time to publishing: middle 2\.8 s, longest 41\.2 s\. The morning check found 5 price patterns\./]]) assert.match(text(change), expected);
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

const drawnLines = ({ levels }) => [levels.entry, levels.stop, ...levels.more].filter(Boolean).map((one) => `${one.text}${one.dotted ? ", dotted" : ""}`);
test("the chart: five lines, or three; the badge says entered or ended; the page and the big chart have the same lines (SYNTHETIC)", () => {
  const plan = flowPlan(item("open"), NOW);
  assert.deepEqual(drawnLines(plan), ["entry 45,600.0", "close stop 45,235.2", "wide target 47,059.2, dotted", "close target 46,329.6", "wide stop 44,870.4, dotted"]);
  assert.ok(plan.own <= item("open").at && item("open").at - plan.own <= 900_000);
  assert.equal(plan.from, item("open").at + 120_000);
  assert.deepEqual(drawnLines(flowPlan(item("wide-refused"), NOW)).map((one) => one.replace(/ [\d,.]+$/, "")), ["entry", "close stop", "close target"]);
  assert.deepEqual(drawnLines(flowPlan(item("same"), NOW)), ["entry 2,300.00", "stop 2,260.90", "target 2,378.20"]);
  assert.equal(flowPlan(item("not-taken"), NOW), null);
  const badge = (name) => flowPlan(item(name), NOW).badge.words.join(" · ");
  assert.deepEqual(["open", "one-ended", "waiting", "same", "ended-about", "not-confirmed", "result-unknown", "back", "late", "price-only"].map(badge), ["OF1 LONG · entered · open ›", "OF2 SHORT · entered · open ›", "OF1 SHORT · waiting for entry · open ›", "OF2 LONG · entered · open ›",
    "OF1 LONG · ended · details ›", "OF1 LONG · ended · details ›", "OF3 LONG · ended · details ›", "OF1 LONG · entered · open ›", "OF1 LONG · entered · open ›", "OF2 LONG · entered · open ›"]);
  for (const one of items) {
    const [big, page] = [flowPlan(one, NOW), flowChart(one, readCandles(futuresBody(one.coin, "15m", { count: 1000 })), 60)];
    assert.deepEqual([big?.zone ?? null, big?.exit ?? null, page.curves, page.shape.averages], [big ? "pair" : null, null, [], []]);
    assert.ok(page.candles.length <= 90);
    if (big) assert.deepEqual(drawnLines(page.shape), drawnLines(big), one.key); else assert.deepEqual([drawnLines(page.shape), page.shape.badge], [[], null]);
    if (page.candles[page.own]) assert.equal(page.candles[page.own].at, Math.floor((one.at - 1) / 900_000) * 900_000);
    assert.doesNotMatch(JSON.stringify([{ ...big, key: "" }, page.shape]), /result|\d USDT|profit|■|□/i, one.key);
  }
});

test("the words over the chart: since, from and to, not known; without wide lines no dotted sentence (SYNTHETIC)", () => {
  const said = (name) => flowPlan(item(name), NOW).said;
  assert.equal(said("one-ended").head, "OF2: SHORT since 12 Jan, 08:39 (Colombo), open for 4 hours");
  assert.equal(said("ended-about").head, "OF1: LONG from 12 Jan, 07:39 to 12 Jan, 12:57 (Colombo)");
  assert.equal(said("back").head, "OF1: LONG since 12 Jan, 09:37 (Colombo), not known if it is still open");
  assert.match(said("result-unknown").head, /^OF3: LONG since .+ \(Colombo\), ended, the time is not known$/);
  assert.equal(said("waiting").head, "OF1: SHORT, waiting for the entry at 12 Jan, 13:38 (Colombo)");
  assert.equal(said("open").frame, "Yellow frame: the 15-minute candle in which the signal came, 12 Jan, 09:36 (Colombo).");
  assert.deepEqual(["open", "same", "wide-refused"].map((name) => said(name).area), ["Dotted lines: the wide stop and its target.", null, null]);
  // The result decides no word, no time and no line.
  assert.deepEqual(JSON.stringify(flowPlan(item("open", flowItems(priceMoved(body, "-9.99", 0.01))), NOW)), JSON.stringify(flowPlan(item("open"), NOW)));
});

test("a price alone changes no shape and no amber line", () => {
  assert.equal(flowShape(priceMoved(body, "9.99", 0.9)), flowShape(body));
  const hidden = { list: "paper", kind: "open", coin: "BTCUSDT", key: "paper:x", active: true, raw: { side: "long" } };
  assert.deepEqual(flowMarks([hidden]), ["Your mark is needed for BTC in the Paper record. Save it before you look at BTC here."]);
  assert.equal(page("open", { items: [hidden] }).amber, "Your mark is needed for BTC in the Paper record. Save it before you read this BTC page: its chart and result can show how your open trade is doing.");
  assert.equal(page("open", { items: [{ ...hidden, raw: { side: "long", mark: {} } }] }).amber, null);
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
  const box = (change, list) => { const body = flowBody((b) => { Object.assign(b, { status: "ENDED", stopped_at: NOW - 3_600_000, until: "2027-02-10" }); change?.(b); }); return flowBox(body, { now: NOW, items: list }); };
  const running = box(null, items);
  assert.deepEqual([running.feed, running.state, running.lines[0].title], [true, "ok", "This list has ended."]);
  assert.match(running.lines[0].text, /^On 12 Jan, 12:37 \(Colombo\)\. No new signals\. Open trades still end by their rules\./);
  assert.match(box((b) => { b.feed.state = "LOST"; b.feed.since = NOW - 60_000; }, items).lines[1].title, /^Live feed lost since /);
  const over = box(null, items.filter((one) => !one.active));
  assert.deepEqual([over.feed, over.lines.length], [false, 1]);
  assert.doesNotMatch(over.lines[0].text, /Open trades/);
  assert.equal(flowBox(flowBody((b) => { b.stopped_at = null; }), { now: NOW, items }).title, "live feed: trades and order book OK");
});

test("each part in its own words: buy and sell mirrored, no and not known, the reason in words, never a code", () => {
  const parts = (more) => { const b = flowBody(() => {}, [flowSignal("p", more)]); return page("p", {}, b).parts.map((one) => `${one.strong} ${one.text}`); };
  const at = (name, state, value, limit, reason = "", known = 1440) => ({ name, state, value, limit, reason, known, needed: 1296 });
  assert.deepEqual(parts({ strategy: "OF1" }), ["Yes. Heavy selling in the minute after the break that did not push the price further: 412 BTC. Heavy means 265 BTC or more."]);
  assert.match(parts({ strategy: "OF1", side: "sell" })[0], /Heavy buying in the minute after the break/);
  assert.deepEqual(parts({ strategy: "OF2", coin: "ETHUSDT", parts: [at("heavy_a", "yes", "1530", "1190"), at("heavy_b", "no", "610", "1190")] }), ["Yes. Heavy selling at the first test: 1,530 ETH. Heavy means 1,190 ETH or more.", "No. Heavy selling at the second test was not there: 610 ETH. Heavy means 1,190 ETH or more."]);
  assert.deepEqual(parts({ strategy: "OF3", parts: [at("heavy", "yes", "301", "244"), at("thin", "no", "41", "30")] }), ["Yes. Heavy buying in the minute of the break: 301 BTC. Heavy means 244 BTC or more.", "No. Thin sell orders in the book, on the side the break runs into, were not there: 41 BTC. Thin means less than 30 BTC."]);
  assert.match(parts({ strategy: "OF3", side: "sell", parts: [at("thin", "unknown", null, null, "FEWER_THAN_1296_KNOWN_MINUTES", 1200)] })[0], /^Not known yet\. Thin buy orders .* are not known\. Too few minutes to compare with are known: 1,200, and 1,296 are needed\.$/);
  assert.equal(parts({ strategy: "OF1", parts: [at("heavy", "no", "0", "0", "LIMIT_IS_ZERO")] })[0].endsWith("was not there: 0 BTC. The limit to compare with is zero."), true);
  for (const reason of ["NO_BOOK", "BOOK_OLDER_THAN_5_SECONDS", "BOOK_NOT_KNOWN", "SIDE_OUTSIDE_THE_KNOWN_RANGE", "CROSSED_BOOK", "BAND_BEYOND_THE_KNOWN_RANGE", "ENDED_FOR_LOST_DATA", "SOMETHING_NEW"]) {
    const text = parts({ strategy: "OF3", parts: [at("thin", "unknown", null, null, reason)] })[0];
    assert.doesNotMatch(text, /[A-Z]{2,}_|undefined|null/);
    assert.equal(/The reason is not known/.test(text), reason === "SOMETHING_NEW");
  }
  // The flag decides the answer, also in a group kept apart; a part that is not named is never guessed.
  const late = flowBody(() => {}, [flowSignal("p", { group: "COULD_NOT_HAVE_TAKEN", flag: "no", parts: [at("heavy", "no", "3", "9")], can_be_seen: false })]);
  assert.equal(card("p", {}, late).pills[0][0], "Order flow: no");
  assert.match(card("p", {}, late).why, /Heavy selling in the minute after the break that did not push the price further was not there\.$/);
  // No code of the answer reaches a card or a page.
  for (const [name] of STATES) assert.doesNotMatch(JSON.stringify([card(name), page(name)]), /heavy_[ab]|[A-Z]{3,}_[A-Z]|\[object|undefined|zone_from/, name);
});

test("why there is no trade: every code in words, a new one is not known", () => {
  for (const reason of ["no price", "missing data", "stop touched", "back beyond the level", "stop too far", "closed day", "after the end", "over the cap", "not priced", "too small", null, "SYNTHETIC new"]) {
    const said = card("n", {}, flowBody(() => {}, [flowSignal("n", { close: { ...open("1"), state: "NOT_TAKEN", reason, about: null }, wide: { ...open("1"), state: "NOT_TAKEN", reason, about: null } })])).notTaken;
    assert.match(said, /^Not taken: .+\. No result\.$/);
    assert.equal(/not known/.test(said), reason === null || reason === "SYNTHETIC new", String(reason));
  }
});

test("the last check is a day as text: it has run when it went through the last whole day", () => {
  const gone = (last_check) => /has not run yet/.test(JSON.stringify(flowBox(flowBody((b) => { b.last_check = last_check; }), { now: NOW, items })));
  assert.deepEqual(["2027-01-11", "2027-01-12", "2027-01-10", null, NOW].map(gone), [false, false, true, true, true]);
  // Before 05:30 in Colombo the last whole day is still the one before.
  assert.doesNotMatch(JSON.stringify(flowBox(flowBody((b) => { b.last_check = "2027-01-10"; }), { now: Date.parse("2027-01-11T23:50:00Z"), items })), /has not run yet/);
  assert.deepEqual([lostDays(null), lostDays([{ day: "2027-01-11", coin: "BTCUSDT", lost_seconds: { trades: 0, book: 0, bids: 0, asks: 0 }, raw_files_lost: false }])], [[], []]);
  const many = flowBody((b) => { b.missing_data = [1, 2, 3, 4, 5, 6].map((n) => ({ day: `2027-01-0${n}`, coin: "ETHUSDT", lost_seconds: { trades: 90, book: 0, bids: 0, asks: 0 }, raw_files_lost: false })); });
  const titles = flowBox(many, { now: NOW, items }).lines.map((one) => one.title);
  assert.deepEqual([titles[0], titles.length, titles.at(-1)], ["Saved data missing: 6 Jan, ETH.", 5, "2 more with saved data missing."]);
});

test("the table of the month: 'too few to say' stands as it is; a difference only with enough trades; stops and views never mixed", () => {
  const few = monthlyTable(body);
  assert.deepEqual(few.tables.map((one) => [one.title, one.rows.length]), [["Close stop", 5], ["Close stop: OF3, its two parts", 4], ["Wide stop", 5], ["Wide stop: OF3, its two parts", 4]]);
  assert.deepEqual(few.tables[0].rows.slice(0, 3), [["OF1 · Failed break", "6 trades", "11 trades", "too few to say", "20, 3 not compared"], ["OF2 · Deep pullback", "6 trades", "11 trades", "too few to say", "20, 3 not compared"], ["OF2, first test alone", "8 trades", "9 trades", "too few to say", ""]]);
  assert.deepEqual(few.tables[1].rows[1], ["heavy trading: yes, thin orders: no", "5 trades"]);
  assert.match(few.line, /^1 Jan to 11 Jan, a part of a month\. Your hours\. .*from 100 trades that can be compared, with at least 40 in each group\.$/);
  assert.equal(monthlyTable(body, "all").tables[0].rows[0][1], "9 trades");
  const figures = (value, trades, winners) => ({ trades, usdt_a_trade_1_5x: value, usdt_a_trade_1x: "9.99", planned_losses_a_trade: "-0.104", winners });
  const enough = flowBody((b) => { b.monthly_table = monthly(); Object.assign(b.monthly_table.rows.find((one) => one.strategy === "OF1" && one.view === "his hours" && one.stop === "close" && one.delay === 120), { word: null, yes: figures("0.35", 60, 25), no: figures("-0.52", 70, 30) }); });
  assert.deepEqual(monthlyTable(enough).tables[0].rows[0].slice(1, 4), ["60 trades; +0.35 USDT a trade; −0.10 times the planned loss; 25 gained", "70 trades; −0.52 USDT a trade; −0.10 times the planned loss; 30 gained", "+0.87 USDT a trade"]);
  // Figures beside a word are never subtracted.
  const word = structuredClone(enough); word.monthly_table.rows.find((one) => one.word === null).word = "too few to say";
  assert.equal(monthlyTable(word).tables[0].rows[0][3], "too few to say");
  assert.equal(monthlyTable(flowBody((b) => { b.monthly_table = null; })), null);
});

test("the rehearsal: numbers only, no side, price or result; before the first check it says so", () => {
  const tables = rehearsalTables(rehearsal);
  assert.deepEqual(tables[0].rows, [["OF1 · Failed break, BTC", "08:30: 2, 14:30: 1"], ["OF3 · Break that holds, ETH", "01:30: 1"]]);
  assert.deepEqual(tables[1].rows, [["OF1: heavy trading after the break", "1", "2", "0"], ["OF3: thin orders ahead of the break", "0", "0", "1"]]);
  assert.deepEqual(tables.at(-1).rows, [["SYNTHETIC: the same", "4"], ["SYNTHETIC: check only", "1"], ["patterns that ended for lost data", "1"]]);
  assert.doesNotMatch(JSON.stringify(tables), /LONG|SHORT|buy|sell|USDT\b|undefined/);
  assert.equal(rehearsalTables({ ...rehearsal, check: null }).length, 2);
  assert.match(JSON.stringify(flowBox(flowBody((b) => { Object.assign(b, { status: "REHEARSAL", signals: [], counts: null, last_check: null, rehearsal: { live_signals: [], parts: [], published_after_ms: { count: 0, middle: null, longest: null, within_30_seconds: 0 }, check: null } }); }), { now: NOW })), /Nothing published yet\. The morning check has not run yet\./);
  assert.deepEqual(rehearsalTables(null), []);
});

test("levels: in the way only up to the target; without an entry they are just nearby", () => {
  const sent = flowBody((b) => { b.signals = b.signals.map((one) => ({ ...one, page: { levels: { values: { prior_day_high: "46000", prior_week_high: "48000", prior_day_low: "45500" }, not_known: {} }, event_risk: null } })); });
  const named = (name) => page(name, {}, sent).levels.rows.map((one) => one.cells.slice(0, 2).map((cell) => cell.text).join(": "));
  assert.deepEqual(["In the way: prior-day high", "Beyond the target: last week's high", "Behind the entry: prior-day low"].every((text) => named("open").includes(text)), true, named("open").join("; "));
  assert.deepEqual(named("not-taken"), ["Nearby: last week's high", "Nearby: prior-day high", "Nearby: prior-day low"]);
});

// ---------- the early review of the branch: SYNTHETIC values in the exact shapes of the API ----------
test("a result in USDT has two decimals, its full text is the tooltip, and its colour follows the exact value", () => {
  assert.deepEqual(["7.98221688", "-1.120977", "0.34", "-0.00400000", "0.004", "0", "-0.00000000"].map((value) => { const { text, tone, title } = usdtResult(value); return [text, tone, title]; }), [
    ["+7.98", "up", "+7.98221688 USDT"], ["−1.12", "down", "−1.120977 USDT"], ["+0.34", "up", undefined], ["0.00", "down", "−0.00400000 USDT"], ["0.00", "up", "+0.004 USDT"], ["0.00", "flat", "0 USDT"], ["0.00", "flat", "0.00000000 USDT"]]);
  const at = (minutes) => NOW - minutes * 60_000;
  const from = flowBody((b) => { b.signals.push(flowSignal("long", { minutes: 1600, close: ended("7.98221699", "target", at(1500), "7.98221688"), wide: ended("-0.0012", "time", at(1400), "-0.0011") }), flowSignal("long-open", { minutes: 200, close: open("-1.120977") })); });
  const [close, wide] = card("long", {}, from).lines;
  assert.deepEqual([close.result, close.full, close.tone, wide.result, wide.full, wide.tone], ["+7.98", "+7.98221688 USDT", "win", "0.00", "−0.0011 USDT", "loss"]);
  assert.deepEqual([card("long-open", {}, from).lines[0].result, card("long-open", {}, from).lines[0].full], ["about −1.12", "about −1.120977 USDT"]);
  // The live figures differ only after the second decimal: nothing is said about them.
  assert.doesNotMatch(said("long", {}, from).join(), /Live before/);
  for (const trade of from.signals.at(-2).trades) if (trade.stop_kind === "wide") trade.about.result_1_5x_usdt = "0.0091234";
  const before = card("long", {}, from).status.at(-1);
  assert.deepEqual([before.text, before.title], ["Live before: about +0.01 (wide stop)", "Live before: about +0.0091234 USDT (wide stop)"]);
  const view = page("long", {}, from);
  assert.deepEqual([view.stops[0].result.value, view.stops[0].result.title, view.stops[1].result.tone], ["+7.98 USDT", "+7.98221688 USDT", "loss"]);
  assert.match(view.faster.rows[0].cells[1].text, /^\+7\.98, target/);
  assert.equal(view.faster.rows[0].cells[1].title, "+7.98221688 USDT");
  const month = flowBody((b) => { Object.assign(b.monthly_table.rows.find((one) => one.view === "his hours" && one.delay === 120), { word: null, yes: { trades: 60, usdt_a_trade_1_5x: "0.35123456" }, no: { trades: 70, usdt_a_trade_1_5x: "-0.52" } }); });
  assert.deepEqual(monthlyTable(month).tables[0].rows[0].slice(1, 4), [{ text: "60 trades; +0.35 USDT a trade", title: "60 trades; +0.35123456 USDT a trade" }, "70 trades; −0.52 USDT a trade", { text: "+0.87 USDT a trade", title: "+0.87123456 USDT a trade" }]);
});

test("`from` and `until` are days as text: the start is said, and the end when no stop time is sent", () => {
  const line = (more) => flowBox(flowBody((b) => { Object.assign(b, more); }), { now: NOW, items: [] }).lines[0].text;
  assert.equal(line({ status: "WAITING_FOR_THE_START", from: "2027-02-10" }), "It starts on 10 Feb, 05:30 (Colombo).");
  assert.equal(line({ status: "WAITING_FOR_THE_START", from: null }), "Its start is not known yet.");
  assert.match(line({ status: "ENDED", stopped_at: null, until: "2027-01-12" }), /^On 12 Jan, 05:30 \(Colombo\)\. /);
  assert.match(line({ status: "ENDED", stopped_at: NOW, until: "2027-02-10" }), /^On 12 Jan, 13:37 \(Colombo\)\. /);
  assert.match(flowEmpty(flowBody(), [], "mine", NOW).text, /^The list runs since 1 Jan, 05:30\. /);
});

test("what the program waits for stands alone, with nothing added", () => {
  const box = (waiting_for, status = "RUNNING") => flowBox(flowBody((b) => { b.status = status; b.feed.waiting_for = waiting_for; }), { now: NOW, items }).lines.filter((one) => /waiting:|started/i.test(one.title)).map((one) => `${one.title} ${one.text}`);
  assert.deepEqual(["the owner's recorded start", "SYNTHETIC: a request failed.", null, ""].map((one) => box(one)), [["The program is waiting: the owner's recorded start."], ["The program is waiting: SYNTHETIC: a request failed."], [], []]);
  assert.deepEqual(box("the owner's recorded start", "WAITING_FOR_THE_START"), ["The program is waiting: the owner's recorded start."]);
});

test("lost data: signals are missing for good only when trades or raw files were lost", () => {
  const lost = (more, raw_files_lost = false) => [{ day: "2027-01-11", coin: "BTCUSDT", lost_seconds: { trades: 0, book: 0, bids: 0, asks: 0, ...more }, raw_files_lost }];
  const GOOD = /Not a quiet time\. Signals of these hours are missing for good\.$/;
  const BOOK = /In that time the order flow can be not known, and a paper trade cannot be priced\.$/;
  for (const [missing, words, title] of [[lost({ trades: 60 }), GOOD, "Nothing is shown here."], [lost({}, true), GOOD, "Nothing is shown here."], [lost({ trades: 60, book: 60 }), GOOD, "Nothing is shown here."],
    [lost({ book: 60 }), BOOK, "No signal yet."], [lost({ bids: 60 }), BOOK, "No signal yet."], [lost({ asks: 60 }), BOOK, "No signal yet."]]) {
    const [{ text }] = lostDays(missing);
    assert.match(text, words);
    assert.doesNotMatch(text, words === GOOD ? BOOK : GOOD);
    assert.equal(flowEmpty(flowBody((b) => { b.missing_data = missing; }), [], "mine", NOW).title, title);
  }
});

test("the table of the month: the reasons not compared are added up, and the last day is the one before `until`", () => {
  const table = (change) => { const from = flowBody((b) => change(b.monthly_table)); return monthlyTable(from); };
  const signals = (not_compared) => table((month) => { for (const one of month.rows) one.not_compared = not_compared; }).tables[0].rows[0][4];
  assert.deepEqual([signals({ "SYNTHETIC a": 1, "SYNTHETIC b": 4 }), signals({}), signals(null)], ["20, 5 not compared", "20", "20"]);
  const days = (from, until, part_month = false) => table((month) => Object.assign(month, { from, until, part_month })).line.split(".")[0];
  assert.deepEqual([days(1802217600000, 1803859200000, true), days(1802217600000, 1802304000000), days(null, 1803859200000)], ["10 Feb to 28 Feb, a part of a month", "10 Feb", "Your hours"]);
});

// ---------- the five additions of 31 December 2026: every value SYNTHETIC ----------
const local = (text) => Date.parse(`${text}:00+05:30`);
const repair = (more = {}) => ({ coin: "BTCUSDT", since: local("2027-01-11T13:20"), until: local("2027-01-11T13:34"), signals: ["SYNTHETIC-open"], last_look_at: null, reason: null, ...more });
const waits = (repairs_waiting, more = {}) => flowBox(flowBody((b) => { b.repairs_waiting = repairs_waiting; b.signals.find((one) => one.id === "SYNTHETIC-open").times.pattern_complete = local("2027-01-11T13:05"); }), { now: NOW, items, own: true, ...more });
const boxes = (...args) => waits(...args).lines.find((one) => one.repairs);

test("waiting for a repair: the time, the trades that were open, and what the last look found", () => {
  const [one] = boxes([repair()]).repairs;
  assert.deepEqual(one, { title: "Waiting for a repair: BTC, 11 Jan, 13:20 to 13:34.", text: "A trade was open then: OF1 BTC buy, 11 Jan, 13:05. The order-flow accounts that held it stand still until this time is repaired.", look: "Not looked yet. The next morning check does it.", needsYou: false });
  const title = (more) => boxes([repair(more)]).repairs[0].title;
  assert.equal(title({ coin: "ETHUSDT", since: local("2027-01-10T23:50"), until: local("2027-01-11T00:12") }), "Waiting for a repair: ETH, 10 Jan, 23:50 to 11 Jan, 00:12.");
  assert.equal(title({ until: local("2027-01-11T13:20") + 40_000 }), "Waiting for a repair: BTC, 11 Jan, 13:20.");
  const text = (signals) => boxes([repair({ signals })]).repairs[0].text;
  assert.match(text(["SYNTHETIC-open", "SYNTHETIC-gone"]), /^2 trades were open then: OF1 BTC buy, 11 Jan, 13:05, and 1 that is not in this list\. The order-flow accounts that held them stand still/);
  assert.match(text(["SYNTHETIC-gone"]), /^A trade was open then: 1 that is not in this list\. The order-flow accounts that held it /);
  assert.match(text(["SYNTHETIC-open", "SYNTHETIC-same"]), /^2 trades were open then: OF1 BTC buy, 11 Jan, 13:05; OF2 ETH buy, 12 Jan, 08:07\. /);
  const at = local("2027-01-12T07:44");
  const FILE = "SYNTHETIC-BTCUSDT-aggTrades-2027-01-11.zip";
  for (const [reason, words, needsYou = false] of [[`${FILE} is not published yet`, "the exchange has not published its file yet."], [`${FILE} does not pass its checksum`, "the exchange’s file was damaged. It is tried again."], [`${FILE} does not pass its format check: line 3`, "the exchange’s file was damaged. It is tried again."],
    [`the exchange could not be asked: ${FILE}`, "the exchange could not be reached. It is tried again."], [`RAW_FILES_GONE: ${FILE}`, "the recorder’s own files of these days are not on this computer. Restore them from the backup.", true], [`SYNTHETIC new reason ${FILE}`, "the repair could not be tried yet."]]) {
    const view = boxes([repair({ last_look_at: at, reason })]);
    assert.deepEqual([view.repairs[0].look, view.repairs[0].needsYou], [`Last look 12 Jan, 07:44: ${words}`, needsYou]);
    assert.doesNotMatch(JSON.stringify(view), /SYNTHETIC|\.zip|RAW_FILES|failed|impossible/);
  }
  for (const more of [{ last_look_at: at }, { reason: `RAW_FILES_GONE: ${FILE}` }]) assert.deepEqual([boxes([repair(more)]).repairs[0].look, boxes([repair(more)]).repairs[0].needsYou], ["Not looked yet. The next morning check does it.", false]);
});

test("repairs stand only in the list Order flow: newest first, three and the button; [] and null say nothing, an absent key says so", () => {
  const four = [1, 2, 3, 4].map((n) => repair({ since: local(`2027-01-0${n}T10:00`), until: local(`2027-01-0${n}T10:05`) }));
  const days = (view) => view.repairs.map((one) => /(\d) Jan/.exec(one.title)[1]);
  assert.deepEqual([days(boxes(four)), boxes(four).more], [["4", "3", "2"], 1]);
  assert.deepEqual([days(boxes(four, { allRepairs: true })), boxes(four, { allRepairs: true }).more], [["4", "3", "2", "1"], 0]);
  assert.equal(boxes(four, { own: false }), undefined);
  assert.deepEqual([waits([]).lines, waits(null).lines], [[], []]);
  assert.deepEqual(waits(undefined).lines.map((one) => [one.text, one.tone]), [["Repairs: not sent yet.", "plain"]]);
  assert.deepEqual(waits(undefined, { own: false }).lines, []);
});

test("payment times that are not certain: one grey line under the missing data", () => {
  const at = (day, coin) => ({ day, coin });
  assert.equal(paymentsText([at("2027-01-10", "ETHUSDT")]), "Funding payment times not certain: ETH, 10 Jan. One payment can be missing from the results of that day.");
  assert.equal(paymentsText([at("2027-01-08", "BTCUSDT"), at("2027-01-10", "ETHUSDT")]), "Funding payment times not certain: ETH, 10 Jan; BTC, 8 Jan. A payment can be missing from the results of those days.");
  assert.match(paymentsText([1, 2, 3, 4, 5, 6, 7].map((n) => at(`2027-01-0${n}`, "BTCUSDT"))), /: BTC, 7 Jan; BTC, 6 Jan; BTC, 5 Jan and 4 more\. A payment/);
  assert.deepEqual([paymentsText([]), paymentsText(null), paymentsText(undefined)], ["", "", "Funding payment times: not sent yet."]);
  const missing = [{ day: "2027-01-11", coin: "BTCUSDT", lost_seconds: { trades: 60 }, raw_files_lost: false }];
  const view = flowBox(flowBody((b) => { Object.assign(b, { missing_data: missing, payment_interval_not_certain: [at("2027-01-10", "ETHUSDT")], repairs_waiting: [repair()] }); }), { now: NOW, items, own: true });
  assert.deepEqual(view.lines.map((one) => (one.repairs ? "repairs" : `${one.tone}: ${(one.title || one.text).slice(0, 15)}`)), ["warn: Saved data miss", "plain: Funding payment", "repairs"]);
});

test("4h candles from the exchange: a row on the page of OF2 only, and words only when one of the 42 is named", () => {
  const start = local("2027-01-10T09:30");
  const sent = (among_the_42, in_the_averages, live_had_them = "yes") => ({ among_the_42, in_the_averages, live_had_them });
  const rowOf = (value) => { const from = flowBody((b) => { b.signals.find((one) => one.id === "SYNTHETIC-same").replacement_candles = value; }); const { times } = page("same", {}, from); return [times.rows.at(-1).name, times.rows.at(-1).value.text, times.lines[0]?.text]; };
  for (const [value, words] of [[null, "not checked yet"], [undefined, "not sent yet"], [sent([], 0), "none"], [sent([], 3), "none of its 42 · 3 in its averages"], [sent([], null), "none of its 42 · averages not known"], [sent(null, 3), "not known"], [sent(null, null), "not known"]]) assert.deepEqual(rowOf(value), ["4h candles from the exchange", words, undefined]);
  assert.deepEqual(rowOf(sent([start], 3)).slice(1), ["1 of its 42 · 3 in its averages", "OF2 looks back at 42 candles of 4 hours. Our own data had a gap in this one, so the exchange’s public candle was used: 10 Jan, 09:30 to 13:30. The live program had it before the signal."]);
  assert.equal(rowOf(sent([start], null))[1], "1 of its 42 · averages not known");
  const live = (word, starts = [start]) => candlesFrom(sent(starts, 3, word)).text.split(". ").at(-1);
  assert.equal(live("no"), "The live program did not have it at the signal, so this signal could not have been shown live.");
  for (const word of ["not known", null, "SYNTHETIC"]) assert.equal(live(word), "It is not known if the live program had it before the signal.");
  const H4 = 4 * 3_600_000;
  const five = [0, 1, 2, 3, 4].map((n) => start + n * H4);
  assert.match(candlesFrom(sent(five, 3)).text, /Our own data had gaps in 5 of them, so the exchange’s public candles were used: 11 Jan, 01:30 to 05:30; 10 Jan, 21:30 to 11 Jan, 01:30; 10 Jan, 17:30 to 21:30 and 2 more\. The live program had them before the signal\.$/);
  assert.match(live("no", five), /did not have all of them at the signal/);
  assert.match(live("not known", five), /had them before the signal/);
  for (const name of ["open", "changed"]) for (const value of [undefined, null, sent([start], 3)]) { const from = flowBody((b) => { for (const one of b.signals) one.replacement_candles = value; }); assert.doesNotMatch(JSON.stringify(page(name, {}, from)), /4h candles from|public candle/, name); }
});

test("the mark of a replaced candle has its own words, and moves and counts nothing", () => {
  const change = (b) => { b.signals.find((one) => one.id === "SYNTHETIC-final").marks = ["changed by the check", "used a replacement 4h candle"]; };
  const from = flowBody(change);
  const [plain, marked] = [card("final"), card("final", {}, from)];
  assert.deepEqual(marked.marks, ["changed by the check", "4h candle from the exchange"]);
  assert.deepEqual({ ...marked, marks: [] }, { ...plain, marks: [] });
  assert.doesNotMatch(JSON.stringify([marked, page("final", {}, from)]), /used a replacement/);
  assert.equal(item("final", flowItems(from)).result, "LOSS");
});

test("the last table says so only when the API does; days with payment times not certain are counted", () => {
  const month = (more) => { const { last, payments } = monthlyTable(flowBody((b) => { Object.assign(b.monthly_table, more); })); return [last, payments]; };
  assert.deepEqual([month({ final: true }), month({ final: false }), month({ final: undefined })], [[true, ""], [false, ""], [false, ""]]);
  const KEY = "days_with_payment_interval_not_certain";
  assert.deepEqual([2, 1, 0, null, undefined].map((days) => month({ [KEY]: days })[1]), ["Funding payment times were not certain on 2 days of this table.", "Funding payment times were not certain on 1 day of this table.", "", "", "Funding payment times: not sent yet."]);
});

// ---------- "No signals possible": every value SYNTHETIC ----------
const START = local("2027-01-01T05:30");
const gap = (coin, until, since = START) => ({ coin, since, until: until === null ? null : local(until) });
const ruled = (order_rules_not_known, more = {}) => { const { own = true, ...rest } = more; return flowBox(flowBody((b) => { Object.assign(b, { order_rules_not_known, last_check: "2027-01-01", ...rest }); }), { now: NOW, items, own }); };
const titles = (sent) => ruled(sent).lines.find((one) => one.rules)?.rules.map((one) => one.title);

test("no signals possible: every form of the times, BTC before ETH, still so before ended", () => {
  for (const [sent, expected] of [
    [[gap("BTCUSDT", "2027-01-01T08:14")], ["No signals possible: BTC, 1 Jan, 05:30 to 08:14."]],
    [[gap("BTCUSDT", "2027-01-02T00:20")], ["No signals possible: BTC, 1 Jan, 05:30 to 2 Jan, 00:20."]],
    [[gap("ETHUSDT", "2027-01-01T08:14"), gap("BTCUSDT", "2027-01-01T08:14")], ["No signals possible: BTC and ETH, 1 Jan, 05:30 to 08:14."]],
    [[gap("ETHUSDT", "2027-01-01T09:02"), gap("BTCUSDT", "2027-01-01T08:14")], ["No signals possible: BTC, 1 Jan, 05:30 to 08:14; ETH, 1 Jan, 05:30 to 09:02."]],
    [[gap("ETHUSDT", null), gap("BTCUSDT", null)], ["No signals possible: BTC and ETH, since 1 Jan, 05:30."]],
    [[gap("BTCUSDT", "2027-01-01T08:14"), gap("ETHUSDT", null)], ["No signals possible: ETH, since 1 Jan, 05:30.", "No signals possible: BTC, 1 Jan, 05:30 to 08:14."]],
  ]) assert.deepEqual(titles(sent), expected);
  // Up to the full minute: also over an hour, and for coins that end in the same minute.
  const at = (coin, ms) => ({ coin, since: START, until: local("2027-01-01T08:13") + ms });
  assert.deepEqual(titles([at("BTCUSDT", 1), at("ETHUSDT", 59_000)]), ["No signals possible: BTC and ETH, 1 Jan, 05:30 to 08:14."]);
  assert.deepEqual(titles([at("BTCUSDT", 0)]), ["No signals possible: BTC, 1 Jan, 05:30 to 08:13."]);
  const [still, ended] = ruled([gap("BTCUSDT", "2027-01-01T08:14"), gap("ETHUSDT", null)]).lines.find((one) => one.rules).rules;
  assert.deepEqual([still.text, still.look], ["The exchange’s rules for orders, such as the smallest price step, are not known. No signal can be formed until they are. It is not a quiet time, and missed signals are not added later.", "As of the last morning check, for 1 Jan."]);
  assert.deepEqual([ended.text, ended.look], ["The exchange’s rules for orders, such as the smallest price step, were not known. No signal could be formed then. It was not a quiet time, and missed signals are not added later.", null]);
});

test("no signals possible: its place, only in its own list; [] and null say nothing, an absent key says so", () => {
  const more = { last_check: "2027-01-11", missing_data: [{ day: "2027-01-11", coin: "BTCUSDT", lost_seconds: { trades: 60 }, raw_files_lost: false }], payment_interval_not_certain: [{ day: "2027-01-10", coin: "ETHUSDT" }], repairs_waiting: [repair()] };
  const order = (sent, extra) => ruled(sent, { ...more, ...extra }).lines.map((one) => (one.rules ? "rules" : one.repairs ? "repairs" : (one.title || one.text).split(":")[0]));
  const sent = [gap("BTCUSDT", "2027-01-01T08:14")];
  assert.deepEqual(order(sent), ["Saved data missing", "rules", "Funding payment times not certain", "repairs"]);
  for (const none of [[], null]) assert.deepEqual(order(none), ["Saved data missing", "Funding payment times not certain", "repairs"]);
  assert.deepEqual(order(undefined), ["Saved data missing", "Order rules", "Funding payment times not certain", "repairs"]);
  assert.deepEqual(ruled(undefined, { last_check: "2027-01-11" }).lines.map((one) => [one.text, one.tone]), [["Order rules: not sent yet.", "plain"]]);
  for (const value of [sent, undefined]) assert.deepEqual(order(value, { own: false }), ["Saved data missing", "Funding payment times not certain"]);
});

test("'No signal yet.' never while no coin has its rules, and without a word on price patterns when some time had none", () => {
  const empty = (sent, list = [], hours = "mine") => flowEmpty(flowBody((b) => { b.order_rules_not_known = sent; }), list, hours, NOW);
  assert.deepEqual(empty([gap("BTCUSDT", null), gap("ETHUSDT", null)]), { title: "Nothing is shown here.", text: "The list runs since 1 Jan, 05:30. This is not the same as nothing happened: the exchange’s rules for orders are not known yet." });
  for (const sent of [[gap("BTCUSDT", null)], [gap("BTCUSDT", null), gap("ETHUSDT", "2027-01-01T08:14")], [gap("BTCUSDT", "2027-01-01T08:14"), gap("ETHUSDT", "2027-01-01T08:14")]]) for (const hours of ["mine", "all"]) assert.deepEqual(empty(sent, [], hours), { title: "No signal yet.", text: "The list runs since 1 Jan, 05:30." });
  assert.equal(empty([gap("BTCUSDT", "2027-01-01T08:14")], items.filter((one) => !one.inHours)).text, `The list runs since 1 Jan, 05:30. ${items.filter((one) => !one.inHours).length} outside your hours.`);
  for (const sent of [[], null, undefined]) assert.match(empty(sent).text, /No price pattern in your hours so far\.$/);
});
