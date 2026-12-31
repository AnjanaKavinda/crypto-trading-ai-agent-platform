// #516 full signal pages in the browser. Every answer and candle is SYNTHETIC and routed; no network.
import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { quietAutoRefresh } from "./browser-defaults.mjs";
import { AUTHORITY, BTC, K, NOW, P } from "./signal-lists-fixture.mjs";
import { note } from "./paper-record-fixture.mjs";
import { futuresBody, information, KINDS, LATER, NOT_SCORED, paperPage, paperPages, practicePages, strength, vtPages } from "./signal-pages-fixture.mjs";
import { createSnapshot } from "./spot-fixture.mjs";

const { chromium } = createRequire(new URL("../../apps/web/package.json", import.meta.url))("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";
const SHOTS = process.env.SIGNAL_PAGES_SHOTS; // a folder: pictures are written there
const LOCKED = `paper:${LATER.signal_id}`;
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

// SYNTHETIC full detail of the practice signal P(2), with long prices.
const detail = (item) => (item.setup === "S4" ? item : { ...item, plan: { ...item.plan, entry: "180.123456", stop: "177.5", target: "185.25", levels_in_the_way: [{ name: "prior_day_high", price: "183.987654" }] },
  inputs: { candles: futuresBody(item.coin, item.timeframe).perp_candles.filter((one) => Date.parse(one.close_time) < Date.parse(item.candle_close_time)).slice(-60) },
  words: { what_is_happening: "SYNTHETIC words.", entry: "SYNTHETIC", stop: "SYNTHETIC", target: "SYNTHETIC", cancelled_if: "SYNTHETIC" }, strength: { parts: {} }, sizing: null });

async function openPanel({ paper = paperPages(), vt = vtPages(), moved = {}, width = 1440, futures = true, save = null, show = "ALL", keyLevels = null } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 1000 } });
  page.setDefaultTimeout(15_000);
  const api = { paper, vt, futures, save, wait: null, change: (body) => body };
  const errors = [];
  const posts = [];
  const reads = [];
  await page.clock.install({ time: NOW });
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript((filter) => {
    localStorage.setItem("spot-research.desk-market.v1", "futures");
    localStorage.setItem("spot-research.practice-signals.v1", filter);
  }, JSON.stringify({ filter: { show } }));
  if (keyLevels) await page.addInitScript(() => localStorage.setItem("spot-research.desk-preferences.v1", JSON.stringify({ mode: "pro", visible: ["key-levels"], volume: false, signals: false })));
  await page.route(/^https?:\/\/(?!127\.0\.0\.1)/, (route) => route.abort());
  await page.routeWebSocket(/.*/, () => {});
  await page.route(`${API}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const headers = { "access-control-allow-origin": "*", "access-control-allow-headers": "*", "access-control-allow-methods": "*" };
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers, body: JSON.stringify(body) });
    const at = url.pathname.replace("/api/research/", "");
    if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers });
    if (request.method() === "POST") { posts.push([at, request.postDataJSON()]); return json(...api.save(request.postDataJSON())); }
    if (at === "hand-paper-record/desk") return json(api.paper);
    if (at === "vt-ema-paper-record") return json(api.vt);
    if (at === "practice-signals/watching") return json({ authority: AUTHORITY, label: "SYNTHETIC", note: "", as_of: "2027-01-12T08:00:00Z", stale: false, unavailable: {}, items: [] });
    if (at === "practice-signals/track-record") return json({ authority: AUTHORITY, by_setup: [], by_stars: [], notes: [] });
    if (at === "practice-signals") return json(practicePages());
    if (at === "practice-signals/levels") return keyLevels ? json(keyLevels) : json({ code: "SYNTHETIC_NOT_FOUND" }, 404);
    if (at.startsWith("practice-signals/")) return json({ authority: AUTHORITY, signal: detail(practicePages().items.find((one) => at.endsWith(one.signal_id))) });
    const coin = /futures\/([A-Z]+USDT)$/.exec(url.pathname)?.[1];
    if (coin) await api.wait;
    if (coin && api.futures) { reads.push(`${coin} ${url.searchParams.get("interval")}`); return json(api.change(futuresBody(coin, url.searchParams.get("interval"), coin === "BTCUSDT" ? moved : {}))); }
    if (url.pathname.endsWith("/symbols")) return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: [{ instrument_id: "BTC-USDT-SPOT", symbol: "BTCUSDT", venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" }] });
    if (url.pathname.endsWith("/candles")) return json(createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: url.searchParams.get("timeframe"), count: 60 }));
    return json({ code: "SYNTHETIC_NOT_FOUND" }, 404);
  });
  await page.goto(`${origin}/#charts`);
  await page.locator("#practice-signals .ps-grid").waitFor({ state: "attached" });
  await page.locator("#of-tab-practice").click();
  await page.waitForFunction(() => { const line = document.querySelector("[data-control=practice-count]"); return line && !/being read/.test(line.textContent); });
  return { page, api, errors, posts, reads };
}
const panel = (page) => page.locator("#practice-signals");
const button = (page, key) => page.locator(`#practice-signals .ps-cards .ps-show-chart[data-show-chart="${key}"]`);
async function open(page, key) {
  await page.locator(`.ps-card[data-signal-id="${key}"]`).click();
  await page.locator(".ps-side-col [data-part=times]").waitFor();
  await page.waitForFunction(() => { const holder = document.querySelector(".ps-detail [data-part=chart]"); return holder?.children.length && !holder.querySelector("[data-state=loading]"); });
}
const back = (page) => page.locator("[data-control=practice-back]").click();
const html = (page) => panel(page).evaluate((node) => node.outerHTML);
const shot = async (page, name) => { if (SHOTS) await page.locator(".ps-grid").screenshot({ path: `${SHOTS}/${name}.png`, style: "header,.desk-header{visibility:hidden}" }); };
const PARTS = ["chart", "levels", "volume", "strength", "trade", "answer", "checks", "size", "times", "others"];

for (const width of [1920, 1440, 390]) {
  test(`${width} px: every kind of page has every part, each card its button, and nothing moves sideways`, async () => {
    const { page, errors } = await openPanel({ width });
    try {
      const wide = () => page.evaluate(() => { const node = document.querySelector("#practice-signals"); return [node.scrollWidth <= node.clientWidth, document.documentElement.scrollWidth <= innerWidth,
        [...node.querySelectorAll(".ps-card, .ps-page-box, .ps-detail, .ps-side-col, .ps-chart-place, svg.ps-minichart")].filter((one) => { const box = one.getBoundingClientRect(); return box.right > innerWidth + 1 || (one.scrollWidth > one.clientWidth + 1 && one.tagName !== "svg"); }).map((one) => one.className.baseVal ?? one.className)]; });
      for (const [name, key] of KINDS) {
        assert.equal(await button(page, key).count(), 1, name);
        await open(page, key);
        assert.deepEqual(await page.$$eval("#practice-signals :is(.ps-detail, .ps-side-col) [data-part]", (nodes) => nodes.map((node) => node.dataset.part)), PARTS, name);
        assert.deepEqual(await wide(), [true, true, []], name);
        const locked = name === "not-taken-locked";
        assert.equal(await page.locator(".ps-detail svg.ps-page-chart").count(), locked ? 0 : 1, name);
        const columns = await page.evaluate(() => { const [a, b] = [".ps-detail", ".ps-side-col"].map((one) => document.querySelector(one).getBoundingClientRect()); return [b.top >= a.bottom - 1, Math.round(b.width)]; });
        assert.deepEqual(columns[0] ? "under" : columns[1], width === 390 ? "under" : 340, name);
        await shot(page, `${width}-${name}`);
        await back(page);
      }
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  });
}

test("a hidden trade, up and down: list, page and page source are the same, and hold no newer price; the locked signal reads no candles", async () => {
  const from = Date.parse("2027-01-11T11:00:00Z");
  const seen = await Promise.all([["47111.5", "4.32", 0.03], ["44390.5", "-3.87", -0.03]].map(async ([last_price, open_result_after_entry_cost_usdt, after]) => {
    const { page, errors, reads } = await openPanel({ paper: paperPages((b) => Object.assign(b.open_trades[2], { last_price, open_result_after_entry_cost_usdt })), moved: { from, after } });
    try {
      const views = { list: await html(page) };
      assert.equal(await button(page, K.btc).isDisabled(), true);
      assert.equal(await button(page, K.btc).textContent(), "Show on chart: after your note");
      await open(page, K.btc);
      assert.match(await page.locator(".ps-detail [data-part=chart]").textContent(), /hidden untilyour note/);
      assert.equal(await page.locator(".ps-show-chart-detail").isDisabled(), true);
      views.page = await html(page);
      await back(page);
      const before = reads.length;
      await open(page, LOCKED);
      assert.match(await page.locator(".ps-detail [data-state=after-note]").textContent(), /^The chart opens after your note\./);
      assert.deepEqual(reads.slice(before), []);
      views.locked = await html(page);
      // From there to the trade that needs the note.
      await page.locator("[data-control=to-mark]").click();
      await page.locator("[data-part=answer] [data-action=page-save-note]").waitFor();
      assert.deepEqual(errors, []);
      return views;
    } finally { await page.close(); }
  }));
  for (const view of Object.keys(seen[0])) assert.equal(seen[0][view] === seen[1][view], true, view);
  assert.doesNotMatch(Object.values(seen[0]).join(), /47,?111\.5|44,?390\.5|(?<![\d.])(4\.32|3\.87)(?!\d)/);
  // The points of the hidden trade are there; those of the later signal are nowhere.
  assert.match(seen[0].page, /data-part="strength"[\s\S]*2 of 3/);
  const locked = seen[0].locked.slice(seen[0].locked.indexOf("ps-detail"));
  assert.match(locked, /The points open after your note on the older trade in this coin\./);
  assert.doesNotMatch(locked, /ps-point |of 3|quality checks/);
  // The signal not taken after it: none of its own values anywhere.
  assert.doesNotMatch(seen[0].locked.slice(seen[0].locked.indexOf("ps-detail")), /45,?600|47,?424/);
});

test("the note saved on the page and in the Paper record is one and the same; a failed save keeps everything hidden; then the page opens", async () => {
  const marked = (mark) => paperPages((b) => { Object.assign(b.open_trades[2], { mark, can_mark: false }); b.signals_not_taken.at(-1).page = paperPage(LATER, { for_information: information("BTCUSDT", "short") }); });
  const bodies = [];
  const one = await openPanel();
  try {
    const { page, api, errors, posts } = one;
    await open(page, K.btc);
    const save = page.locator("[data-action=page-save-note]");
    assert.equal(await save.isDisabled(), true);
    const answer = (name, yes) => page.locator(`[data-focus="answer|${name}|${yes}"]`).click();
    await answer("seen", true);
    await answer("take", false);
    api.save = () => [{ code: "NOT_SAVED", detail: "SYNTHETIC: disk full." }, 503];
    await save.click();
    await page.locator("[data-control=page-note-message]").filter({ hasText: "Not saved. Try again." }).waitFor();
    assert.equal(await page.locator(".ps-detail .ps-mc-hidden").count(), 1);
    assert.doesNotMatch(await html(page), /45,?390|0\.87/);
    api.save = (body) => { const mark = note(body.seen_in_time, body.would_take, "2027-01-12T08:07:10Z"); api.paper = marked(mark); return [{ signal_id: body.signal_id, mark, ...mark }, 201]; };
    await save.click();
    await page.locator("[data-part=answer]").filter({ hasText: "It cannot be changed." }).waitFor();
    assert.match(await page.locator("[data-part=answer]").textContent(), /Saved\. Seen in time: yes\. Would take: no\./);
    assert.match(await page.locator("[data-part=trade]").innerText(), /−0\.87 USDT[\s\S]*45,390\.5/);
    assert.equal(await page.locator(".ps-detail .ps-mc-hidden, [data-action=page-save-note]").count(), 0);
    assert.equal(await button(page, K.btc).isEnabled(), true);
    await back(page);
    await open(page, LOCKED);
    assert.equal(await page.locator(".ps-detail svg .is-dashed").count() > 0, true);
    bodies.push(posts.at(-1));
    assert.deepEqual(posts.length, 2);
    assert.deepEqual(errors, []);
  } finally { await one.page.close(); }
  const two = await openPanel();
  try {
    const { page, api, posts } = two;
    api.save = (body) => { const mark = note(body.seen_in_time, body.would_take, "2027-01-12T08:07:10Z"); api.paper = marked(mark); return [{ signal_id: body.signal_id, mark, ...mark }, 201]; };
    await page.locator("#tab-paper-record").click();
    await page.locator(`#paper-record [data-focus="${BTC}|seen|true"]`).click();
    await page.locator(`#paper-record [data-focus="${BTC}|take|false"]`).click();
    await page.locator(`#paper-record [data-focus="${BTC}|save"]`).click();
    await page.locator(`#paper-record [data-signal="${BTC}"][data-kind=saved]`).waitFor();
    bodies.push(posts.at(-1));
  } finally { await two.page.close(); }
  assert.deepEqual(bodies[0], bodies[1]);
  assert.deepEqual(bodies[0], ["hand-paper-record/marks", { signal_id: BTC, seen_in_time: true, would_take: false }]);
});

test("the chart cannot be loaded: its place stays, and 'Try again' brings it", async () => {
  const { page, api, errors } = await openPanel({ futures: false });
  try {
    await open(page, K.ada);
    const place = page.locator(".ps-detail [data-state=chart-off]");
    assert.match(await place.textContent(), /^The chart is not available now\. Try again\./);
    api.futures = true;
    await place.locator("button").click();
    await page.locator(".ps-detail svg.ps-page-chart").waitFor();
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("'Show on chart' draws the signal on the Single chart with its bar; it goes with 'Remove from chart', and by itself when the trade becomes hidden", async () => {
  const { page, api, errors } = await openPanel();
  try {
    await button(page, "vt:BTCUSDT").click();
    await page.locator("#paper-chart-bar").waitFor();
    assert.match(await page.locator("#paper-chart-bar").textContent(), /^Shown from VT-EMA: LONG, 28 Dec, 05:30/);
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .paper-plan-label").length >= 4);
    const own = await page.locator(".paper-plan-own").evaluate((node) => [Number(node.getAttribute("y")), Number(node.getAttribute("height"))]);
    assert.ok(own[0] > 30 && own[1] > 8 && own[1] < 200, `the signal's own candle is outlined: ${own}`);
    if (SHOTS) await page.locator(".chart-card").screenshot({ path: `${SHOTS}/on-chart.png` });
    await page.locator("#paper-chart-bar button").click();
    await page.waitForFunction(() => !document.querySelector("#paper-chart-bar, .paper-plan"));
    await button(page, K.xrp).click();
    await page.waitForFunction(() => /T1: LONG, 12 Jan, 13:30/.test(document.querySelector("#paper-chart-bar")?.textContent));
    // The entry has come, without a note: nothing of it stays on the chart.
    api.paper = paperPages((b) => Object.assign(b.today.signals[0], { state: "ENTERED", entry_price: "2.437", stop_price: "2.364", size_usdt: "166.00", risk_usdt: "4.97" }));
    await page.clock.runFor(76_000);
    await page.waitForFunction(() => !document.querySelector("#paper-chart-bar, .paper-plan"));
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

// Where two prices of the BTC candles (SYNTHETIC) sit: how high the candles are drawn.
const height = (page) => page.evaluate(() => { const c = document.querySelector("#chart-container"); return Math.round(c.priceToY(45_000) - c.priceToY(46_200)); });
const turning = (price) => vtPages((b) => { b.coins[0].page.turning_price = price; b.coins[0].page.turns_when_close_is = "above"; });
const bar = (page) => page.locator("#paper-chart-bar");

test("a turning price three times the price (SYNTHETIC): the candles keep their height, the bar says so, and nothing stays after 'Remove from chart'", async () => {
  const { page, errors } = await openPanel({ vt: turning("136800"), show: "ALL" });
  try {
    await button(page, "vt:BTCUSDT").click();
    await bar(page).waitFor();
    await page.locator("#chart-container .paper-plan-label").first().waitFor();
    await page.waitForTimeout(500);
    assert.match(await bar(page).textContent(), /dragged or ordered\.turns 136,800\.0 is far outside this picture\.Remove from chart/);
    const shown = await height(page);
    if (SHOTS) await page.locator("#single-chart-card, .chart-card").first().screenshot({ path: `${SHOTS}/on-chart-vt-far.png`, style: "header,.desk-header{display:none}" });
    // The entry counts for the scale: it is in the picture.
    const entry = await page.evaluate(() => { const c = document.querySelector("#chart-container"); const line = c.querySelector(".paper-plan .ps-mc-entry"); return [Number(line.getAttribute("y1")), Number(c.querySelector('clipPath[id^="price-pane-clip"] rect').getAttribute("height"))]; });
    assert.ok(entry[0] > 0 && entry[0] < entry[1], String(entry));
    await bar(page).locator("button").click();
    await page.waitForFunction(() => !document.querySelector("#paper-chart-bar, .paper-plan"));
    await page.waitForTimeout(300);
    const without = await height(page);
    assert.ok(without > 60, `the candles are not flat: ${without}`);
    assert.ok(shown > without * 0.75, `as high as without the signal, but for its entry: ${shown} and ${without}`);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("a turning price inside the picture (SYNTHETIC) is drawn and counts for the scale, without the sentence; the prices of a trade that becomes hidden leave the scale", async () => {
  const { page, api, errors } = await openPanel({ vt: turning("46900") });
  try {
    await button(page, "vt:BTCUSDT").click();
    await page.locator("#chart-container .paper-plan .ps-mc-turns").waitFor({ state: "attached" });
    await page.waitForTimeout(500);
    const [y, high] = await page.evaluate(() => { const c = document.querySelector("#chart-container"); return [c.priceToY(46_900), Number(c.querySelector('clipPath[id^="price-pane-clip"] rect').getAttribute("height"))]; });
    assert.ok(y > 0 && y < high, `${y} of ${high}`);
    assert.doesNotMatch(await bar(page).textContent(), /far outside/);
    // A trade with its note and a stop far above: it stretches the scale only while it is on the chart.
    const sol = (more) => paperPages((b) => Object.assign(b.open_trades.find((row) => `paper:${row.signal_id}` === K.sol), { entry_price: "180", stop_price: "260" }, more));
    api.paper = sol({});
    await page.clock.fastForward(76_000);
    await page.clock.runFor(1_000);
    await button(page, K.sol).click();
    await page.waitForFunction(() => /T1: SHORT/.test(document.querySelector("#paper-chart-bar")?.textContent));
    await page.waitForTimeout(500);
    const tall = () => page.evaluate(() => { const c = document.querySelector("#chart-container"); return Math.round(c.priceToY(178) - c.priceToY(182)); });
    const pressed = await tall();
    api.paper = sol({ mark: null, can_mark: true }); // its note is not there any more: hidden
    await page.clock.fastForward(76_000);
    await page.clock.runFor(1_000);
    await page.waitForFunction(() => !document.querySelector("#paper-chart-bar, .paper-plan"));
    await page.waitForTimeout(300);
    const free = await tall();
    assert.ok(free > pressed * 3, `${pressed} then ${free}`);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("key-level labels (SYNTHETIC) make room for the labels of the paper signal", async () => {
  const day = Math.floor(NOW / 86_400_000) * 86_400_000;
  const level = (name, price) => ({ name, group: name.replace(/_(high|low|poc|vah|val)$/, ""), label: `SYNTHETIC ${name}`, calculation: "SYNTHETIC", period: { start: new Date(day - 86_400_000).toISOString(), end: new Date(day).toISOString() }, price, used_by: { trigger: [], second_level: [], target: [] }, inputs_sha256: "0".repeat(64) });
  const { page, errors } = await openPanel({ keyLevels: { notice: "SYNTHETIC", authority: AUTHORITY, label: "Key levels (signal engine)", note: "SYNTHETIC", rules_version: "practice-signals-v1", as_of: "2027-01-12T03:00:00Z",
    items: [{ coin: "BTCUSDT", status: "CURRENT", reason: null, levels: [level("prior_day_high", "46515"), level("prior_day_poc", "46060"), level("prior_day_low", "45200")], left_out: [], today_forming: null }] } });
  try {
    await button(page, "vt:BTCUSDT").click();
    await page.locator("#chart-container .paper-plan-label").first().waitFor();
    await page.locator("#chart-container .smc-overlay text.key-level").first().waitFor();
    await page.waitForTimeout(500);
    const [own, keys, over] = await page.evaluate(() => {
      const boxes = (selector) => [...document.querySelectorAll(`#chart-container ${selector}`)].map((node) => node.getBBox());
      const [own, keys] = [boxes(".paper-plan-label"), boxes(".smc-overlay text.key-level")];
      return [own.length, keys.length, keys.filter((a) => own.some((b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height)).length];
    });
    assert.ok(own >= 3 && keys >= 1, `${own} and ${keys} labels`);
    assert.equal(over, 0);
    if (SHOTS) await page.locator(".chart-card").screenshot({ path: `${SHOTS}/key-labels.png`, style: "header,.desk-header{display:none}" });
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("the entry time comes while the list still says waiting: the page, its button and the Single chart close by themselves", async () => {
  const { page, errors } = await openPanel();
  try {
    await button(page, K.xrp).click();
    await page.locator("#paper-chart-bar").waitFor();
    await open(page, K.xrp);
    assert.equal(await page.locator(".ps-detail .ps-mc-hidden").count(), 0);
    // 08:15:20 UTC; the answers stay the same
    await page.clock.fastForward(8 * 60_000 + 20_000); // the jump, without 31,000 drawn frames
    await page.clock.runFor(60_000); // the next minute's tick closes the page
    await page.locator(".ps-detail .ps-mc-hidden").waitFor();
    assert.equal(await page.locator(".ps-show-chart-detail").isDisabled(), true);
    assert.equal(await button(page, K.xrp).isDisabled(), true);
    await page.waitForFunction(() => !document.querySelector("#paper-chart-bar, .paper-plan"));
    assert.match(await page.locator(`.ps-card[data-signal-id="${K.xrp}"]`).textContent(), /Result hidden until you mark it.*Your mark is needed.*Other lists: after your note/);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

// Every text the chart's place shows from now on, in order.
const place = (page) => page.locator(".ps-detail [data-part=chart]");
const watch = (page) => page.evaluate(() => {
  window.said = [];
  const look = () => { const text = document.querySelector(".ps-detail .ps-chart-place")?.textContent; if (text && window.said.at(-1) !== text) window.said.push(text); };
  new MutationObserver(look).observe(document.querySelector("#practice-signals"), { childList: true, subtree: true });
});
const gate = (api) => { let open; api.wait = new Promise((done) => { open = done; }); return open; };
const READING = "Reading the candles…";
const OFF = "The chart is not available now. Try again.Try again";

test("a slow answer (SYNTHETIC): every page says that the candles are being read, never that there is no chart; a hidden trade the same up and down", async () => {
  const seen = await Promise.all([["47111.5", "4.32", 0.03], ["44390.5", "-3.87", -0.03]].map(async ([last_price, open_result_after_entry_cost_usdt, after]) => {
    const { page, api, errors } = await openPanel({ paper: paperPages((b) => Object.assign(b.open_trades[2], { last_price, open_result_after_entry_cost_usdt })), moved: { from: Date.parse("2027-01-11T11:00:00Z"), after } });
    try {
      const hidden = [];
      await watch(page);
      // One page after the other: also with the candles of another coin already read.
      for (const key of ["vt:BTCUSDT", K.sol, K.btc, K.ada, P(7)]) {
        const answer = gate(api);
        await page.locator(`.ps-card[data-signal-id="${key}"]`).click();
        await page.locator(".ps-side-col [data-part=times]").waitFor();
        assert.equal(await place(page).textContent(), READING, key);
        if (key === K.btc) hidden.push(await place(page).evaluate((node) => node.outerHTML), await html(page));
        answer();
        await page.locator(".ps-detail svg.ps-page-chart").waitFor();
        await back(page);
      }
      assert.deepEqual(await page.evaluate(() => [...new Set(window.said)]), [READING]);
      assert.deepEqual(errors, []);
      return hidden;
    } finally { await page.close(); }
  }));
  assert.equal(seen[0][0], seen[1][0]);
  assert.equal(seen[0][1] === seen[1][1], true);
});

test("a failed answer (SYNTHETIC): 'not available' only after it, 'being read' again during 'Try again'; data without the signal's candle say so", async () => {
  const { page, api, errors } = await openPanel({ futures: false });
  try {
    await watch(page);
    const said = () => page.evaluate(() => window.said);
    const again = page.locator(".ps-detail .ps-chart-place button");
    const fail = gate(api);
    await page.locator(`.ps-card[data-signal-id="${K.ada}"]`).click();
    await page.locator(".ps-side-col [data-part=times]").waitFor();
    assert.deepEqual(await said(), [READING]);
    fail();
    await again.waitFor();
    assert.deepEqual(await said(), [READING, OFF]);
    // The same page opened again after the failure: it is being read again.
    await back(page);
    const second = gate(api);
    await page.locator(`.ps-card[data-signal-id="${K.ada}"]`).click();
    await place(page).filter({ hasText: READING }).waitFor();
    second();
    await again.waitFor();
    const third = gate(api);
    await again.click();
    await place(page).filter({ hasText: READING }).waitFor();
    assert.equal(await again.count(), 0);
    api.futures = true;
    api.change = (body) => ({ ...body, perp_candles: body.perp_candles.slice(-3) });
    third();
    await again.waitFor();
    assert.equal(await place(page).textContent(), "The candle of this signal is not in these data.Try again");
    api.change = (body) => body;
    await again.click();
    await page.locator(".ps-detail svg.ps-page-chart").waitFor();
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("the average curves are drawn with their note; gold's card keeps 'Group / conflict' and has no 'Other lists'", async () => {
  const { page, errors } = await openPanel();
  try {
    assert.deepEqual(await page.locator(`.ps-card[data-signal-id="${P(7)}"]`).evaluate((node) => [/Group \/ conflict: /.test(node.textContent), /Other lists/.test(node.textContent)]), [true, false]);
    assert.match(await page.locator(`.ps-card[data-signal-id="${K.busy}"]`).textContent(), /Not taken by the recordNot taken, signal 11 Jan, 13:30\. This rule already had a trade in this coin/);
    for (const [key, count] of [["vt:BTCUSDT", 2], [K.sol, 2], [K.ada, 0], [P(7), 2]]) {
      await open(page, key);
      assert.equal(await page.locator(".ps-detail polyline.ps-mc-curve").count(), count, key);
      assert.equal(/Curves are drawn from public candles, for display only\./.test(await page.locator(".ps-detail [data-part=chart]").textContent()), count > 0, key);
      await shot(page, `curves-${key.replaceAll(":", "-")}`);
      await back(page);
    }
    await open(page, K.btc);
    const inside = await page.locator(".ps-detail svg.ps-page-chart").evaluate((node) => { const box = node.querySelector(".ps-mc-hidden").getBBox(); return [...node.querySelectorAll(".ps-mc-curve")].map((one) => { const own = one.getBBox(); return own.x + own.width <= box.x; }); });
    assert.ok(inside.length > 0 && inside.every(Boolean));
    await shot(page, "curves-r2-hidden");
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("a practice signal at 390 px and 1440 px: its page as before, tables in their own box, readable chart, short prices with the full value in the tooltip", async () => {
  await Promise.all([390, 1440].map(async (width) => {
    const { page, errors } = await openPanel({ width });
    try {
      await page.locator(`.ps-card[data-signal-id="${P(2)}"]`).click();
      await page.locator("[data-control=practice-levels-table] table").waitFor();
      await page.locator(".ps-detail svg.ps-minichart").waitFor();
      assert.deepEqual(await page.evaluate(() => { const node = document.querySelector("#practice-signals"); return [node.scrollWidth <= node.clientWidth, document.documentElement.scrollWidth <= innerWidth]; }), [true, true], `${width}`);
      assert.equal(await page.locator(".ps-side-col .ps-strength, .ps-side-col .ps-sizing, .ps-side-col .ps-decision").count(), 3);
      const chart = await page.locator(".ps-detail svg.ps-minichart").evaluate((node) => ({ scale: node.getBoundingClientRect().width / node.viewBox.baseVal.width, candles: Number(node.dataset.candles) }));
      assert.ok(chart.scale > 0.95, JSON.stringify(chart));
      if (width === 390) assert.ok(chart.candles < 30 && chart.candles > 10, JSON.stringify(chart));
      assert.deepEqual(await page.locator(".ps-plan-cell b").first().evaluate((node) => [node.textContent, node.title]), ["180.12", "180.123456"]);
      await shot(page, `${width}-practice`);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }));
});

// ---------- signal strength (form B) ----------
const cardPoints = (page, key) => page.locator(`.ps-card[data-signal-id="${key}"] .ps-card-head`).evaluate((head) => { const node = head.querySelector(".ps-card-points, .ps-stars-none"); return node && { text: node.textContent, title: node.title, spoken: node.querySelector("[role=img]")?.getAttribute("aria-label") ?? null, last: head.lastElementChild === node, squares: [...node.querySelectorAll(".ps-point")].map((one) => one.className.split("is-")[1]).join(" "), stars: head.querySelectorAll(".ps-stars").length }; });
const strengthBox = (page) => page.locator(".ps-side-col [data-part=strength]").evaluate((box) => { const squares = (node) => [...node.querySelectorAll(".ps-point")].map((one) => one.className.split("is-")[1]).join(" "); const head = box.querySelector(".ps-head");
  return { first: box.parentElement.firstElementChild === box, head: head.textContent, squares: squares(head), spoken: head.querySelector("[role=img]")?.getAttribute("aria-label") ?? null, note: box.querySelector("p").textContent, lines: [...box.querySelectorAll(".ps-point-line")].map((line) => [line.firstElementChild.textContent, squares(line), line.lastElementChild.textContent]) }; });
for (const width of [1440, 390]) {
  test(`${width} px: signal strength (SYNTHETIC) in every case, on the page and on the card, without sideways scrolling`, async () => {
    const open_ = strength(1, { trend: ["NOT_KNOWN", 0, 1, "Not known: SYNTHETIC"], costs: ["NO", 0, 1, "SYNTHETIC: stop 1.3% away: costs 12.4% of the risk (point: at most 5%). Practice signals stop at 10%"] });
    const { page, errors } = await openPanel({ width, paper: paperPages((b) => {
      for (const row of [...b.open_trades, ...b.finished_trades.trades]) { if (row.signal_id === K.ada.slice(6)) row.page.strength = open_; if (row.signal_id === K.eth.slice(6)) delete row.page.strength; }
    }) });
    try {
      const line = (name, squares, text) => [name, squares, text];
      const none = [line("Level", "na na", "Does not count here: SYNTHETIC level"), line("Order flow", "na na", "Does not count here: SYNTHETIC order flow")];
      const note = "Points count quality checks. They are not a win chance. They are not part of this rule and change nothing in the record.";
      const scored = (text, squares, lines) => ({ first: true, head: `Signal strength${squares.replace(/unknown/g, "?").replace(/on|off| /g, "")}${text}no stars`, squares, spoken: `${text} points`, note, lines });
      const empty = (beside, said) => ({ first: true, head: `Signal strength${beside}`, squares: "", spoken: null, note: said, lines: [] });
      const two = scored("2 of 3", "on on off", [line("Costs", "on", "SYNTHETIC: stop 6.7% away"), none[0], line("Trend (4h / 1D)", "off", "SYNTHETIC: trading against it"), line("Event risk", "on", "SYNTHETIC: no high-impact event"), none[1]]);
      const one = scored("1 of 3", "on off unknown", [line("Costs", "off", open_.parts.costs.reason), none[0], line("Trend (4h / 1D)", "unknown", "Not known: SYNTHETIC"), line("Event risk", "on", "SYNTHETIC: no high-impact event"), none[1]]);
      const quiet = empty("not scored", "This rule has no stop and no price level. The points cannot be counted, so none are shown.");
      const card = (text, squares) => ({ text: squares.includes("unknown") ? `?${text}` : text, title: `${text} points: quality checks, not a win chance`, spoken: `${text} points`, last: true, squares, stars: 0 });
      const word = (text) => ({ text, title: "", spoken: null, last: true, squares: "", stars: 0 });
      for (const [key, box, right] of [
        [K.sol, two, card("2 of 3", "on on off")], [K.btc, two, card("2 of 3", "on on off")], [K.xrp, two, card("2 of 3", "on on off")], [K.busy, two, card("2 of 3", "on on off")], [K.ada, one, card("1 of 3", "on off unknown")],
        [K.eth, empty("not sent yet", "The program does not send the points yet."), null], [LOCKED, empty("after your note", "The points open after your note on the older trade in this coin."), word("after your note")],
        ["vt:BTCUSDT", quiet, word("not scored")], [KINDS[1][1], quiet, word("not scored")], [P(7), quiet, null], [P(8), quiet, null],
      ]) {
        const at = await cardPoints(page, key);
        if ([P(7), P(8)].includes(key)) assert.deepEqual([at.text, at.last], ["not scored", true], key); else assert.deepEqual(at, right, key);
        await open(page, key);
        assert.deepEqual(await strengthBox(page), box, key);
        assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll("#practice-signals, .ps-card, .ps-page-box")].filter((node) => node.scrollWidth > node.clientWidth + 1 || node.getBoundingClientRect().right > innerWidth + 1).map((node) => node.className)), [], key);
        if (SHOTS && [K.ada, K.sol].includes(key)) await page.locator(".ps-side-col [data-part=strength]").screenshot({ path: `${SHOTS}/strength-${width}-${key === K.ada ? "one" : "two"}.png`, style: "header,.desk-header{visibility:hidden}" });
        if (SHOTS && key === K.ada) await page.locator(`.ps-card[data-signal-id="${key}"]`).screenshot({ path: `${SHOTS}/strength-card-${width}.png`, style: "header,.desk-header{visibility:hidden}" });
        await back(page);
      }
      assert.equal(await page.locator(`.ps-card[data-signal-id="${P(2)}"] :is(.ps-point, .ps-card-points)`).count(), 0, "a practice card has its stars only");
      assert.equal(await page.locator(`.ps-card[data-signal-id="${P(2)}"] .ps-stars`).count(), 1);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  });
}
