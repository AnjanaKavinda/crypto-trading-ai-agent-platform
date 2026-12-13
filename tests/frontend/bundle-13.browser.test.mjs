// UI Bundle 13 in the browser: footprint chart type and panel, DOM at price,
// VP since connect, the VP toggle and the live-off "Needs book" state. Every
// API response, Binance message and trade below is SYNTHETIC (labelled; not
// market data or real results). No network is used.
import assert from "node:assert/strict";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { quietAutoRefresh } from "./browser-defaults.mjs";
import { createSnapshot } from "./spot-fixture.mjs";
import { chartModel } from "./chart-model.mjs";

const require = createRequire(new URL("../../apps/web/package.json", import.meta.url));
const { chromium } = require("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";
const COINS = [["BTC-USDT-SPOT", "BTCUSDT"], ["ETH-USDT-SPOT", "ETHUSDT"], ["BNB-USDT-SPOT", "BNBUSDT"], ["SOL-USDT-SPOT", "SOLUSDT"], ["XRP-USDT-SPOT", "XRPUSDT"]];
const M = 60_000;

let server;
let origin;
let browser;
test.before(async () => {
  server = createServer(async (request, response) => {
    try {
      const raw = new URL(request.url, "http://localhost").pathname;
      const pathname = raw === "/" ? "/index.html" : raw;
      const path = resolve(root, "." + pathname);
      const rel = relative(root, path);
      if (rel.startsWith(".." + sep) || rel === "..") throw new Error("outside root");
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
test.after(async () => {
  await browser?.close();
  server?.close();
});

async function openDesk({ preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single", served = null, verdicts = { items: [] }, market = "spot", futures = null, width = 1440, height = 900, autoRefresh = "off", snapshot = null } = {}) {
  const page = await browser.newPage({ viewport: { width, height } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  const sockets = [];
  const binance = [];
  await page.addInitScript(([value, frame, mode, chosen, auto]) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-market.v1", chosen);
    localStorage.setItem("spot-research.auto-refresh.v1", auto);
    if (value) localStorage.setItem("spot-research.desk-preferences.v1", value);
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: frame }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    sessionStorage.setItem("seeded", "1");
  }, [preferences ? JSON.stringify(preferences) : null, timeframe, layout, market, autoRefresh]);
  await page.route(`${API}/**`, (route) => {
    const request = route.request();
    const url = new URL(request.url());
    requests.push({ method: request.method(), path: url.pathname, search: url.search });
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname.endsWith("/symbols")) {
      return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: COINS.map(([instrument_id, symbol]) => ({ instrument_id, symbol, venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" })) });
    }
    if (url.pathname.endsWith("/candles")) {
      const instrumentId = url.pathname.split("/").at(-2);
      const body = createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count });
      return json(snapshot ? snapshot(body) : body);
    }
    if (url.pathname.endsWith("/strategy-markers") && markers) return json(markers(url));
    if (url.pathname === "/api/research/readiness" && served) return json({ served_intervals: { spot: served, futures: ["1h"] } });
    if (url.pathname.endsWith("/forward/verdicts")) return json(verdicts);
    if (url.pathname.startsWith("/api/research/futures/") && futures) return futures(url, json);
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  // SYNTHETIC Binance public streams and REST.
  await page.routeWebSocket(/stream\.binance\.com/, (ws) => { sockets.push({ ws, url: ws.url() }); });
  // SYNTHETIC Spot and Futures REST (api. and fapi.binance.com): no network.
  await page.route(/^https:\/\/f?api\.binance\.com\//, (route) => {
    const url = new URL(route.request().url());
    binance.push(url.pathname + url.search);
    const json = (body) => route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname.endsWith("/klines")) {
      const interval = url.searchParams.get("interval");
      const ms = { "1m": M, "3m": 3 * M, "5m": 5 * M, "1h": 60 * M }[interval] ?? 4 * 3_600_000;
      const last = Math.floor(Date.now() / ms) * ms;
      return json(Array.from({ length: 20 }, (_, i) => {
        const t = last - (19 - i) * ms;
        const open = 100 + i * 0.1;
        return [t, String(open), String(open + 0.5), String(open - 0.5), String(open + 0.2), "3", t + ms - 1];
      }));
    }
    return json({ lastUpdateId: 100, bids: [["99.5", "2"]], asks: [["100.5", "3"]] });
  });
  await page.goto(`${origin}/${hash}`);
  return { page, requests, sockets, binance };
}
const BM = "#panel-chart-heatmap .bookmap-v2";

// SYNTHETIC OF2 body shaped like GET /api/research/futures/{symbol} (not market data).
const H = 3_600_000;
function futuresBody(symbol = "BTCUSDT", interval = "4h", count = 30) {
  const step = interval === "1h" ? H : 4 * H;
  // SYNTHETIC: the research data ends at the last closed candle before now.
  const start = Math.floor(Date.now() / step) * step - count * step;
  const iso = (ms) => new Date(ms).toISOString().replace(".000Z", "Z");
  const candle = (i, base = 100) => ({ open_time: iso(start + i * step), close_time: iso(start + (i + 1) * step), open: String(base + i * 0.1), high: String(base + i * 0.1 + 0.6), low: String(base + i * 0.1 - 0.4), close: String(base + i * 0.1 + 0.2), volume: "12.5" });
  return {
    label: "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER", symbol, market: "usdm", research_only: true, temporal_context: "RESEARCH_SNAPSHOT", interval,
    window: { start: iso(start), end: iso(start + count * step), limit: 500 },
    perp_candles: Array.from({ length: count }, (_, i) => candle(i)),
    premium_index: Array.from({ length: count }, (_, i) => ({ ...candle(i, 0), open: "0.0001", high: "0.0002", low: "0.00005", close: "0.00012", volume: "0" })),
    funding: [{ funding_time: iso(start + 8 * H), funding_rate: "0.00010000" }, { funding_time: iso(start + 16 * H), funding_rate: "-0.00002500" }],
    funding_interval_ms: 8 * H, mark_candles: null, mark_unavailable_reason: "MARK_FILE_NOT_FETCHED (fetch with --include-mark)",
    provenance: ["klines", "premium", "funding"].map((dataset, i) => ({ dataset, interval, venue: "BINANCE-USDM", fetched_at: `2026-12-0${5 + i}T10:00:00Z` })),
    authority: { qualification_authorized: false, approval_authorized: false, execution_authorized: false },
  };
}
const problem = (status, code, detail) => (url, json) => json({ code, title: "Futures research data unavailable", detail }, status);

// SYNTHETIC Futures API: data for 1h and 4h only; any other interval has no file (404), as on the owner's machine.
const futuresApi = (url, json) => (["1h", "4h"].includes(url.searchParams.get("interval"))
  ? json(futuresBody(url.pathname.split("/").at(-1), url.searchParams.get("interval"), 120))
  : problem(404, "FUTURES_DATA_NOT_FOUND", "A required E11a research file is missing; nothing is served.")(url, json));
// SYNTHETIC live book and trades around the fixtures' prices (about 100).
async function liveOn(page, sockets) {
  await page.locator("#live-chip").click();
  await page.waitForFunction(() => ["SYNCING", "LIVE"].includes(document.querySelector("#live-chip").dataset.state));
  const ws = () => sockets.find((item) => /@depth@100ms/.test(item.url))?.ws;
  await page.waitForFunction(() => true);
  for (let wait = 0; wait < 50 && !ws(); wait += 1) await new Promise((resolve) => setTimeout(resolve, 100));
  const send = (data) => ws().send(JSON.stringify({ stream: "synthetic", data }));
  // The first update covers the snapshot (100) for Spot and Futures; later ones chain pu.
  send({ e: "depthUpdate", E: Date.now(), U: 99, u: 102, pu: 98, b: [["99.98", "2"], ["99.97", "1"], ["98.2", "1"]], a: [["100.02", "4"], ["101.8", "1"]] });
  for (let k = 0; k < 6; k += 1) send({ e: "aggTrade", p: (100 + (k % 3) * 0.01).toFixed(2), q: String(0.5 + k / 10), T: Date.now(), m: k % 2 === 0 });
  return send;
}
const rangeOf = (text) => { const [, from, to] = text.match(/Showing candles (\d+)–(\d+)/); return { from: Number(from), to: Number(to), count: Number(to) - Number(from) + 1 }; };
const bm = (page) => page.locator(BM).evaluate((node) => ({ ...node.dataset, height: node.querySelector("canvas").height }));

async function trade(send, n = 30, spread = 0.03) {
  for (let k = 0; k < n; k += 1) {
    send({ e: "aggTrade", p: (100 + Math.sin(k) * spread).toFixed(2), q: String(0.2 + (k % 5) * 0.4), T: Date.now(), m: k % 2 === 0 });
    send({ e: "depthUpdate", E: Date.now(), U: 103 + 2 * k, u: 104 + 2 * k, pu: 102 + 2 * k, b: [["99.98", String(2 + (k % 3))], ["99.9", "0.5"], ["99.5", "1.5"], ["99.2", "2"]], a: [["100.02", String(4 + (k % 2))], ["100.1", "0.7"], ["100.5", "1.2"], ["100.8", "2"]] });
    await new Promise((resolve) => setTimeout(resolve, 60));
  }
}

// SYNTHETIC: feed the depth socket opened after `from` (a reconnect opens new sockets).
async function newestSender(page, sockets, from) {
  let ws = null;
  for (let wait = 0; wait < 80 && !ws; wait += 1) {
    ws = sockets.slice(from).find((item) => /@depth@100ms/.test(item.url))?.ws ?? null;
    if (!ws) await page.waitForTimeout(100);
  }
  assert.ok(ws, "the live view opened a depth stream");
  const send = (data) => ws.send(JSON.stringify({ stream: "synthetic", data }));
  send({ e: "depthUpdate", E: Date.now(), U: 99, u: 102, pu: 98, b: [["99.98", "2"]], a: [["100.02", "4"]] });
  return send;
}
const errorsOf = (page) => { const errors = []; page.on("pageerror", (error) => errors.push(error.message)); return errors; };
const fpInfo = (page, selector) => page.evaluate((selector) => {
  const root = document.querySelector(selector);
  const layer = root?.querySelector(".footprint-layer");
  const vp = root?.querySelector(".footprint-profile");
  const cells = [...(root?.querySelectorAll(".footprint-cell") ?? [])];
  return {
    bucket: Number(layer?.dataset.bucket), cells: cells.length, traded: cells.reduce((sum, n) => sum + Number(n.dataset.bid) + Number(n.dataset.ask), 0),
    poc: root?.querySelectorAll(".footprint-cell.footprint-poc").length ?? 0, va: root?.querySelectorAll(".footprint-va").length ?? 0,
    borders: root?.querySelectorAll(".footprint-border").length ?? 0, connected: root?.querySelector(".since-connect-label")?.textContent ?? null,
    before: root?.querySelector('[data-reason="before-connect"]')?.textContent ?? null,
    vp: vp ? { label: vp.querySelector(".footprint-vp-label")?.textContent, volume: [...vp.querySelectorAll(".footprint-vp-bin")].reduce((sum, n) => sum + Number(n.dataset.volume), 0), poc: Number(vp.dataset.poc), tags: [...vp.querySelectorAll(".footprint-vp-tag")].map((n) => n.textContent) } : null,
    ladderStep: Number(root?.querySelector(".dom-ladder-strip")?.dataset.step), ladderRows: Number(root?.querySelector(".dom-ladder-strip")?.dataset.rows ?? 0),
  };
}, selector);

// Item 1 + 2 + 3 + 4: the footprint chart type in Single view (Futures 1h).
test("Bundle 13: Single footprint (Futures 1h): cells only from real trades since connect, POC / value area / border, connected line, before-connect label; ladder grouped to its rows; VP since connect follows the VP toggle", async () => {
  const { page, sockets, requests } = await openDesk({ market: "futures", timeframe: "1h", futures: futuresApi, width: 1440, preferences: { mode: "pro", visible: ["volume-profile"], volume: false, signals: false, chartStyle: "footprint" } });
  const errors = errorsOf(page);
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length >= 120);
    assert.equal(await page.locator("#chart-type-menu > summary").innerText(), "Footprint");
    // Live view off: no cells, nothing estimated; the ladder says "Needs book".
    assert.equal((await fpInfo(page, "#chart-container")).cells, 0);
    assert.equal(await page.locator("#chart-container .footprint-live-label").textContent(), "Footprint: turn on Live view — cells are drawn from real trades since connect (never estimated)");
    const send = await liveOn(page, sockets);
    await trade(send, 30, 0.3);
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .footprint-cell").length > 0, null, { timeout: 15000 });
    await page.waitForFunction(() => document.querySelector("#chart-container .footprint-profile .footprint-vp-bin"));
    const info = await fpInfo(page, "#chart-container");
    assert.ok(info.poc >= 1 && info.va >= 1 && info.borders >= 1, JSON.stringify(info));
    assert.match(info.connected, /^connected \d\d:\d\d UTC$/);
    assert.equal(await page.locator("#chart-container .footprint-live-label").textContent(), "Footprint — Live view — not evidence · cells = real trades since connect");
    assert.match(info.before, /before connect — no trades recorded,.*so no footprint \(never estimated\)/);
    assert.equal(info.vp.label, "VP since connect");
    assert.deepEqual(info.vp.tags.sort(), ["POC", "VAH", "VAL"]);
    assert.ok(Math.abs(info.vp.volume - info.traded) < 1e-9, `the profile is exactly the traded volume on screen: ${info.vp.volume} vs ${info.traded}`);
    assert.equal(info.ladderStep, info.bucket, "the DOM ladder groups to the footprint's rows");
    assert.ok(info.ladderRows > 0);
    // About 15 candles on entering the footprint.
    const shown = await page.locator("#chart-container").evaluate((node) => node.querySelector(".chart-toolbar")?.textContent ?? "");
    const [, from, to] = shown.match(/Showing candles (\d+)–(\d+)/);
    assert.ok(Number(to) - Number(from) + 1 >= 12 && Number(to) - Number(from) + 1 <= 18, shown);
    // Item 4: the VP toggle uses the indicator state.
    assert.equal(await page.locator("#vp-toggle").getAttribute("aria-pressed"), "true");
    await page.locator("#vp-toggle").click();
    await page.waitForFunction(() => !document.querySelector("#chart-container .footprint-profile"));
    assert.equal(await page.locator("#vp-toggle").getAttribute("aria-pressed"), "false");
    assert.ok(!JSON.parse(await page.evaluate(() => localStorage.getItem("spot-research.desk-preferences.v1"))).visible.includes("volume-profile"));
    await page.locator("#vp-toggle").click();
    await page.waitForFunction(() => document.querySelector("#chart-container .footprint-profile"));
    assert.ok(requests.every((request) => request.method === "GET"), "nothing is sent");
    assert.deepEqual(errors, []);
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

// Found while reproducing (CONFIRMED): live view on in 3 panels, then Spot → Futures:
// the footprint panel's DOM ladder kept reading a removed chart ("reading 'timeScale'"),
// every live frame threw and the panels stayed on "turn on the live view".
test("Bundle 13: 3 panels, live on, Spot → Futures: no page error; the Futures footprint panel draws cells and the VP since connect", async () => {
  const { page, sockets } = await openDesk({ layout: "panels", timeframe: "1h", futures: futuresApi, width: 1440, preferences: { mode: "pro", visible: ["ema-20", "volume-profile"], volume: false, signals: false } });
  const errors = errorsOf(page);
  try {
    await page.locator('#of-panels [data-panel="footprint"]').waitFor();
    const send = await liveOn(page, sockets);
    await trade(send, 10, 0.3);
    await page.waitForFunction(() => document.querySelector("#panel-chart-footprint .dom-ladder-strip:not([hidden])"), null, { timeout: 15000 });
    const before = sockets.length;
    await page.locator('#of-market [data-market="futures"]').click();
    // The live view reconnects on the Futures streams (SYNTHETIC).
    await trade(await newestSender(page, sockets, before), 30, 0.3);
    assert.deepEqual(errors.filter((message) => /timeScale/.test(message)), [], "no destroyed-chart reads");
    await page.waitForFunction(() => document.querySelectorAll("#panel-chart-footprint .footprint-cell").length > 0, null, { timeout: 15000 });
    const info = await fpInfo(page, "#panel-chart-footprint");
    assert.equal(info.vp?.label, "VP since connect");
    // Item 3: the note names the indicators not drawn on the live panels.
    assert.match(await page.locator("#panel-chart-liquidation .legend-not-drawn").innerText(), /^Not drawn on live panels: .+\. The full set is in Single view\.$/);
  } finally {
    await page.close();
  }
});

// Item 2, live view off: "Needs book", BOOK / AGGR "—", a Live view button; no stale bars.
test("Bundle 13: live view off: the DOM ladder says Needs book with BOOK / AGGR —; its Live view button connects; the Bookmap's power box is not left stale", async () => {
  const { page, sockets } = await openDesk({ timeframe: "4h" });
  const errors = errorsOf(page);
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length > 0);
    const needs = page.locator("#chart-container .dom-power-needs");
    await needs.waitFor();
    assert.match(await needs.innerText(), /DOM ladder at price[\s\S]*Needs book[\s\S]*Turn on Live view to draw the book at price\./);
    assert.deepEqual(await needs.locator(".power-percent").allInnerTexts(), ["—", "—"]);
    assert.equal(await needs.locator(".power-meter:visible").count(), 0, "no empty bars");
    await needs.locator('[data-control="power-live"]').click();
    await page.waitForFunction(() => ["SYNCING", "LIVE"].includes(document.querySelector("#live-chip").dataset.state));
    await page.waitForFunction(() => !document.querySelector("#chart-container .dom-power-needs"));
    await page.locator("#live-chip").click();
    // The Bookmap panel: live on with a book, then off: "—", not the last values.
    await page.getByRole("button", { name: "3 panels", exact: true }).click();
    await page.locator('#of-panels [data-panel="heatmap"]').waitFor();
    const before = sockets.length;
    await page.locator("#live-chip").click();
    await trade(await newestSender(page, sockets, before), 12, 0.03);
    const power = page.locator("#panel-chart-heatmap .dom-power");
    await page.waitForFunction(() => /\d+\/\d+/.test(document.querySelector("#panel-chart-heatmap .dom-power .power-percent")?.textContent ?? ""), null, { timeout: 15000 });
    await page.locator("#live-chip").click();
    await page.waitForFunction(() => document.querySelector("#panel-chart-heatmap .dom-power")?.dataset.needsBook === "true", null, { timeout: 10000 });
    assert.deepEqual(await power.locator(".power-percent").allInnerTexts(), ["—", "—"]);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

// #696 review: Reset and the price-scale buttons redraw with the toolbar's
// preferences; they must keep the footprint (they used to fall back to candles).
test("Bundle 13 (#696 review): Single footprint: Reset and Auto / Log / % keep the footprint, live view off and on", async () => {
  const { page, sockets } = await openDesk({ market: "futures", timeframe: "1h", futures: futuresApi, width: 1440, preferences: { mode: "pro", visible: [], volume: false, signals: false, chartStyle: "footprint" } });
  const errors = errorsOf(page);
  const action = (name) => page.locator(`#chart-container [data-chart-action="${name}"]`).click();
  const footprintShown = () => page.evaluate(() => Boolean(document.querySelector("#chart-container .footprint-live-label")));
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container .footprint-live-label"));
    // Live view off: nothing else redraws the chart after the click.
    for (const name of ["reset", "scale-log", "scale-percent", "scale-auto"]) {
      await action(name);
      await page.waitForTimeout(300);
      assert.equal(await footprintShown(), true, `live off: still the footprint after ${name}`);
    }
    assert.equal(await page.locator("#chart-type-menu > summary").innerText(), "Footprint");
    const send = await liveOn(page, sockets);
    await trade(send, 20, 0.3);
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .footprint-cell").length > 0, null, { timeout: 15000 });
    for (const name of ["reset", "scale-log", "scale-auto"]) {
      await action(name);
      await page.waitForTimeout(300);
      assert.ok(await page.locator("#chart-container .footprint-cell").count() > 0, `live on: footprint cells kept after ${name}`);
    }
    assert.deepEqual(errors, []);
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

// Bundle 13b (live check of #696): the Single footprint keeps its DOM-at-price
// column, so the live book arriving never puts the latest candle's cells under
// the ladder; BOOK / AGGR are two labelled bars above the column; live view off
// shows the "Needs book" card in the column.
test("Bundle 13b: Single footprint: column reserved (cells clear of the ladder after connect), BOOK / AGGR bars with the size unit, Needs book card when off", async () => {
  const { page, sockets } = await openDesk({ market: "futures", timeframe: "1h", futures: futuresApi, width: 1440, preferences: { mode: "pro", visible: [], volume: false, signals: false, chartStyle: "footprint" } });
  const errors = errorsOf(page);
  try {
    const card = page.locator("#chart-container .dom-ladder-needs");
    await card.waitFor();
    assert.match(await card.innerText(), /Needs book[\s\S]*Turn on Live view to draw the book at price\.[\s\S]*BOOK[\s\S]*—[\s\S]*AGGR[\s\S]*—/);
    assert.equal(await page.locator("#chart-container .dom-power-needs").count(), 0, "one Needs book (in the column), not the strip too");
    const rangeBefore = await page.locator("#chart-container .chart-view-range").innerText();
    await card.locator('[data-control="column-live"]').click();
    await page.waitForFunction(() => ["SYNCING", "LIVE"].includes(document.querySelector("#live-chip").dataset.state));
    const ws = () => sockets.find((item) => /@depth@100ms/.test(item.url))?.ws;
    for (let wait = 0; wait < 50 && !ws(); wait += 1) await page.waitForTimeout(100);
    const send = (data) => ws().send(JSON.stringify({ stream: "synthetic", data }));
    send({ e: "depthUpdate", E: Date.now(), U: 99, u: 102, pu: 98, b: [["99.98", "2"]], a: [["100.02", "4"]] });
    await trade(send, 25, 0.3);
    await page.waitForFunction(() => document.querySelector("#chart-container .dom-ladder-strip:not([hidden])") && document.querySelectorAll("#chart-container .footprint-cell").length > 0, null, { timeout: 15000 });
    await page.waitForFunction(() => /\d+%/.test(document.querySelector("#chart-container .dom-ladder-power")?.textContent ?? ""), null, { timeout: 10000 });
    assert.equal(await card.count(), 0, "the card goes once the book is live");
    const column = await page.locator("#chart-container .dom-ladder-power").innerText();
    assert.match(column, /BOOK[\s\S]*bid \d+% \d+% ask[\s\S]*AGGR[\s\S]*buy \d+% \d+% sell[\s\S]*sizes in BTC/);
    // The view did not jump, and every cell ends left of the ladder column.
    const shown = (text) => { const [, from, to] = text.match(/Showing candles (\d+)–(\d+)/); return Number(to) - Number(from) + 1; };
    const after = shown(await page.locator("#chart-container .chart-view-range").innerText());
    assert.ok(Math.abs(after - shown(rangeBefore)) <= 1, `zoom kept: ${shown(rangeBefore)} → ${after} candles`);
    const geometry = await page.evaluate(() => ({
      ladder: document.querySelector("#chart-container .dom-ladder-strip").getBoundingClientRect().left,
      cells: Math.max(...[...document.querySelectorAll("#chart-container .footprint-cell")].map((node) => node.getBoundingClientRect().right)),
    }));
    assert.ok(geometry.cells <= geometry.ladder + 0.5, `cells end at ${geometry.cells}, ladder starts at ${geometry.ladder}`);
    // Disconnected again: the bars show "—" in the card, nothing stale.
    await page.locator("#live-chip").click();
    await card.waitFor();
    assert.deepEqual(await card.locator(".column-power-text").allInnerTexts(), ["—", "—"]);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

// Polish #3: while the DOM ladder strip shows inside the plot, the axis tags
// keep their value on the price axis but not the in-pane name box over the
// strip (the legend names them); with the ladder gone the names return.
test("Polish: Single footprint with EMA 20: the ladder strip hides the in-pane tag names, live off restores them", async () => {
  const { page, sockets } = await openDesk({ market: "futures", timeframe: "1h", futures: futuresApi, width: 1440, preferences: { mode: "pro", visible: ["ema-20"], volume: false, signals: false, chartStyle: "footprint" } });
  const errors = errorsOf(page);
  const names = () => page.locator("#chart-container").getAttribute("data-tag-names");
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container")?.dataset.tagNames === "axis");
    await page.locator("#chart-container .dom-ladder-needs [data-control=\"column-live\"]").click();
    const ws = () => sockets.find((item) => /@depth@100ms/.test(item.url))?.ws;
    for (let wait = 0; wait < 50 && !ws(); wait += 1) await page.waitForTimeout(100);
    const send = (data) => ws().send(JSON.stringify({ stream: "synthetic", data }));
    send({ e: "depthUpdate", E: Date.now(), U: 99, u: 102, pu: 98, b: [["99.98", "0.00018"]], a: [["100.02", "4"]] });
    await trade(send, 25, 0.3);
    await page.waitForFunction(() => document.querySelector("#chart-container .dom-ladder-strip:not([hidden])"), null, { timeout: 15000 });
    await page.waitForFunction(() => document.querySelector("#chart-container").dataset.tagNames === "legend");
    await page.locator("#live-chip").click();
    await page.waitForFunction(() => !document.querySelector("#chart-container .dom-ladder-strip:not([hidden])"));
    await page.waitForFunction(() => document.querySelector("#chart-container").dataset.tagNames === "axis");
    assert.equal(await names(), "axis");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

// Bundle 13b addendum (item 4): the Single footprint keeps the indicators that
// read on a footprint and names the hidden ones; never hidden silently.
test("Bundle 13b: Single footprint keeps MAs, VWAP, Bollinger and the Volume / RSI / ATR panes; names the hidden ones; Candlesticks draws them all", async () => {
  const visible = ["ema-20", "vwap", "bollinger-bands-20", "rsi-14", "atr-14", "supertrend", "stochastic-14-3"];
  const { page } = await openDesk({ market: "futures", timeframe: "1h", futures: futuresApi, width: 1440, preferences: { mode: "pro", visible, volume: true, signals: false, chartStyle: "footprint" } });
  const errors = errorsOf(page);
  const model = () => page.evaluate(() => {
    const c = document.querySelector("#chart-container");
    return { overlays: c.chartModel.overlays.map((o) => o.className ?? o.key), panes: c.chartModel.panes.map((p) => p.id), layer: Boolean(c.querySelector(".footprint-layer")),
      hidden: c.querySelector(".legend-footprint-hidden")?.textContent ?? null };
  });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container .footprint-layer") && document.querySelector("#chart-container")?.chartModel?.panes?.length);
    const fp = await model();
    assert.ok(fp.layer);
    for (const name of ["ema-20", "vwap", "bollinger"]) assert.ok(fp.overlays.some((key) => String(key).includes(name)), `${name} kept: ${fp.overlays}`);
    assert.ok(!fp.overlays.some((key) => /supertrend/.test(key)), "Supertrend hidden on the footprint");
    assert.deepEqual(fp.panes.filter((id) => ["volume", "rsi-14", "atr-14"].includes(id)).sort(), ["atr-14", "rsi-14", "volume"]);
    assert.ok(!fp.panes.some((id) => /stoch/.test(id)), "Stochastic hidden on the footprint");
    assert.equal(fp.hidden, "2 indicators hidden in Footprint view — switch to Candlesticks to see them: Stochastic / Stoch RSI, Supertrend");
    // Candlesticks: all of them, no footprint note.
    await page.locator("#chart-type-menu > summary").click();
    await page.locator('[data-control="style-menu-candles"]').click();
    await page.waitForFunction(() => !document.querySelector("#chart-container .footprint-layer"));
    const candles = await model();
    // (Stochastic is backend-only: on Futures research data the existing note says it is not drawn.)
    assert.ok(candles.overlays.some((key) => /supertrend/.test(key)), JSON.stringify(candles));
    assert.equal(candles.hidden, null);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

// #707 follow-up (option A): the footprint's readable zoom follows width
// changes and new candles only until the user moves it; after a pan it stays.
test("Footprint re-fit: untouched, a width change re-fits to readable candles (latest at the right); after a pan, it does not re-fit", async () => {
  const { page } = await openDesk({ market: "futures", timeframe: "1h", futures: futuresApi, width: 1440, preferences: { mode: "pro", visible: [], volume: false, signals: false, chartStyle: "footprint" } });
  const errors = errorsOf(page);
  const range = async () => {
    const text = await page.locator("#chart-container .chart-view-range").innerText();
    const [, from, to, of] = text.match(/Showing candles (\d+)–(\d+) of (\d+)/).map(Number);
    return { from, to, of, count: to - from + 1 };
  };
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container .footprint-layer"));
    await page.waitForTimeout(400);
    const wide = await range();
    // Untouched: narrower window → re-fitted (fewer candles), the latest still at the right.
    await page.setViewportSize({ width: 1100, height: 900 });
    await page.waitForFunction((count) => {
      const match = document.querySelector("#chart-container .chart-view-range")?.textContent.match(/Showing candles (\d+)–(\d+)/);
      return match && Number(match[2]) - Number(match[1]) + 1 < count;
    }, wide.count, { timeout: 10000 });
    const narrow = await range();
    assert.equal(narrow.to, narrow.of, "the latest candle stays at the right");
    // After a pan (toolbar ◀), a width change keeps the user's range.
    await page.locator('#chart-container [data-chart-action="pan-left"]').click();
    await page.waitForTimeout(300);
    const panned = await range();
    assert.ok(panned.to < panned.of, "panned back");
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForTimeout(800);
    const after = await range();
    assert.ok(after.from <= panned.from && after.to < after.of, `no re-fit after the pan: ${JSON.stringify({ panned, after })}`);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});
