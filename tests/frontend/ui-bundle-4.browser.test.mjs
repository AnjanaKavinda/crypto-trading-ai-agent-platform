// UI Bundle 4 part 1 (#585): Indicators dialog, timeframe menu and live view states.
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
import { barCount, chartModel, drawnSeries, lineCount } from "./chart-model.mjs";
// Live (not validated) bars are the translucent ones in the drawn model.
const liveBars = async (page) => ((await chartModel(page))?.bars ?? []).filter((bar) => bar.color).length;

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
  browser = quietAutoRefresh(await chromium.launch({ headless: true }));
});
test.after(async () => {
  await browser?.close();
  server?.close();
});

// SYNTHETIC API responses (labelled synthetic; not market data or real results).
async function openDesk({ preferences, mutate } = {}) {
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
      const fixture = createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count: 60 });
      mutate?.(fixture);
      return json(fixture);
    }
    if (url.pathname.endsWith("/forward/verdicts")) {
      return json({ items: [{ contract_id: "C-109", strategy_id: "synthetic-strategy", strategy_version: "1", verdict_status: "FAIL",
        qualification_authorized: false, approval_authorized: false, execution_authorized: false, datasets: [], verdict_reasons: [] }] });
    }
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  await page.goto(`${origin}/#charts`);
  await page.locator("#chart-container svg.chart-overlay").waitFor();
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
    const donchian = (await drawnSeries(page)).find((series) => series.className === "donchian-upper");
    assert.equal(donchian.values.length, 51);
    assert.match(await page.locator("#chart-container .overlay-legend").textContent(), /DC10 upper/);
    // Active indicators appear only on the chart's legend line (name + ✕).
    assert.equal(await page.locator("#study-legend").count(), 0);
    assert.match(await page.locator('#chart-container .html-legend [data-study="donchian"]').innerText(), /Donchian channel[\s\S]*DC10 upper/);
    await page.getByRole("button", { name: "Remove Donchian channel" }).click();
    assert.equal(await lineCount(page, "donchian-upper"), 0);

    // Choices persist per set: Beginner keeps its own, Pro its own.
    await page.locator("#indicators-button").click();
    await page.getByRole("searchbox", { name: "Search indicators" }).fill("macd");
    await page.locator('[data-control="toggle-study-macd"]').click();
    await page.keyboard.press("Escape");
    await page.reload();
    await page.locator("#chart-container svg.chart-overlay").waitFor();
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
    // #613 F7: 1m–30m are live-only choices (live view — not evidence); 2h–1W wait for TF1.
    assert.deepEqual(await page.locator("#timeframe-menu .interval-grid .interval-button:not(:disabled)").allInnerTexts(), ["1m", "3m", "5m", "15m", "30m", "1h", "4h", "1D"]);
    assert.deepEqual(await page.locator('#timeframe-menu .interval-grid .interval-button[data-live="true"]').allInnerTexts(), ["1m", "3m", "5m", "15m", "30m"]);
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
      if (route.request().url().includes("/klines")) {
        return route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: "[]" });
      }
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
      // Panel labels follow the throttled panel redraw (at most 450 ms behind the chip).
      await page.locator(`[data-panel="${panel}"] .live-label`, { hasText: /^Live view — not evidence · LIVE · since \d\d:\d\d:\d\d UTC$/ }).waitFor();
    }
    // A sequence break: GAP, the book is cleared and re-synced from a new snapshot.
    send({ e: "depthUpdate", E: Date.now(), U: 150, u: 151, b: [], a: [] });
    await page.waitForFunction(() => document.querySelector("#live-chip").dataset.state === "GAP");
    await page.locator('[data-panel="heatmap"] .live-label', { hasText: /GAP — order book re-syncing/ }).waitFor();
    assert.equal(await page.locator("#ladder-slot .live-ladder tbody tr").count(), 0, "no book is drawn across the gap");
    for (let i = 0; i < 50 && depthCalls.length < 2; i += 1) await page.waitForTimeout(50);
    assert.equal(depthCalls.length, 2);
    send({ e: "depthUpdate", E: Date.now(), U: 200, u: 201, b: [], a: [] });
    await page.waitForFunction(() => document.querySelector("#live-chip").dataset.state === "LIVE");
    // The stream drops: DISCONNECTED with a reconnect countdown.
    await sockets.at(-1).close();
    await page.waitForFunction(() => document.querySelector("#live-chip").dataset.state === "DISCONNECTED");
    assert.match(await chip.innerText(), /^○ Live view: DISCONNECTED · retry in \ds$/);
    await page.locator('[data-panel="footprint"] .live-label', { hasText: /DISCONNECTED \(connection closed\) · reconnecting in \ds/ }).waitFor();
    await page.waitForFunction(() => document.querySelector("#live-chip").dataset.state === "SYNCING", null, { timeout: 5000 });
    // (#613 F3: klines have their own socket; the trade and book stream reconnects.)
    assert.equal(sockets.filter((ws) => /@aggTrade/.test(ws.url())).length, 2, "reconnects after the backoff");
    await chip.click();
    await page.waitForFunction(() => document.querySelector("#live-chip").getAttribute("aria-pressed") === "false");
    assert.equal(await chip.innerText(), "○ Live view: DISCONNECTED");
    assert.ok(requests.every((request) => request.method === "GET"), "the live view sends nothing to the backend");
  } finally {
    await page.close();
  }
});

test("#590 review: drawing icons, live main chart (forming candle, boundary) and three functional synced panels", async () => {
  const { page, requests } = await openDesk();
  try {
    // SYNTHETIC Binance-shaped klines, depth and stream messages; no network is used.
    const sockets = [];
    const binance = [];
    await page.routeWebSocket(/stream\.binance\.com/, (ws) => { sockets.push(ws); });
    const M = 60_000;
    const H4 = 4 * 3_600_000;
    const minuteStart = Math.floor(Date.now() / M) * M;
    const T0 = Date.parse("2026-10-16T00:00:00Z");
    await page.route("https://api.binance.com/**", (route) => {
      const url = new URL(route.request().url());
      binance.push(url.pathname);
      const json = (body) => route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
      if (url.pathname.endsWith("/klines")) {
        const minute = url.searchParams.get("interval") === "1m";
        const [ms, start, count] = minute ? [M, minuteStart - 29 * M, 30] : [H4, T0, 2];
        return json(Array.from({ length: count }, (_, i) => {
          const t = start + i * ms;
          const open = 100 + i * 0.1;
          return [t, String(open), String(open + 0.5), String(open - 0.5), String(open + 0.2), "3", t + ms - 1];
        }));
      }
      return json({ lastUpdateId: 100, bids: [["99.5", "2"]], asks: [["100.5", "3"]] });
    });
    const send = (data) => sockets.at(-1).send(JSON.stringify({ stream: "synthetic", data }));

    // Drawing rail: stroke icons with names, no letters.
    for (const tool of await page.locator("#drawing-tools .drawing-tool").all()) {
      assert.equal((await tool.innerText()).trim(), "");
      assert.equal(await tool.locator("svg path").count(), 1);
      assert.ok((await tool.getAttribute("aria-label")).length > 8);
    }
    assert.equal(binance.length, 0, "no depth or kline request before the live view is on");

    // Live main chart: candles after the last validated close, marked LIVE.
    await page.locator("#live-chip").click();
    await page.locator("#chart-container .live-boundary").waitFor();
    assert.match(await page.locator("#chart-container .live-boundary-label").textContent(), /LIVE — not validated/);
    assert.equal(await liveBars(page), 2);
    await page.waitForFunction(() => document.querySelector("#live-chip").dataset.state === "SYNCING" || document.querySelector("#live-chip").dataset.state === "LIVE");
    // The kline stream marks the forming candle; then each trade moves it.
    send({ e: "kline", k: { t: T0 + H4, T: T0 + 2 * H4 - 1, o: "100.1", h: "100.6", l: "99.6", c: "100.3", v: "3", x: false } });
    send({ e: "aggTrade", p: "123.45", q: "1", T: T0 + H4 + 1000, m: false });
    await page.waitForFunction(() => document.querySelector("#chart-container")?.dataset.lastPrice === "123.45");
    assert.equal(await page.locator('#of-status [data-key="price"]').getAttribute("data-state"), "live");
    assert.match(await page.locator('#of-status [data-key="price"]').innerText(), /123\.45/);
    send({ e: "kline", k: { t: T0 + 2 * H4, T: T0 + 3 * H4 - 1, o: "123", h: "124", l: "122", c: "123.5", v: "1", x: false } });
    await page.waitForFunction(() => (document.querySelector("#chart-container").chartModel?.bars ?? []).filter((bar) => bar.color).length === 3);
    assert.ok(binance.every((path) => /\/api\/v3\/(depth|klines)$/.test(path)));
    assert.ok(requests.every((request) => request.method === "GET"), "live candles are never sent to the backend");

    // 3 panels (#598): the footprint is the main chart component on live 1m
    // candles; the heatmap is the Bookmap-style chart; window and crosshair sync.
    await page.locator('#layout-switch [data-layout="panels"]').click();
    await page.waitForFunction(() => ["SYNCING", "LIVE"].includes(document.querySelector("#live-chip").dataset.state));
    send({ e: "depthUpdate", E: Date.now(), U: 101, u: 102, b: [["99.6", "4"]], a: [] });
    const minute = Math.floor(Date.now() / M) * M;
    send({ e: "kline", k: { t: minute, T: minute + M - 1, o: "103", h: "103.3", l: "102.8", c: "103.1", v: "1", x: false } });
    send({ e: "aggTrade", p: "103.2", q: "2", T: Date.now(), m: false });
    send({ e: "aggTrade", p: "102.9", q: "0.5", T: Date.now(), m: true });
    await page.locator("#panel-chart-footprint .footprint-cell").first().waitFor();
    // #614 B1: the heatmap is the Bookmap v2 canvas (columns and bubbles drawn on it).
    await page.waitForFunction(() => Number(document.querySelector("#panel-chart-heatmap .bookmap-v2")?.dataset.columns ?? 0) > 0
      && Number(document.querySelector("#panel-chart-heatmap .bookmap-v2").dataset.bubbles) > 0);
    assert.equal(await page.locator("#panel-chart-heatmap canvas.bm-canvas").count(), 1);
    assert.ok(await barCount(page, "#panel-chart-footprint") > 0, "footprint draws on the chart engine");
    assert.ok(await page.locator("#panel-chart-footprint").getAttribute("data-engine"), "footprint engine");
    assert.equal(await page.locator('#panel-chart-footprint [data-chart-action="zoom-in"]').count(), 1);
    // Zooming the footprint moves the Bookmap's time window too.
    await page.locator('#panel-chart-footprint [data-chart-action="zoom-out"]').click();
    await page.waitForFunction(() => document.querySelector("#panel-chart-heatmap .bookmap-v2").dataset.syncedFrom);
    assert.equal(await page.locator("#panel-chart-heatmap .bookmap-v2").getAttribute("data-synced-from"), await page.locator("#panel-chart-footprint").getAttribute("data-visible-from"));
    // The crosshair over the footprint shows on the Bookmap at the same time.
    // (Over the candles; the right of the panel is the DOM ladder strip, #614 B3.)
    // Hover a point where the footprint's chart canvas is really on top (the
    // legend, pane headers or the ladder strip can cover a fixed point,
    // depending on fonts and layout), with a fresh move per try (a move can be
    // lost while the chart rebuilds), polling the Bookmap's crosshair time,
    // bounded at 15 s.
    const hoverPoint = () => page.evaluate(() => {
      const stage = document.querySelector("#panel-chart-footprint .lw-stage");
      const root = stage?.querySelector(".lw-root");
      if (!root) return { found: null, covered: "no chart" };
      const box = root.getBoundingClientRect();
      const name = (node) => (node ? `${node.tagName.toLowerCase()}.${String(node.className?.baseVal ?? node.className ?? "").split(" ").join(".")}` : "none");
      for (const fy of [0.3, 0.45, 0.6, 0.2, 0.7]) {
        for (const fx of [0.4, 0.3, 0.5, 0.2, 0.6]) {
          const x = box.left + box.width * fx;
          const y = box.top + box.height * fy;
          const hit = document.elementFromPoint(x, y);
          if (hit?.tagName === "CANVAS" && root.contains(hit)) return { found: { x, y }, covered: null };
        }
      }
      return { found: null, covered: name(document.elementFromPoint(box.left + box.width * 0.4, box.top + box.height * 0.3)) };
    });
    const crosshairTime = () => page.locator("#panel-chart-heatmap .bookmap-v2").getAttribute("data-crosshair-time");
    const deadline = Date.now() + 15_000;
    let last = null;
    for (let attempt = 0; !(await crosshairTime()); attempt += 1) {
      assert.ok(Date.now() < deadline, `the Bookmap never showed the footprint's crosshair (${attempt} hover attempts; ${JSON.stringify(last)})`);
      last = await hoverPoint();
      if (last.found) await page.mouse.move(last.found.x + (attempt % 2 ? 3 : 0), last.found.y);
      await page.waitForFunction(() => document.querySelector("#panel-chart-heatmap .bookmap-v2").dataset.crosshairTime, null, { timeout: 500 }).catch(() => {});
    }
    // #614 B7: on Spot the Futures-only Liquidation map is minimised; expanding it shows why.
    assert.match(await page.locator('[data-panel="liquidation"]').getAttribute("class"), /is-minimised/);
    await page.getByRole("button", { name: "Expand Liquidation map" }).click();
    assert.match(await page.locator('[data-panel="liquidation"]').innerText(), /Futures only/);
    const small = (await page.locator("#panel-chart-footprint .lw-stage").boundingBox()).height;
    await page.getByRole("button", { name: "Maximise Footprint" }).click();
    await page.waitForFunction((height) => document.querySelector("#panel-chart-footprint .lw-stage").getBoundingClientRect().height > height + 50, small);
    assert.equal(await page.locator('#panel-chart-footprint [data-chart-action="zoom-in"]').count(), 1, "maximised is the same functional chart");
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("#590 review 2: STALE snapshot + live view draws no indicators; a broken catch-up shows a GAP, never continuous candles", async () => {
  // SYNTHETIC: the snapshot is marked STALE; the Binance catch-up returns candles
  // that start 2 intervals after the last validated candle (a hole).
  const { page, requests } = await openDesk({
    preferences: { mode: "pro", visible: ["ema-20", "donchian"], signals: false },
    mutate: (fixture) => { fixture.data_quality.status = "STALE"; },
  });
  try {
    const H4 = 4 * 3_600_000;
    const T0 = Date.parse("2026-10-16T00:00:00Z");
    await page.routeWebSocket(/stream\.binance\.com/, () => {});
    await page.route("https://api.binance.com/**", (route) => {
      const url = new URL(route.request().url());
      const body = url.pathname.endsWith("/klines")
        ? [2, 3].map((i) => [T0 + i * H4, "100", "101", "99", "100.5", "2", T0 + (i + 1) * H4 - 1])
        : { lastUpdateId: 1, bids: [], asks: [] };
      return route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    });
    await page.locator("#chart-stale-offer").waitFor();
    assert.equal(await lineCount(page, "donchian-upper"), 0, "STALE: no indicator");
    await page.locator("#live-chip").click();
    await page.locator("#chart-container .live-gap").waitFor();
    assert.equal(await page.locator("#chart-container .live-gap-label").textContent(),
      "GAP — 2 candles missing after the last validated candle; later live candles are not shown");
    assert.equal(await liveBars(page), 0, "nothing is drawn as if continuous");
    assert.equal(await lineCount(page, "donchian-upper"), 0, "still no indicator with the live view on");
    assert.equal(await lineCount(page, "ema-20"), 0);
    assert.ok(requests.every((request) => request.method === "GET"));
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});
