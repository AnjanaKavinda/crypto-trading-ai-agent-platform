// UI Bundle 4 part 1 (#585): Indicators dialog, timeframe menu and live view states.
import assert from "node:assert/strict";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { createSnapshot } from "./spot-fixture.mjs";

const require = createRequire(new URL("../../apps/web/package.json", import.meta.url));
const { chromium } = require("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";
const COINS = [["BTC-USDT-SPOT", "BTCUSDT"], ["ETH-USDT-SPOT", "ETHUSDT"], ["BNB-USDT-SPOT", "BNBUSDT"], ["SOL-USDT-SPOT", "SOLUSDT"], ["XRP-USDT-SPOT", "XRPUSDT"]];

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
  browser = await chromium.launch({ headless: true });
});
test.after(async () => {
  await browser?.close();
  server?.close();
});

// SYNTHETIC API responses (labelled synthetic; not market data or real results).
async function openDesk({ preferences } = {}) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  if (preferences) {
    await page.addInitScript((value) => {
      if (sessionStorage.getItem("seeded")) return;
      localStorage.setItem("spot-research.desk-preferences.v1", value);
      sessionStorage.setItem("seeded", "1");
    }, JSON.stringify(preferences));
  }
  await page.route(`${API}/**`, (route) => {
    const request = route.request();
    const url = new URL(request.url());
    requests.push({ method: request.method(), path: url.pathname });
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname.endsWith("/symbols")) {
      return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: COINS.map(([instrument_id, symbol]) => ({ instrument_id, symbol, venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" })) });
    }
    if (url.pathname.endsWith("/candles")) {
      const instrumentId = url.pathname.split("/").at(-2);
      return json(createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count: 60 }));
    }
    if (url.pathname.endsWith("/forward/verdicts")) {
      return json({ items: [{ contract_id: "C-109", strategy_id: "synthetic-strategy", strategy_version: "1", verdict_status: "FAIL",
        qualification_authorized: false, approval_authorized: false, execution_authorized: false, datasets: [], verdict_reasons: [] }] });
    }
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  await page.goto(`${origin}/#charts`);
  await page.locator("#chart-container svg").waitFor();
  return { page, requests };
}

test("UI-IND: Indicators dialog — sets, categories, ADD/REMOVE, settings, legend ✕, per-set persistence", async () => {
  const { page, requests } = await openDesk({ preferences: { mode: "beginner", visible: ["ema-20"], signals: false } });
  try {
    assert.equal(await page.locator("#indicator-toolbar").count(), 0, "no indicator toggles on the top bar");
    await page.locator("#indicators-button").click();
    const dialog = page.getByRole("dialog", { name: "Indicators" });
    await dialog.waitFor();
    assert.equal(await page.locator("#indicators-set").innerText(), "Beginner set");
    assert.deepEqual(await page.locator("#indicators-nav .indicator-nav-item").allInnerTexts(), ["All", "Active", "Trend", "Volatility", "Price action", "Volume"]);
    assert.equal(await page.locator("#indicators-rows .indicator-row").count(), 7);
    assert.match(await page.locator('[data-row="rsi"]').innerText(), /RSI[\s\S]*Trend · sub-panel[\s\S]*ADD/);
    assert.match(await page.locator('[data-row="atr"] .indicator-plain').innerText(), /typical size of one candle/);
    assert.match(await page.locator("#indicators-footer").innerText(), /^2 of 7 indicators active · Beginner set/);
    await page.keyboard.press("Escape");
    assert.equal(await dialog.isVisible(), false);
    assert.equal(await page.evaluate(() => document.activeElement.id), "indicators-button");

    // Pro: more rows; order-flow rows show NEEDS DATA and cannot be added.
    await page.locator("#pro-button").click();
    await page.locator("#indicators-button").click();
    assert.equal(await page.locator("#indicators-set").innerText(), "Pro set");
    await page.locator('[data-control="filter-Order flow"]').click();
    assert.equal(await page.locator('[data-control="toggle-study-absorption"]').isDisabled(), true);
    await page.locator('[data-control="filter-Delta & CVD"]').click();
    assert.match(await page.locator('[data-row="cvd"]').innerText(), /live view, not evidence[\s\S]*Live view/);
    await page.locator('[data-control="filter-All"]').click();
    await page.getByRole("searchbox", { name: "Search indicators" }).fill("donchian");
    await page.locator('[data-control="toggle-study-donchian"]').click();
    assert.equal(await page.locator('[data-control="toggle-study-donchian"]').innerText(), "REMOVE");
    await page.locator('[data-row="donchian"] .study-settings > summary').click();
    await page.locator('[data-control="setting-donchian-period"]').fill("10");
    await page.locator('[data-control="setting-donchian-period"]').dispatchEvent("change");
    await page.keyboard.press("Escape");
    // Computed from the 60 validated candles on screen: period 10 leaves 9 warm-up candles.
    const points = (await page.locator("#chart-container polyline.donchian-upper").getAttribute("points")).trim().split(/\s+/);
    assert.equal(points.length, 51);
    assert.match(await page.locator("#chart-container .overlay-legend").textContent(), /DC10 upper/);
    assert.match(await page.locator("#study-legend").innerText(), /Donchian channel/);
    await page.getByRole("button", { name: "Remove Donchian channel" }).click();
    assert.equal(await page.locator("#chart-container polyline.donchian-upper").count(), 0);

    // Choices persist per set: Beginner keeps its own, Pro its own.
    await page.locator("#indicators-button").click();
    await page.getByRole("searchbox", { name: "Search indicators" }).fill("macd");
    await page.locator('[data-control="toggle-study-macd"]').click();
    await page.keyboard.press("Escape");
    await page.reload();
    await page.locator("#chart-container svg").waitFor();
    assert.equal(await page.locator('.indicator-pane[data-pane="macd-12-26-9"]').count(), 1);
    await page.locator("#beginner-button").click();
    assert.equal(await page.locator('.indicator-pane[data-pane="macd-12-26-9"]').count(), 0);
    assert.match(await page.locator("#indicators-button").innerText(), /^Indicators 2$/);
    assert.ok(requests.every((request) => request.method === "GET"), "adding indicators never writes or creates a signal");
    assert.ok(!requests.some((request) => /signal/.test(request.path)));
  } finally {
    await page.close();
  }
});

test("UI-TF: favourites plus More ▾ with every Binance interval; unserved intervals are crossed out", async () => {
  const { page, requests } = await openDesk();
  try {
    assert.deepEqual(await page.locator("#timeframe-pills .toolbar-shortcuts button").allInnerTexts(), ["15m", "1h", "4h", "1D"]);
    await page.locator("#timeframe-menu > summary").click();
    const intervals = page.locator("#timeframe-menu .interval-grid .interval-button");
    assert.equal(await intervals.count(), 15);
    assert.deepEqual(await page.locator("#timeframe-menu .interval-grid .interval-button:not(:disabled)").allInnerTexts(), ["1h", "4h", "1D"]);
    const threeDay = page.locator('[data-control="interval-menu-3d"]');
    assert.equal(await threeDay.isDisabled(), true);
    assert.equal(await threeDay.getAttribute("aria-label"), "3 days: data not available yet (TF1)");
    assert.equal(await threeDay.evaluate((el) => getComputedStyle(el).textDecorationLine), "line-through");
    const reads = requests.length;
    await page.locator('[data-control="interval-menu-1d"]').click();
    await page.waitForFunction(() => document.querySelector('#timeframe-pills [data-timeframe="1d"]').getAttribute("aria-pressed") === "true");
    assert.ok(requests.slice(reads).some((request) => request.path.endsWith("/candles")));
  } finally {
    await page.close();
  }
});

test("LV1: live view connects to mocked public streams, shows LIVE, GAP with re-sync and DISCONNECTED; nothing goes to the backend", async () => {
  const { page, requests } = await openDesk();
  try {
    // SYNTHETIC Binance-shaped messages; the network is never used.
    const sockets = [];
    const depthCalls = [];
    await page.routeWebSocket(/stream\.binance\.com/, (ws) => { sockets.push(ws); });
    await page.route("https://api.binance.com/**", (route) => {
      depthCalls.push(route.request().url());
      const lastUpdateId = depthCalls.length === 1 ? 100 : 200;
      return route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" },
        body: JSON.stringify({ lastUpdateId, bids: [["99.5", "2"], ["99.4", "1"]], asks: [["100.5", "3"]] }) });
    });
    const send = (data) => sockets.at(-1).send(JSON.stringify({ stream: "btcusdt@synthetic", data }));
    const chip = page.locator("#live-chip");
    assert.equal(await chip.innerText(), "○ Live view: DISCONNECTED");
    await page.locator('#layout-switch [data-layout="panels"]').click();
    assert.match(await page.locator('[data-panel="heatmap"]').innerText(), /Live view — not evidence · DISCONNECTED/);
    await chip.click();
    await page.waitForFunction(() => document.querySelector("#live-chip").dataset.state === "SYNCING");
    assert.equal(depthCalls[0], "https://api.binance.com/api/v3/depth?symbol=BTCUSDT&limit=1000");
    send({ e: "depthUpdate", E: Date.now(), U: 101, u: 102, b: [["99.6", "4"]], a: [] });
    send({ e: "aggTrade", p: "100.1", q: "0.5", T: Date.now(), m: false });
    await page.waitForFunction(() => document.querySelector("#live-chip").textContent === "● Live view: connected");
    await page.waitForFunction(() => document.querySelectorAll("#ladder-slot .live-ladder tbody tr").length === 5);
    assert.deepEqual(await page.locator("#ladder-slot .live-ladder tbody tr td:first-child").allInnerTexts(), ["100.5", "Spread 0.900000", "99.6", "99.5", "99.4"]);
    for (const panel of ["heatmap", "footprint"]) {
      assert.match(await page.locator(`[data-panel="${panel}"] .live-label`).innerText(), /^Live view — not evidence · LIVE · since \d\d:\d\d:\d\d UTC$/);
    }
    // A sequence break: GAP, the book is cleared and re-synced from a new snapshot.
    send({ e: "depthUpdate", E: Date.now(), U: 150, u: 151, b: [], a: [] });
    await page.waitForFunction(() => document.querySelector("#live-chip").dataset.state === "GAP");
    assert.match(await page.locator('[data-panel="heatmap"] .live-label').innerText(), /GAP — order book re-syncing/);
    assert.equal(await page.locator("#ladder-slot .live-ladder tbody tr").count(), 0, "no book is drawn across the gap");
    for (let i = 0; i < 50 && depthCalls.length < 2; i += 1) await page.waitForTimeout(50);
    assert.equal(depthCalls.length, 2);
    send({ e: "depthUpdate", E: Date.now(), U: 200, u: 201, b: [], a: [] });
    await page.waitForFunction(() => document.querySelector("#live-chip").dataset.state === "LIVE");
    // The stream drops: DISCONNECTED with a reconnect countdown.
    await sockets.at(-1).close();
    await page.waitForFunction(() => document.querySelector("#live-chip").dataset.state === "DISCONNECTED");
    assert.match(await chip.innerText(), /^○ Live view: DISCONNECTED · retry in \ds$/);
    assert.match(await page.locator('[data-panel="footprint"] .live-label').innerText(), /DISCONNECTED \(connection closed\) · reconnecting in \ds/);
    await page.waitForFunction(() => document.querySelector("#live-chip").dataset.state === "SYNCING", null, { timeout: 5000 });
    assert.equal(sockets.length, 2, "reconnects after the backoff");
    await chip.click();
    await page.waitForFunction(() => document.querySelector("#live-chip").getAttribute("aria-pressed") === "false");
    assert.equal(await chip.innerText(), "○ Live view: DISCONNECTED");
    assert.ok(requests.every((request) => request.method === "GET"), "the live view sends nothing to the backend");
  } finally {
    await page.close();
  }
});
