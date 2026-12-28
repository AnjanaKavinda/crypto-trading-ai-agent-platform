// #614 UI Bundle 5b in the browser: served timeframes (B0b), Bookmap v2
// frame time (B1), DOM side ladder alignment (B3). Every API response,
// Binance message and trade below is SYNTHETIC (labelled; not market data
// or real results). No network is used.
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

async function openDesk({ preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single", served = null } = {}) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  const sockets = [];
  const binance = [];
  await page.addInitScript(([value, frame, mode]) => {
    if (sessionStorage.getItem("seeded")) return;
    if (value) localStorage.setItem("spot-research.desk-preferences.v1", value);
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: frame }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    sessionStorage.setItem("seeded", "1");
  }, [preferences ? JSON.stringify(preferences) : null, timeframe, layout]);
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
      return json(createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count }));
    }
    if (url.pathname.endsWith("/strategy-markers") && markers) return json(markers(url));
    if (url.pathname === "/api/research/readiness" && served) return json({ served_intervals: { spot: served, futures: ["1h"] } });
    if (url.pathname.endsWith("/forward/verdicts")) return json({ items: [] });
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  // SYNTHETIC Binance public streams and REST.
  await page.routeWebSocket(/stream\.binance\.com/, (ws) => { sockets.push({ ws, url: ws.url() }); });
  await page.route("https://api.binance.com/**", (route) => {
    const url = new URL(route.request().url());
    binance.push(url.pathname + url.search);
    const json = (body) => route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname.endsWith("/klines")) {
      const interval = url.searchParams.get("interval");
      const ms = { "1m": M, "3m": 3 * M, "5m": 5 * M }[interval] ?? 4 * 3_600_000;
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
const rangeText = (page) => page.locator("#chart-view-range").innerText();

test("B0b: a served interval (5m) is selectable and validated; an unserved one (1M) stays crossed out", async () => {
  const served = ["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w"];
  const { page, requests } = await openDesk({ served, preferences: { mode: "pro", visible: ["ema-20"], signals: false } });
  try {
    await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
    await page.locator("#timeframe-menu > summary").click();
    const five = page.locator('[data-control="interval-menu-5m"]');
    assert.equal(await five.isDisabled(), false);
    assert.equal(await five.getAttribute("data-live"), null, "served: validated, not live-only");
    assert.equal(await page.locator('[data-control="interval-menu-2h"]').isDisabled(), false, "2h enabled when served");
    assert.equal(await page.locator('[data-control="interval-menu-1M"]').isDisabled(), true, "1M is not served");
    await five.click();
    await page.waitForFunction(() => document.querySelector("#timeframe-menu > summary")?.textContent === "5m" || document.querySelector('#timeframe-pills [data-timeframe="5m"]')?.getAttribute("aria-pressed") === "true");
    await page.waitForFunction(() => document.querySelector("#chart-container")?.dataset.liveOnly === "false" && document.querySelector("#chart-container").chartModel?.bars?.length === 60);
    assert.ok(requests.some((request) => request.path.endsWith("/candles") && /timeframe=5m/.test(request.search)), "the 5m snapshot is read from the API");
    assert.equal(await page.locator("#chart-live-only").count(), 0);
    assert.equal(await page.locator("#pro-signals").isDisabled(), false, "validated features stay on");
    assert.equal(await page.evaluate(() => JSON.parse(localStorage.getItem("spot-research.desk-selection.v1")).timeframe), "5m", "shared with the other tabs");
  } finally {
    await page.close();
  }
});

test("B1: Bookmap v2 keeps frames under 33 ms (≥ 30 fps) during a SYNTHETIC message burst; heatmap and bubble canvas, no per-bubble DOM", async () => {
  const { page, requests, sockets } = await openDesk({ layout: "panels" });
  try {
    await page.locator('#of-panels [data-panel="heatmap"]').waitFor();
    await page.locator("#live-chip").click();
    await page.waitForFunction(() => document.querySelector("#live-chip").dataset.state === "SYNCING");
    const main = () => sockets.find((item) => /@depth@100ms/.test(item.url)).ws;
    // SYNTHETIC burst at peak BTC Spot pace: a book diff (60 levels changed) every
    // 100 ms, as @depth@100ms sends, and 30 trades per 100 ms (300 trades/s).
    const send = (data) => main().send(JSON.stringify({ stream: "synthetic", data }));
    let u = 100;
    const burst = async (ticks) => {
      for (let tick = 0; tick < ticks; tick += 1) {
        const time = Date.now();
        const levels = (side) => Array.from({ length: 30 }, (_, i) => [(side === "b" ? 99.5 - i * 0.01 : 100.5 + i * 0.01).toFixed(2), String(((tick * 7 + i * 13) % 50) / 10 + 0.1)]);
        send({ e: "depthUpdate", E: time, U: u + 1, u: u + 2, b: levels("b"), a: levels("a") });
        u += 2;
        for (let k = 0; k < 30; k += 1) send({ e: "aggTrade", p: (100 + Math.sin(tick / 7 + k) * 0.4).toFixed(2), q: String(0.01 + ((tick + k) % 9) / 3), T: time, m: (tick + k) % 2 === 0 });
        await new Promise((resolve) => setTimeout(resolve, 100));
      }
    };
    await burst(10);
    const root = page.locator("#panel-chart-heatmap .bookmap-v2");
    await page.waitForFunction(() => Number(document.querySelector("#panel-chart-heatmap .bookmap-v2")?.dataset.columns ?? 0) > 0);
    const before = await root.evaluate((node) => ({ frames: Number(node.dataset.frames), ticks: Number(node.dataset.ticks), at: performance.now() }));
    await burst(50);
    const after = await root.evaluate((node) => ({ frames: Number(node.dataset.frames), ticks: Number(node.dataset.ticks), at: performance.now(), frameMs: Number(node.dataset.frameMs), bubbles: Number(node.dataset.bubbles), columns: Number(node.dataset.columns) }));
    const seconds = (after.at - before.at) / 1000;
    const drawn = (after.frames - before.frames) / seconds;
    const ticks = (after.ticks - before.ticks) / seconds;
    // ≥ 30 fps: every frame is drawn in under 33 ms. The canvas only redraws
    // when something changed, and the animation frames keep coming during the
    // burst (a lower floor, as the whole suite shares the machine in CI).
    assert.ok(after.frameMs < 33, `average draw ${after.frameMs} ms (${drawn.toFixed(1)} drawn/s, ${ticks.toFixed(1)} frames/s)`);
    assert.ok(ticks >= 20, `${ticks.toFixed(1)} animation frames per second during the burst`);
    assert.ok(drawn >= 5, `${drawn.toFixed(1)} redraws per second while the data changes`);
    assert.ok(after.columns > 0 && after.bubbles > 0, "heatmap columns and trade bubbles drawn");
    assert.equal(await page.locator("#panel-chart-heatmap canvas").count(), 2, "the heatmap and the bubble layer over it");
    assert.equal(await page.locator("#panel-chart-heatmap circle, #panel-chart-heatmap .trade-bubble").count(), 0, "bubbles are on the canvas, not DOM nodes");
    assert.match(await page.locator("#panel-chart-heatmap .bm-note").innerText(), /Live view — not evidence[\s\S]*History needs the recorder \(OF5\)/);
    // Presets, Live/Center, grouping, contrast/brightness and ramp are there.
    for (const control of ["bookmap-preset-scalp", "bookmap-preset-bookmap", "bookmap-preset-swing", "bookmap-live", "bookmap-center", "bookmap-group-1", "bookmap-group-5", "bookmap-group-10", "bookmap-contrast", "bookmap-brightness", "bookmap-ramp"]) {
      assert.equal(await page.locator(`[data-control="${control}"]`).count(), 1, control);
    }
    // #663 K12: the window is the preset from the moment of connecting (Bookmap 15m).
    assert.equal(Number(await root.getAttribute("data-window-seconds")), Number(await root.getAttribute("data-preset") === "scalp" ? 120 : await root.getAttribute("data-preset") === "swing" ? 3600 : 900));
    assert.ok(requests.every((request) => request.method === "GET"), "nothing is sent to the backend");
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("B3: the DOM bar at price P is drawn at the price axis's y for P; power % adds up to 100; tool-rail toggle", async () => {
  const { page, sockets, requests } = await openDesk({ count: 60 });
  try {
    await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
    await page.locator("#live-chip").click();
    await page.waitForFunction(() => ["SYNCING", "LIVE"].includes(document.querySelector("#live-chip").dataset.state));
    const main = () => sockets.find((item) => /@depth@100ms/.test(item.url)).ws;
    const send = (data) => main().send(JSON.stringify({ stream: "synthetic", data }));
    // SYNTHETIC book and trades around the fixture's prices (about 100).
    // (Deep enough to span a fair part of the visible range, so the main chart keeps the ladder: #631 R0.2.)
    send({ e: "depthUpdate", E: Date.now(), U: 101, u: 102, b: [["99.98", "2"], ["99.97", "1"], ["98.2", "1"]], a: [["100.02", "4"], ["101.8", "1"]] });
    send({ e: "aggTrade", p: "100.01", q: "3", T: Date.now(), m: false });
    send({ e: "aggTrade", p: "99.99", q: "1", T: Date.now(), m: true });
    await page.waitForFunction(() => (document.querySelector("#chart-container .dom-ladder-strip")?.ladder?.rows?.length ?? 0) >= 3, null, { timeout: 15000 });
    const check = await page.evaluate(() => {
      const target = document.querySelector("#chart-container");
      const canvas = target.querySelector(".dom-ladder-strip");
      const { rows } = canvas.ladder;
      const bid = rows.find((row) => row.side === "bid" && Math.abs(row.low - 99.98) < 1e-9);
      const stage = target.querySelector(".lw-stage").getBoundingClientRect();
      const pane = target.querySelector(".lw-root").getBoundingClientRect();
      return {
        barTop: bid.y, barBottom: bid.y + bid.height,
        axisTop: target.priceToY(99.99), axisBottom: target.priceToY(99.98),
        canvasTop: canvas.getBoundingClientRect().top - pane.top,
        canvasRight: canvas.getBoundingClientRect().right - stage.left,
        sides: rows.map((row) => row.side),
      };
    });
    assert.ok(Math.abs(check.barTop - check.axisTop) < 0.01 && Math.abs(check.barBottom - check.axisBottom) < 0.01, JSON.stringify(check));
    assert.ok(Math.abs(check.canvasTop) < 1, "the strip shares the price pane's top");
    assert.deepEqual([...new Set(check.sides)], ["ask", "bid"], "asks above, bids below");
    // Power bars: totals and % that add up to 100, N shown and adjustable.
    const power = page.locator("#chart-container .dom-power");
    await page.waitForFunction(() => document.querySelector("#chart-container .dom-power .power-row")?.dataset.bid);
    for (const row of await power.locator(".power-row").all()) {
      assert.equal(Number(await row.getAttribute("data-bid")) + Number(await row.getAttribute("data-ask")), 100);
    }
    // #631 R0.1, as amended by Bundle 13b: the two bars sit above the DOM-at-price
    // column (BOOK / AGGR, with the size unit); "more" still opens the totals, N and T&S.
    assert.match(await page.locator("#chart-container .dom-ladder-power").innerText(), /BOOK[\s\S]*AGGR[\s\S]*buy 75% 25% sell[\s\S]*sizes in BTC/);
    await power.locator('[data-control="power-more"]').click();
    assert.match(await power.innerText(), /Near-book power[\s\S]*Aggressive power[\s\S]*buy 3\.0 75%[\s\S]*sell 1\.0 25%/);
    assert.equal(await power.locator('[data-control="power-ticks"]').inputValue(), "10");
    assert.equal(await power.locator('[data-control="ladder-tape"]').count(), 1, "a T&S button");
    // The tool-rail toggle hides it (remembered) and frees the strip.
    const toggle = page.locator('#drawing-tools [data-control="toggle-dom-ladder"]');
    assert.equal(await toggle.getAttribute("aria-pressed"), "true");
    await toggle.click();
    await page.waitForFunction(() => !document.querySelector("#chart-container .dom-ladder-strip"));
    assert.equal(await page.evaluate(() => localStorage.getItem("spot-research.dom-ladder.v1")), "off");
    assert.ok(requests.every((request) => request.method === "GET"), "nothing is sent to the backend");
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("B4: Bookmap symbol tabs list the approved research symbols and switch the desk's symbol", async () => {
  const { page } = await openDesk({ layout: "panels" });
  try {
    await page.locator('#of-panels [data-panel="heatmap"]').waitFor();
    const tabs = page.locator("#panel-chart-heatmap .bm-tabs [role=tab]");
    await page.waitForFunction(() => document.querySelectorAll("#panel-chart-heatmap .bm-tabs [role=tab]").length === 5);
    assert.deepEqual(await tabs.allInnerTexts(), ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT", "XRP/USDT"]);
    assert.equal(await page.locator('[data-control="bookmap-tab-BTC-USDT-SPOT"]').getAttribute("aria-selected"), "true");
    await page.locator('[data-control="bookmap-tab-ETH-USDT-SPOT"]').click();
    await page.waitForFunction(() => document.querySelector('[data-control="bookmap-tab-ETH-USDT-SPOT"]')?.getAttribute("aria-selected") === "true");
    assert.equal(await page.evaluate(() => JSON.parse(localStorage.getItem("spot-research.desk-selection.v1")).instrumentId), "ETH-USDT-SPOT");
    assert.match(await page.locator("#symbol-button").innerText(), /ETH/);
  } finally {
    await page.close();
  }
});
