// #516 owner-answer:practice-signals-lists-panel in the browser. Every answer is
// SYNTHETIC and routed; no network. The clock is the page's own.
import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdir, readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { quietAutoRefresh, withoutReadTime } from "./browser-defaults.mjs";
import { AUTHORITY, BUSY, K, NIGHT, noTradeBody, NOW, P, paperBody, PRACTICE, practiceBody, signal, TABLE, vtBody } from "./signal-lists-fixture.mjs";
import { note } from "./paper-record-fixture.mjs";
import { createSnapshot } from "./spot-fixture.mjs";

const { chromium } = createRequire(new URL("../../apps/web/package.json", import.meta.url))("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";
const SHOTS = process.env.SIGNAL_LISTS_SHOTS; // a folder: pictures are written there
const KEY = "spot-research.practice-signals.v1";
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

// A body, or a number: the API answers with that status.
async function openPanel({ practice = practiceBody(), paper = paperBody(), vt = vtBody(), filter = null, width = 1440, now = NOW } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 1000 } });
  page.setDefaultTimeout(15_000);
  const api = { practice, paper, vt };
  const errors = [];
  const requests = [];
  await page.clock.install({ time: now });
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(([key, stored]) => {
    if (sessionStorage.getItem("seeded")) return;
    sessionStorage.setItem("seeded", "1");
    localStorage.setItem("spot-research.desk-market.v1", "futures");
    if (stored) localStorage.setItem(key, stored);
  }, [KEY, filter && JSON.stringify({ filter })]);
  await page.route(/^https?:\/\/(?!127\.0\.0\.1)/, (route) => route.abort());
  await page.routeWebSocket(/.*/, () => {});
  await page.route(`${API}/**`, (route) => {
    const request = route.request();
    const url = new URL(request.url());
    requests.push(`${request.method()} ${url.pathname}${url.search}`);
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    const answer = (body) => (typeof body === "number" ? json({ detail: "SYNTHETIC: read failed" }, body) : json(body));
    const at = url.pathname.replace("/api/research/", "");
    if (at === "hand-paper-record/desk") return answer(api.paper);
    if (at === "vt-ema-paper-record") return answer(api.vt);
    if (at === "practice-signals/watching") return json({ authority: AUTHORITY, label: "Watching: no trigger yet. Not a signal.", note: "SYNTHETIC note.", as_of: "2027-01-12T08:00:00Z", stale: false, unavailable: {}, items: [{ coin: "BTCUSDT", level_name: "x", level_text: "yesterday's busiest price (POC)", level_price: "45710", price: "45655", distance_percent: "0.12", distance_atr_1h: "0.2", price_is: "BELOW", could_set_up: "SHORT" }] });
    if (at === "practice-signals/track-record") return json({ authority: AUTHORITY, by_setup: [], by_stars: [], notes: [] });
    if (at === "practice-signals") {
      if (typeof api.practice === "number") return answer(api.practice);
      const [coin, timeframe, stars] = ["coin", "timeframe", "min_stars"].map((name) => url.searchParams.get(name));
      return json({ ...api.practice, items: api.practice.items.filter((one) => (!coin || one.coin === coin) && (!timeframe || one.timeframe === timeframe) && (!stars || one.stars === null || one.stars >= Number(stars))) });
    }
    if (url.pathname.endsWith("/symbols")) return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: [{ instrument_id: "BTC-USDT-SPOT", symbol: "BTCUSDT", venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" }] });
    if (url.pathname.endsWith("/candles")) return json(createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: url.searchParams.get("timeframe"), count: 60 }));
    return json({ code: "SYNTHETIC_NOT_FOUND" }, 404);
  });
  await page.goto(`${origin}/#charts`);
  await page.locator("#practice-signals .ps-grid").waitFor({ state: "attached" });
  await page.locator("#of-tab-practice").click();
  await page.waitForFunction(() => { const line = document.querySelector("[data-control=practice-count]"); return line && !/being read/.test(line.textContent); });
  return { page, api, errors, requests };
}
const shown = (page) => page.$$eval("#practice-signals .ps-card", (nodes) => nodes.map((node) => node.dataset.signalId));
const press = (page, show) => page.locator(`#practice-signals [data-show="${show}"]`).click();
const count = (page) => page.locator("[data-control=practice-count]").textContent();
const panel = (page) => page.locator("#practice-signals");
const shot = async (page, name) => { if (SHOTS) await panel(page).screenshot({ path: `${SHOTS}/${name}.png`, style: "header,.desk-header{visibility:hidden}" }); };

test("the five buttons for each list: the right signals, each list's own number, tags, and the choice stays after a reload", async () => {
  const { page, errors, requests } = await openPanel();
  try {
    await press(page, "ALL");
    assert.equal(await count(page), "Shown: 8 practice (v2 6, gold 2) · 14 paper record · 2 VT-EMA");
    const tags = await page.$$eval("#practice-signals .ps-card", (nodes) => nodes.map((node) => [node.dataset.signalId, node.querySelector(".ps-list-tag").textContent, node.querySelectorAll(".ps-stars").length]));
    for (const [key, tag, stars] of tags) assert.deepEqual([tag, stars], key.startsWith("paper:") ? ["Paper record", 0] : key.startsWith("vt:") ? ["VT-EMA paper record", 0] : ["Practice", [P(7), P(8)].includes(key) ? 0 : 1], key);
    for (const [list, buttons] of Object.entries(TABLE)) {
      await page.selectOption('#practice-signals [data-filter="list"]', list);
      for (const [show, expected] of Object.entries(buttons)) { await press(page, show); assert.deepEqual(await shown(page), expected, `${list} ${show}`); }
    }
    await page.selectOption('#practice-signals [data-filter="list"]', "");
    for (const [show, words] of [["WIN", "You see only the wins. This does not show how a list is doing."], ["LOSS", "You see only the losses. This does not show how a list is doing."]]) {
      await press(page, show);
      assert.equal(await page.locator("[data-control=practice-one-side]").textContent(), words);
      assert.equal(await page.evaluate(() => document.activeElement?.dataset.show), show, "the keyboard stays on the pressed button");
    }
    assert.equal(await count(page), "Shown: 1 practice, losses only (v2 1) · 3 paper record · 0 VT-EMA");
    assert.doesNotMatch(await page.locator(".ps-list").innerText(), /win rate|\d+ signals in total/i);
    await page.selectOption('#practice-signals [data-filter="stars"]', "5");
    await page.waitForFunction(() => /^Shown: 0 practice, losses only · 3 paper/.test(document.querySelector("[data-control=practice-count]").textContent));
    assert.match(await page.locator("[data-control=practice-star-note]").textContent(), /^Stars count for practice signals only/);
    await page.reload();
    await page.locator("#practice-signals .ps-grid").waitFor({ state: "attached" });
  await page.locator("#of-tab-practice").click();
    await page.waitForFunction(() => /^Shown: 0 practice, losses only · 3 paper/.test(document.querySelector("[data-control=practice-count]")?.textContent));
    assert.equal(await page.getAttribute('#practice-signals [data-show="LOSS"]', "aria-pressed"), "true");
    assert.ok(requests.every((one) => one.startsWith("GET ")));
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("a hidden trade that is up and one that is down: the whole panel is the same under all five buttons, and with the trade open", async () => {
  const seen = await Promise.all([["45390.5", "-0.87"], ["47111.5", "4.32"]].map(async ([last_price, open_result_after_entry_cost_usdt]) => {
    const { page, errors } = await openPanel({ paper: paperBody((b) => Object.assign(b.open_trades[2], { last_price, open_result_after_entry_cost_usdt })), now: last_price === "45390.5" ? NOW : NOW + 1_500 });
    try {
      const views = {};
      const html = async () => withoutReadTime(await panel(page).evaluate((node) => node.outerHTML));
      for (const show of ["WIN", "LOSS", "CLOSED", "ACTIVE", "ALL"]) {
        await press(page, show);
        views[show] = await html();
        assert.equal(views[show].includes(K.btc), ["ACTIVE", "ALL"].includes(show), show);
      }
      await page.locator(`.ps-card[data-signal-id="${K.btc}"]`).click();
      await page.locator("[data-part=answer]").waitFor();
      views.detail = await html();
      assert.deepEqual(errors, []);
      return views;
    } finally { await page.close(); }
  }));
  for (const view of Object.keys(seen[0])) assert.equal(seen[0][view] === seen[1][view], true, view);
  for (const view of Object.values(seen[0])) assert.doesNotMatch(view, /45,?390|47,?111|0\.87|4\.32/);
  assert.match(seen[0].detail, /Result and last price are hidden until you save your note\./);
});

test("one list fails: it is named, the others stay; it is never read as 'no signals'", async () => {
  await Promise.all([["paper", /Paper record: could not be read/, "Shown: 3 practice (v2 2, gold 1) · paper record not read · 2 VT-EMA"], ["vt", /VT-EMA: could not be read/, "Shown: 3 practice (v2 2, gold 1) · 5 paper record · VT-EMA not read"],
    ["practice", /Practice signals could not be read/, "Shown: practice not read · 5 paper record · 2 VT-EMA"]].map(async ([name, words, line]) => {
    const { page, errors } = await openPanel({ [name]: 503 });
    try {
      assert.match(await page.locator(".ps-list").innerText(), words);
      assert.equal(await count(page), line);
      await page.selectOption('#practice-signals [data-filter="list"]', name === "vt" ? "VT" : name);
      assert.doesNotMatch((await page.locator(".ps-list").innerText()).replace(/^Watching.*$/gm, ""), /No signal|No active practice|No paper trade/);
      if (name === "paper") await shot(page, "failed-paper");
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }));
});

test("signals not taken: a signal in both lists once, 'Show them', null and an empty list; the first days without a trade", async () => {
  const both = await openPanel({ paper: paperBody((b) => b.today.signals.push(signal("NOT_TAKEN", BUSY))), practice: practiceBody(PRACTICE, { complete: false }) });
  try {
    const { page } = both;
    assert.match(await page.locator(".ps-list").innerText(), /Older practice signals are not in this list\./);
    assert.match(await page.locator("[data-control=paper-not-taken]").innerText(), /^Paper record: 2 signals were not taken\./);
    await page.locator("[data-control=paper-show-not-taken]").click();
    assert.deepEqual(await shown(page), TABLE.paper.CLOSED);
    assert.equal(await page.inputValue('#practice-signals [data-filter="list"]'), "paper");
    await page.locator(`.ps-card[data-signal-id="${K.busy}"]`).click();
    assert.match(await page.locator("[data-part=answer]").innerText(), /No note is asked\./);
    assert.match(await page.locator("[data-part=trade]").innerText(), /Result\s+Not taken, signal [^\n]*No result\.\s+For information, from the signal’s close\. There is no paper trade\./);
  } finally { await both.page.close(); }
  const first = await openPanel({ paper: noTradeBody([NIGHT]), filter: { show: "ACTIVE", list: "paper" } });
  try {
    const { page, api } = first;
    assert.match(await page.locator("[data-state=no-paper-trade]").innerText(), /No paper trade yet\.[\s\S]*1 signal came outside them\.[\s\S]*Next check: 14:30 \(Colombo\)\./);
    await shot(page, "no-trade");
    await page.locator("[data-control=paper-show-not-taken]").click();
    assert.equal(await count(page), "Shown: 1 paper record, not taken");
    for (const [value, words] of [[null, /not known now which signals it did not take/], [[], /No signal came so far\./]]) {
      api.paper = noTradeBody(value);
      await press(page, "ACTIVE");
      await page.clock.runFor(76_000); // read again once a minute
      await page.waitForFunction((source) => new RegExp(source).test(document.querySelector(".ps-list").innerText), words.source);
      assert.equal(await page.locator("[data-control=paper-show-not-taken]").count(), 0);
    }
    assert.deepEqual(first.errors, []);
  } finally { await first.page.close(); }
});

test("a paper signal opens with its plan, without stars or a decision; a note given in the Paper record tab is seen here on return", async () => {
  const { page, api, errors, requests } = await openPanel();
  try {
    await page.locator(`.ps-card[data-signal-id="${K.btc}"]`).click();
    assert.match(await page.locator(".ps-detail").innerText(), /BTCUSDT PERP · 1h · R2 Back to the average[\s\S]*LONG · entered · signal candle closed 11 Jan, 16:30 \(Colombo\)/);
    assert.equal(await page.locator(":is(.ps-detail, .ps-side-col) :is(.ps-stars, .ps-decision, [data-choice])").count(), 0);
    await shot(page, "detail-hidden");
    await page.keyboard.press("Escape");
    await page.locator(".ps-watching-table").waitFor();
    await page.locator(`.ps-card[data-signal-id="${K.btc}"]`).click();
    await page.locator("[data-control=open-paper-record]").click();
    await page.locator("#paper-record [data-section]").first().waitFor();
    assert.equal(await page.locator("#panel-paper-record").isVisible(), true);
    // The note is saved there (here: the SYNTHETIC answer simply has it). Back on Charts it is read again at once.
    api.paper = paperBody((b) => Object.assign(b.open_trades[2], { mark: note(true, true, "2027-01-12T08:06:00Z"), can_mark: false }));
    await page.clock.runFor(2_000);
    await page.locator("#tab-charts").click();
    await page.waitForFunction((key) => /−0\.87 USDT/.test(document.querySelector(`.ps-card[data-signal-id="${key}"]`)?.innerText), K.btc);
    assert.match(await page.locator("[data-part=answer]").innerText(), /Saved\. Seen in time: yes\. Would take: yes\./);
    assert.match(await page.locator("[data-part=trade]").innerText(), /Result so far, up to 05:30\s+−0\.87 USDT\s+Price then\s+45,390\.5/);
    assert.ok(requests.every((one) => one.startsWith("GET ")), "nothing is written");
    // A practice signal takes the place of the paper one.
    await page.locator(`.ps-card[data-signal-id="${P(2)}"]`).click();
    assert.equal(await page.locator(".ps-card.is-selected").count(), 1);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("wide and narrow: the cards scroll in their own box, nothing is cut, the page has no sideways scroll", async () => {
  await Promise.all([[1440, 900], [390, 560]].map(async ([width, high]) => {
    const { page, errors } = await openPanel({ width, filter: { show: "ALL" } });
    try {
      const box = await page.locator(".ps-cards").evaluate((node) => ({ high: node.clientHeight, all: node.scrollHeight, wide: node.scrollWidth <= node.clientWidth,
        cut: [...node.querySelectorAll(".ps-card")].filter((card) => card.scrollWidth > card.clientWidth || card.scrollHeight > card.clientHeight + 1).length }));
      assert.ok(box.high <= high && box.high > high - 5 && box.all > box.high, JSON.stringify(box));
      assert.deepEqual([box.wide, box.cut], [true, 0]);
      assert.equal(await panel(page).evaluate((node) => node.scrollWidth <= node.clientWidth), true, `${width}`);
      await page.locator(".ps-cards").focus();
      await page.keyboard.press("End");
      await page.waitForFunction(() => { const node = document.querySelector(".ps-cards"); return node.scrollTop + node.clientHeight >= node.scrollHeight - 2; });
      if (SHOTS) {
        for (const show of ["ACTIVE", "CLOSED", "WIN", "LOSS", "ALL"]) { await press(page, show); await page.locator(".ps-cards").evaluate((node) => { node.scrollTop = 0; }); await shot(page, `${width}-${show.toLowerCase()}`); }
        for (const [name, key] of [["open", K.ada], ["won", K.bnb], ["left", K.busy], ["vt", "vt:ETHUSDT"]]) { await page.locator(`.ps-card[data-signal-id="${key}"]`).click(); await shot(page, `${width}-detail-${name}`); }
      }
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }));
});
