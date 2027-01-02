// #516 order-flow cards and pages in the browser. Every answer and candle is SYNTHETIC and routed; no network.
import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { quietAutoRefresh } from "./browser-defaults.mjs";
import { note } from "./paper-record-fixture.mjs";
import { AUTHORITY, K, NOW } from "./signal-lists-fixture.mjs";
import { futuresBody, paperPages, practicePages, vtPages } from "./signal-pages-fixture.mjs";
import { flowBody, keyOf, priceMoved, STATES, withPage, rehearsal } from "./order-flow-fixture.mjs";
import { createSnapshot } from "./spot-fixture.mjs";

const { chromium } = createRequire(new URL("../../apps/web/package.json", import.meta.url))("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";
const SHOTS = process.env.ORDER_FLOW_SHOTS; // a folder: pictures are written there
let server;
let origin;
let browser;
test.before(async () => {
  if (SHOTS) await mkdir(SHOTS, { recursive: true });
  server = createServer(async (request, response) => {
    try {
      const raw = new URL(request.url, "http://localhost").pathname;
      const path = resolve(root, `.${raw === "/" ? "/index.html" : raw}`);
      const body = await readFile(path);
      response.writeHead(200, { "Content-Type": { ".html": "text/html", ".mjs": "application/javascript", ".css": "text/css" }[extname(path)] ?? "application/octet-stream" });
      response.end(body);
    } catch { response.writeHead(404); response.end(); }
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  origin = `http://127.0.0.1:${server.address().port}`;
  browser = quietAutoRefresh(await chromium.launch({ headless: true }));
});
test.after(async () => { await browser?.close(); server?.close(); });

// The feed's as_of follows the page's clock, unless api.still is set.
async function openPanel({ flow = flowBody(), flowStatus = 200, width = 1440, list = "flow", show = "ALL", hours = "all", seen = null, paper = paperPages() } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 1000 } });
  page.setDefaultTimeout(15_000);
  const api = { flow, flowStatus, seen, still: false, reads: 0, posts: [], futures: true, wait: null };
  const errors = [];
  await page.clock.install({ time: NOW });
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript((settings) => {
    localStorage.setItem("spot-research.desk-market.v1", "futures");
    localStorage.setItem("spot-research.practice-signals.v1", settings);
  }, JSON.stringify({ filter: { show, list } }));
  await page.route(/^https?:\/\/(?!127\.0\.0\.1)/, (route) => route.abort());
  await page.routeWebSocket(/.*/, () => {});
  await page.route(`${API}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const headers = { "access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*" };
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers, body: JSON.stringify(body) });
    const at = url.pathname.replace("/api/research/", "");
    if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    if (request.method() === "POST") { api.posts.push([at, request.postDataJSON()]); return json(...api.seen(request.postDataJSON())); }
    if (at === "order-flow-paper") {
      api.reads += 1;
      if (api.flowStatus !== 200) return json({ code: "SYNTHETIC" }, api.flowStatus);
      const body = structuredClone(api.flow);
      if (!api.still) body.feed.as_of = await page.evaluate(() => Date.now());
      return json(body);
    }
    if (at === "readiness") return json({ served_intervals: { spot: ["15m", "1h", "4h", "1d"] } });
    if (at === "hand-paper-record/desk") return json(paper);
    if (at === "vt-ema-paper-record") return json(vtPages());
    if (at === "practice-signals/watching") return json({ authority: AUTHORITY, label: "SYNTHETIC", note: "", as_of: "2027-01-12T08:00:00Z", stale: false, unavailable: {}, items: [] });
    if (at === "practice-signals/track-record") return json({ authority: AUTHORITY, by_setup: [], by_stars: [], notes: [] });
    if (at === "practice-signals") return json(practicePages());
    const coin = /futures\/([A-Z]+USDT)$/.exec(url.pathname)?.[1];
    if (coin) await api.wait;
    if (coin && api.futures) return json(futuresBody(coin, url.searchParams.get("interval"), { count: 1000 }));
    if (url.pathname.endsWith("/symbols")) return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: [{ instrument_id: "BTC-USDT-SPOT", symbol: "BTCUSDT", venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" }] });
    if (url.pathname.endsWith("/candles")) return json(createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: url.searchParams.get("timeframe"), count: 60 }));
    return json({ code: "SYNTHETIC_NOT_FOUND" }, 404);
  });
  await page.goto(`${origin}/#charts`);
  await page.locator("#practice-signals .ps-grid").waitFor({ state: "attached" });
  await page.locator("#of-tab-practice").click();
  await page.waitForFunction(() => { const box = document.querySelector("[data-flow=box]"); return box && !/being read/.test(box.textContent) && !/being read/.test(document.querySelector("[data-control=practice-count]")?.textContent ?? ""); });
  if (hours === "all" && await page.locator('[data-focus="flow-hours|all"]').count()) await page.locator('[data-focus="flow-hours|all"]').click();
  return { page, api, errors };
}
const cardOf = (page, name) => page.locator(`.ps-card[data-signal-id="${keyOf(name)}"]`);
const box = (page) => page.locator("[data-flow=box]");
async function open(page, name) {
  await cardOf(page, name).click();
  await page.locator(".ps-side-col [data-part=times]").waitFor();
  await page.waitForFunction(() => document.querySelector(".ps-detail [data-part=chart] svg"));
}
const back = (page) => page.locator("[data-control=practice-back]").click();
// The next read, five seconds later.
async function next(page, api, change) {
  change?.();
  const before = api.reads;
  await page.clock.runFor(5_100);
  await assert.doesNotReject(async () => { for (let i = 0; i < 100 && api.reads === before; i += 1) await new Promise((done) => { setTimeout(done, 20); }); assert.ok(api.reads > before); });
  await page.evaluate(() => new Promise((done) => { requestAnimationFrame(() => done()); })).catch(() => {});
}
const shot = async (page, name, selector = ".ps-grid") => { if (SHOTS) await page.locator(selector).first().screenshot({ path: `${SHOTS}/${name}.png`, style: "header,.desk-header{visibility:hidden}" }); };
const sideways = (page) => page.evaluate(() => { const node = document.querySelector("#practice-signals"); return [node.scrollWidth <= node.clientWidth, document.documentElement.scrollWidth <= innerWidth,
  [...node.querySelectorAll(".ps-card, .ps-flow, .ps-flow-lines, .ps-flow-box, .ps-flow-stop, .ps-page-box, .ps-detail, .ps-side-col, .ps-cards, svg.ps-minichart")].filter((one) => { const edge = one.getBoundingClientRect(); return edge.right > innerWidth + 1 || (one.scrollWidth > one.clientWidth + 1 && one.tagName !== "svg"); }).map((one) => one.className.baseVal ?? one.className)]; });
const PARTS = ["chart", "trade", "levels", "volume", "answer", "checks", "size", "times", "others"];

for (const width of [1920, 1440, 390]) {
  test(`${width} px: every state has one card and one page, and nothing moves sideways`, async () => {
    const { page, errors } = await openPanel({ width, flow: flowBody((b) => { b.signals = b.signals.map(withPage); }) });
    try {
      await page.locator("[data-focus=flow-price-only]").click();
      assert.equal(await page.locator(".ps-flow").count(), STATES.length);
      assert.deepEqual(await sideways(page), [true, true, []]);
      await shot(page, `${width}-list`);
      for (const [name] of STATES) {
        assert.equal(await cardOf(page, name).count(), 1, name);
        await open(page, name);
        assert.deepEqual(await page.$$eval("#practice-signals :is(.ps-detail, .ps-side-col) [data-part]", (nodes) => nodes.map((node) => node.dataset.part)), PARTS, name);
        assert.deepEqual(await sideways(page), [true, true, []], name);
        if (["open", "one-ended", "changed", "same", "not-taken", "wide-refused", "not-known"].includes(name)) await shot(page, `${width}-page-${name}`);
        await back(page);
      }
      // No order button and no Follow, Paper only or Skip; the tables of the month, for each stop its own.
      assert.equal(await page.locator("#practice-signals button:not(.ps-card)", { hasText: /order|buy|sell|follow|skip|paper only/i }).count(), 0);
      assert.equal(await page.locator("[data-control=flow-monthly] table").count(), 4);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  });
}

test("four groups in their order, each with its own number; price only is closed until Show; the hours switch", async () => {
  const { page } = await openPanel({ hours: "mine" });
  try {
    const groups = () => page.$$eval(".ps-flow-group", (nodes) => nodes.map((node) => node.querySelector("h4").textContent));
    assert.deepEqual(await groups(), ["With order flow (13)", "Order flow not known yet (1)", "You could not have taken these (2)", "Price pattern only, for comparison (1)"]);
    assert.equal(await cardOf(page, "price-only").count(), 0);
    assert.equal(await cardOf(page, "same").count(), 0);
    assert.match(await box(page).textContent(), /Signals from 08:30 to 22:30\. 2 more outside your hours\./);
    await page.locator("[data-focus=flow-price-only]").click();
    assert.equal(await cardOf(page, "price-only").count(), 1);
    await page.locator('[data-focus="flow-hours|all"]').click();
    assert.equal((await groups())[0], "With order flow (15)");
    assert.match(await cardOf(page, "same").textContent(), /outside your hours/);
    const times = await page.$$eval('.ps-flow[data-flow-group="WITH_ORDER_FLOW"] .ps-card', (nodes) => nodes.map((node) => node.dataset.signalId.replace("flow:SYNTHETIC-", "")));
    assert.deepEqual(times.slice(0, 3), ["waiting", "open", "back"]);
  } finally { await page.close(); }
});

test("among all lists only the first group stands by its time; the rest is one line; other lists stay as they are", async () => {
  const { page } = await openPanel({ list: "", show: "ALL" });
  try {
    assert.equal(await page.locator(".ps-flow").count(), 15);
    for (const name of ["not-known", "late", "found", "price-only"]) assert.equal(await cardOf(page, name).count(), 0, name);
    assert.match(await page.locator("[data-control=practice-count]").textContent(), /practice \(v2 6, gold 2\) · \d+ paper record · \d+ VT-EMA · 15 order flow$/);
    assert.match(await page.locator("[data-control=flow-apart]").textContent(), /^Order flow: 1 not known yet · 2 published late or found by the check · 1 price pattern only/);
    // No paper card names an order-flow signal.
    assert.doesNotMatch(await page.locator(`.ps-card[data-signal-id="${K.btc}"]`).textContent(), /OF\d/);
    assert.match(await cardOf(page, "open").textContent(), /Other lists: .*R2 LONG, with this one/);
    await shot(page, "1440-all-lists");
    await page.locator("[data-control=flow-open-list]").click();
    assert.equal(await page.locator(".ps-flow-group").count(), 4);
  } finally { await page.close(); }
});

test("a price move changes only the order-flow figures: paper cards, their counts and the amber lines stay", async () => {
  const { page, api, errors } = await openPanel({ list: "" });
  try {
    const rest = () => page.evaluate(() => [[...document.querySelectorAll("#practice-signals .ps-card:not(.ps-flow *)")].map((one) => one.outerHTML), document.querySelector("[data-control=practice-count]").textContent, [...document.querySelectorAll("[data-control=flow-mark-needed]")].map((one) => one.textContent)]);
    const before = await rest();
    assert.ok(before[0].length > 5);
    assert.deepEqual(before[2], ["Your mark is needed for BTC in the Paper record. Save it before you look at BTC here."]);
    const node = await cardOf(page, "final").elementHandle(); // a card that says nothing new is not drawn again
    await next(page, api, () => { api.flow = priceMoved(api.flow, "-3.21", 0.05); });
    await cardOf(page, "open").getByText("about −3.21").first().waitFor();
    assert.deepEqual(await rest(), before);
    assert.equal(await node.evaluate((one) => one.isConnected), true);
    // The amber line on the page of this coin, whatever the price did.
    await open(page, "open");
    const amber = "Your mark is needed for BTC in the Paper record. Save it before you read this BTC page: its chart and result can show how your open trade is doing.";
    assert.equal(await page.locator("[data-control=page-amber]").textContent(), amber);
    await next(page, api, () => { api.flow = priceMoved(api.flow, "4.56", 0.9); });
    await page.locator(".ps-flow-stop").getByText("about +4.56 USDT").first().waitFor();
    assert.equal(await page.locator("[data-control=page-amber]").textContent(), amber);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("the feed lost and back: open trades stand still, a stopped answer counts as lost after 15 seconds", async () => {
  const { page, api } = await openPanel();
  try {
    assert.match(await box(page).textContent(), /live feed: trades and order book OK/);
    await next(page, api, () => { api.flow.feed.state = "LOST"; api.flow.feed.since = NOW; });
    await cardOf(page, "open").getByText("stands still").first().waitFor();
    assert.match(await box(page).textContent(), /Live feed lost since 13:37\..*No signal is not the same as nothing happened/);
    await shot(page, "1440-feed-lost");
    await next(page, api, () => { api.flow.feed.state = "OK"; api.flow.feed.since = null; });
    await page.waitForFunction(() => /trades and order book OK/.test(document.querySelector("[data-flow=box]").textContent));
    assert.equal(await cardOf(page, "open").getByText("stands still").count(), 0);
    // The program's answer no longer moves on.
    api.flow.feed.as_of = await page.evaluate(() => Date.now());
    api.still = true;
    await next(page, api);
    assert.match(await box(page).textContent(), /order book OK/);
    await next(page, api); await next(page, api); await next(page, api);
    await cardOf(page, "open").getByText("stands still").first().waitFor();
    // The API does not answer at all: the last answer stays, as lost.
    await next(page, api, () => { api.flowStatus = 500; });
    assert.match(await box(page).textContent(), /live feed lost/);
    assert.equal(await cardOf(page, "final").count(), 1);
  } finally { await page.close(); }
});

test("Seen: one tap saves once; a failure is said and the button stays; no late signal has it", async () => {
  const { page, api } = await openPanel({ seen: () => [{ code: "NOT_SAVED", detail: "SYNTHETIC: it could not be written." }, 503] });
  try {
    const row = page.locator(".ps-flow", { has: cardOf(page, "open") });
    await row.locator("[data-action=flow-seen]").click();
    await row.getByText("Not saved. SYNTHETIC: it could not be written.").waitFor();
    assert.equal(await row.locator("[data-action=flow-seen]").isEnabled(), true);
    api.seen = () => [{ seen_at: NOW + 1_000 }, 201];
    await row.locator("[data-action=flow-seen]").click();
    await row.getByText("Seen 13:37:01").waitFor();
    assert.equal(await row.locator("[data-action=flow-seen]").count(), 0);
    assert.deepEqual(api.posts, [["order-flow-paper/seen", { signal_id: "SYNTHETIC-open" }], ["order-flow-paper/seen", { signal_id: "SYNTHETIC-open" }]]);
    for (const name of ["late", "found", "final"]) assert.equal(await page.locator(".ps-flow", { has: cardOf(page, name) }).locator("[data-action=flow-seen]").count(), 0, name);
    await open(page, "open");
    assert.match(await page.locator("[data-part=answer]").textContent(), /Seen 13:37:01/);
  } finally { await page.close(); }
});

test("not started yet, rehearsal, and an empty list while the feed is lost", async () => {
  const { page, api, errors } = await openPanel({ flowStatus: 404, list: "", hours: "mine" });
  try {
    assert.equal(await box(page).textContent(), "Order flow: not started yet");
    assert.doesNotMatch(await page.locator("[data-control=practice-count]").textContent(), /order flow/);
    assert.ok(await page.locator("#practice-signals .ps-card").count() > 5);
    const asked = api.reads;
    await page.clock.runFor(30_000);
    assert.equal(api.reads, asked); // asked again only once a minute
    api.flowStatus = 200;
    api.flow = flowBody((b) => { b.status = "REHEARSAL"; b.counts = null; b.rehearsal = rehearsal; }, []);
    await page.clock.runFor(36_000);
    await box(page).getByText("Published: 4, 3 of them within 30 seconds").waitFor();
    assert.equal(await page.locator(".ps-flow").count(), 0);
    await page.locator("select[data-filter=list]").selectOption("flow");
    assert.equal(await page.locator("[data-control=flow-rehearsal] table").count(), 6);
    assert.deepEqual(await sideways(page), [true, true, []]);
    await shot(page, "1440-rehearsal");
    await next(page, api, () => { api.flow = flowBody((b) => { b.feed.state = "LOST"; b.feed.since = NOW; }, []); });
    assert.match(await page.locator("[data-state=empty]").textContent(), /^Nothing is shown here\..*This is not the same as nothing happened: the live feed is lost\./);
    assert.doesNotMatch(await page.locator(".ps-list").textContent(), /No signal yet|No signal matches/);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("Show on chart: both stops and targets with a bar that names the signal", async () => {
  const { page, errors } = await openPanel();
  try {
    await page.locator(`.ps-cards .ps-show-chart[data-show-chart="${keyOf("open")}"]`).click();
    await page.locator("#paper-chart-bar").waitFor();
    assert.equal(await page.locator("#paper-chart-bar").textContent(), "OF1: LONG since 12 Jan, 09:38 (Colombo), open for 3 hoursYellow frame: the 15-minute candle in which the signal came, 12 Jan, 09:36 (Colombo). Dotted lines: the wide stop and its target.Remove from chart ×");
    assert.deepEqual(await page.$$eval(".paper-plan-label", (nodes) => nodes.map((node) => node.firstChild.data.split(" ").slice(0, -1).join(" ")).sort()), ["close stop", "close target", "entry", "wide stop", "wide target"]);
    assert.equal(await page.locator(".paper-box line.is-dotted").count(), 2);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("a result with eight decimals (SYNTHETIC) is drawn with two and its full text in the tooltip: card, page, faster entries, month", async () => {
  const { page, errors } = await openPanel({ flow: flowBody((b) => {
    for (const one of b.signals) for (const trade of one.trades) if (one.id === "SYNTHETIC-win" && trade.final) Object.assign(trade.final, { result_1_5x_usdt: "7.98221688" });
    Object.assign(b.monthly_table.rows.find((one) => one.view === "his hours" && one.delay === 120), { word: null, yes: { trades: 60, usdt_a_trade_1_5x: "0.35123456" }, no: { trades: 70, usdt_a_trade_1_5x: "-0.52" } });
    b.missing_data = [{ day: "2027-01-11", coin: "BTCUSDT", lost_seconds: { trades: 0, book: 60, bids: 0, asks: 0 }, raw_files_lost: false }];
    b.feed.waiting_for = "the owner's recorded start";
  }) });
  try {
    await page.locator("[data-focus='flow-hours|all']").click();
    const drawn = (selector) => page.$$eval(`${selector} [title]`, (nodes) => nodes.map((one) => [one.textContent, one.title]).filter(([, title]) => title.includes("USDT")));
    const full = "+7.98221688 USDT";
    assert.deepEqual(await drawn(`.ps-card[data-signal-id="${keyOf("win")}"] .ps-flow-result`), [["+7.98", full]]);
    await page.locator("[data-focus='flow-hours|mine']").click();
    assert.deepEqual(await drawn("[data-control=flow-monthly]"), [["60 trades; +0.35 USDT a trade", "60 trades; +0.35123456 USDT a trade"], ["+0.87 USDT a trade", "+0.87123456 USDT a trade"]]);
    const said = await page.locator(".ps-flow-box").first().textContent();
    assert.match(said, /The program is waiting: the owner's recorded start\./);
    assert.match(said, /and a paper trade cannot be priced\./);
    assert.doesNotMatch(said, /Just started|missing for good/);
    await page.locator("[data-focus='flow-hours|all']").click();
    await open(page, "win");
    assert.deepEqual(await drawn(".ps-flow-stop"), [["+7.98 USDT", full]]);
    assert.deepEqual((await drawn(".ps-flow-faster")).map(([text, title]) => [text.split(",")[0], title]), Array(3).fill(["+7.98", full]));
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("the chart of an order-flow page: 'being read' while the answer (SYNTHETIC) is slow, 'not available' only after it failed", async () => {
  const { page, api, errors } = await openPanel();
  try {
    const place = page.locator(".ps-detail [data-part=chart]");
    const gate = () => { let done; api.wait = new Promise((open) => { done = open; }); return done; };
    api.futures = false;
    let answer = gate();
    await cardOf(page, "open").click();
    await page.locator(".ps-side-col [data-part=times]").waitFor();
    assert.equal(await place.textContent(), "Reading the candles…");
    answer();
    await place.filter({ hasText: "The chart is not available now. Try again." }).waitFor();
    api.futures = true;
    answer = gate();
    await place.locator("button").click();
    await place.filter({ hasText: "Reading the candles…" }).waitFor();
    answer();
    await place.locator("svg").waitFor();
    // Another coin, with the first one's candles already read.
    await back(page);
    answer = gate();
    await cardOf(page, "same").click();
    await page.locator(".ps-side-col [data-part=times]").waitFor();
    assert.equal(await place.textContent(), "Reading the candles…");
    answer();
    await place.locator("svg").waitFor();
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

// The five additions of 31 December 2026, all at once. SYNTHETIC, with a file name in every reason.
const FILE = "SYNTHETIC-BTCUSDT-aggTrades.zip";
const additions = () => flowBody((b) => {
  const at = (text) => Date.parse(`${text}:00+05:30`);
  const wait = (since, until, more) => ({ coin: "BTCUSDT", since: at(since), until: at(until), signals: ["SYNTHETIC-open", "SYNTHETIC-gone"], last_look_at: at("2027-01-12T07:44"), reason: `RAW_FILES_GONE: ${FILE}`, ...more });
  Object.assign(b, { missing_data: [{ day: "2027-01-11", coin: "BTCUSDT", lost_seconds: { trades: 840, book: 840, bids: 0, asks: 0 }, raw_files_lost: false }], payment_interval_not_certain: [{ day: "2027-01-10", coin: "ETHUSDT" }],
    order_rules_not_known: [{ coin: "BTCUSDT", since: at("2027-01-01T05:30"), until: at("2027-01-02T00:20") }, { coin: "ETHUSDT", since: at("2027-01-01T05:30"), until: null }],
    repairs_waiting: [wait("2027-01-08T10:00", "2027-01-08T10:05"), wait("2027-01-11T13:20", "2027-01-11T13:34"), wait("2027-01-10T23:50", "2027-01-11T00:12", { reason: `${FILE} does not pass its checksum` }), wait("2027-01-09T10:00", "2027-01-09T10:00", { last_look_at: null, reason: null })] });
  Object.assign(b.monthly_table, { final: true, days_with_payment_interval_not_certain: 2 });
  const one = b.signals.find((signal) => signal.id === "SYNTHETIC-same");
  one.replacement_candles = { among_the_42: [at("2027-01-10T09:30"), at("2027-01-10T21:30")], in_the_averages: 3, live_had_them: "no" };
  one.marks = ["used a replacement 4h candle"];
});

for (const width of [1440, 390]) {
  test(`${width} px: no signals possible, repairs, payment times, candles from the exchange, the mark and the last table; no served reason and no id anywhere`, async () => {
    const { page, errors } = await openPanel({ width, flow: additions() });
    try {
      const repairs = page.locator("[data-control=flow-repair]");
      assert.equal(await repairs.count(), 3);
      assert.match(await repairs.first().textContent(), /^Waiting for a repair: BTC, 11 Jan, 13:20 to 13:34\. 2 trades were open then: OF1 BTC buy, 12 Jan, 09:36, and 1 that is not in this list\..*Needs you\. Last look 12 Jan, 07:44: the recorder’s own files/);
      assert.deepEqual(await repairs.first().locator(".ps-muted .ps-warn").allTextContents(), ["Needs you."]);
      assert.match(await box(page).textContent(), /Saved data missing: 11 Jan, BTC\..*Funding payment times not certain: ETH, 10 Jan\..*Waiting for a repair/);
      const rules = page.locator("[data-control=flow-no-rules]");
      assert.match((await rules.allTextContents()).join(" | "), /^No signals possible: ETH, since 1 Jan, 05:30\..*As of the last morning check, for 11 Jan\. \| No signals possible: BTC, 1 Jan, 05:30 to 2 Jan, 00:20\..*missed signals are not added later\.$/);
      assert.match(await box(page).textContent(), /Saved data missing.*No signals possible: ETH.*No signals possible: BTC.*Funding payment times.*Waiting for a repair/);
      await shot(page, `${width}-additions-list`);
      await page.getByRole("button", { name: "Show 1 more", exact: true }).click();
      assert.equal(await repairs.count(), 4);
      assert.equal(await page.getByRole("button", { name: /^Show \d more$/ }).count(), 0);
      assert.deepEqual(await sideways(page), [true, true, []]);
      const table = await page.locator("[data-control=flow-monthly]").textContent();
      assert.match(table, /once a monthThe last table of this record\. It does not change any more\.1 Jan to 11 Jan.*Funding payment times were not certain on 2 days of this table\./);
      assert.equal(await cardOf(page, "same").locator(".ps-flow-pill.is-warn", { hasText: /^4h candle from the exchange$/ }).count(), 1);
      await open(page, "same");
      assert.match(await page.locator("[data-part=times]").textContent(), /4h candles from the exchange2 of its 42 · 3 in its averagesOF2 looks back/);
      assert.deepEqual(await sideways(page), [true, true, []]);
      await shot(page, `${width}-additions-page`);
      assert.doesNotMatch(await page.locator("#practice-signals").evaluate((node) => node.outerHTML), /aggTrades|RAW_FILES|checksum|SYNTHETIC-gone|used a replacement/);
      // Not among all lists.
      await back(page);
      await page.locator("select[data-filter=list]").selectOption("");
      await page.locator("[data-flow=box]").waitFor();
      assert.equal(await repairs.count() + await rules.count(), 0);
      assert.deepEqual(await sideways(page), [true, true, []]);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  });
}

test("a hidden trade of the Paper record in the same coin, up, down or already marked: the additions are the same", async () => {
  const trade = (more) => paperPages((b) => Object.assign(b.open_trades[2], more));
  const marked = trade({ mark: note(true, true, "2027-01-12T08:07:10Z"), can_mark: false });
  const seen = await Promise.all([trade({ last_price: "47111.5", open_result_after_entry_cost_usdt: "4.32" }), trade({ last_price: "44390.5", open_result_after_entry_cost_usdt: "-3.87" }), marked].map(async (paper) => {
    const flow = additions();
    Object.assign(flow.signals.find((one) => one.id === "SYNTHETIC-same"), { coin: "BTCUSDT" }); // the coin of the hidden trade
    const { page } = await openPanel({ flow, paper });
    try {
      const html = (selector) => page.$$eval(selector, (nodes) => nodes.map((node) => node.outerHTML));
      const said = await page.locator("[data-control=flow-mark-needed]").count();
      const own = [await html("[data-control=flow-repair]"), await html("[data-control=flow-no-rules]"), await html("[data-flow=box] > p.ps-muted, [data-flow=box] > p.ps-warn:not([data-control])"), await html("[data-control=flow-monthly]"), await html(`.ps-card[data-signal-id="${keyOf("same")}"] .ps-flow-pill`)];
      await open(page, "same");
      const amber = await page.locator("[data-control=page-amber]").evaluateAll(([node]) => (node ? node.compareDocumentPosition(document.querySelector("[data-part=times]")) & Node.DOCUMENT_POSITION_FOLLOWING : null));
      return { own: [...own, await html("[data-part=times]")], hidden: [said, amber] };
    } finally { await page.close(); }
  }));
  assert.deepEqual(seen.map((one) => one.hidden), [[1, 4], [1, 4], [0, null]]);
  assert.ok(seen[0].own.every((part) => part.length > 0));
  assert.deepEqual(seen[1].own, seen[0].own);
  assert.deepEqual(seen[2].own, seen[0].own);
  assert.doesNotMatch(seen[0].own.join(), /Paper record/);
});
