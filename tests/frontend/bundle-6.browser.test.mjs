// #631 UI Bundle 6 in the browser: the 5b fixes (R0) and the Research
// results view (R1–R4). Every API response, Binance message and record below
// is SYNTHETIC (labelled; not market data or real results). No network is used.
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

async function openDesk({ preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single", served = null, mutate = null, refresh = null, hold = null, research = null, autoRefresh = "off" } = {}) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  const sockets = [];
  const binance = [];
  await page.addInitScript(([value, frame, mode, auto]) => {
    if (sessionStorage.getItem("seeded")) return;
    if (value) localStorage.setItem("spot-research.desk-preferences.v1", value);
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: frame }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    localStorage.setItem("spot-research.auto-refresh.v1", auto);
    sessionStorage.setItem("seeded", "1");
  }, [preferences ? JSON.stringify(preferences) : null, timeframe, layout, autoRefresh]);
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
      const fixture = createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count });
      mutate?.(fixture, url);
      if (hold?.(url)) return hold.wait.then(() => json(fixture));
      return json(fixture);
    }
    if (url.pathname.endsWith("/strategy-markers") && markers) return json(markers(url));
    if (url.pathname === "/api/research/readiness" && served) return json({ served_intervals: { spot: served, futures: ["1h"] } });
    if (url.pathname.endsWith("/refresh") && refresh) return refresh(url, json, request);
    const answer = research?.(url, json);
    if (answer) return answer;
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

const intersects = (a, b) => a && b && a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
async function liveBook(page, sockets, { bids, asks }) {
  await page.locator("#live-chip").click();
  await page.waitForFunction(() => ["SYNCING", "LIVE"].includes(document.querySelector("#live-chip").dataset.state));
  const ws = sockets.find((item) => /@depth@100ms/.test(item.url)).ws;
  const send = (data) => ws.send(JSON.stringify({ stream: "synthetic", data }));
  send({ e: "depthUpdate", E: Date.now(), U: 101, u: 102, b: bids, a: asks });
  send({ e: "aggTrade", p: "100.01", q: "3", T: Date.now(), m: false });
  return send;
}

test("R0.1: the DOM power strip never covers a chart (single chart and Bookmap)", async () => {
  const { page, sockets } = await openDesk();
  try {
    await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
    // SYNTHETIC book deep enough for the main chart to keep its ladder.
    await liveBook(page, sockets, { bids: [["99.98", "2"], ["97.5", "1"]], asks: [["100.02", "4"], ["102.5", "1"]] });
    await page.locator("#chart-container .dom-power:not([hidden])").waitFor();
    const [power, plot] = await Promise.all([page.locator("#chart-container .dom-power").boundingBox(), page.locator("#chart-container .lw-root").boundingBox()]);
    assert.equal(intersects(power, plot), false, "the power strip sits outside the plot");
    await page.locator("#chart-container .dom-power [data-control='power-more']").click();
    const opened = await page.locator("#chart-container .dom-power").boundingBox();
    assert.equal(intersects(opened, await page.locator("#chart-container .lw-root").boundingBox()), false, "still outside when expanded");
    await page.locator('#layout-switch [data-layout="panels"]').click();
    await page.locator("#panel-chart-heatmap .bm-toolbar .dom-power").waitFor({ state: "attached" });
    const [bmPower, canvas] = await Promise.all([page.locator("#panel-chart-heatmap .dom-power").boundingBox(), page.locator("#panel-chart-heatmap canvas.bm-canvas").boundingBox()]);
    assert.equal(intersects(bmPower, canvas), false, "the Bookmap's strip is in its toolbar");
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("R0.2: on a wide price range the main chart hides the ladder strip and says 'book ladder: zoom in'", async () => {
  const { page, sockets } = await openDesk();
  try {
    await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
    // SYNTHETIC book of 0.05 USDT on a chart of several USDT: under 10% of the range.
    // (The diff also removes the REST snapshot's 99.5 / 100.5 levels.)
    const send = await liveBook(page, sockets, { bids: [["99.98", "2"], ["99.97", "1"], ["99.5", "0"]], asks: [["100.02", "4"], ["100.5", "0"]] });
    await page.locator("#chart-ladder-note").waitFor();
    assert.match(await page.locator("#chart-ladder-note").innerText(), /^book ladder: zoom in/);
    assert.equal(await page.locator("#chart-container .dom-ladder-strip").count(), 0, "no unreadable hairline strip");
    // A deeper book fits the range again: the ladder comes back.
    send({ e: "depthUpdate", E: Date.now(), U: 103, u: 104, b: [["97.5", "1"]], a: [["102.5", "1"]] });
    await page.locator("#chart-container .dom-ladder-strip").waitFor({ state: "attached" });
    assert.equal(await page.locator("#chart-ladder-note").count(), 0);
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("R0.3: opening a STALE timeframe with auto-refresh on runs exactly one validated refresh", async () => {
  const refreshes = [];
  const { page } = await openDesk({
    autoRefresh: "on",
    // SYNTHETIC: the stored snapshots are STALE; the refresh returns a VALID one.
    mutate: (fixture) => { fixture.data_quality.status = "STALE"; },
    refresh: (url, json, request) => {
      refreshes.push(`${request.method()} ${url.pathname} ${JSON.parse(request.postData()).timeframe}`);
      return json(createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: JSON.parse(request.postData()).timeframe, count: 60, snapshotId: "00000000-0000-4000-8000-00000000063a" }));
    },
  });
  try {
    await page.waitForFunction(() => /^Data: VALID · fresh · BTC 4h$/.test(document.querySelector("#desk-freshness").textContent), null, { timeout: 15000 });
    await page.waitForTimeout(1500);
    assert.deepEqual(refreshes, ["POST /api/research/spot/BTC-USDT-SPOT/refresh 4h"], "one refresh on open, none repeated");
    // Opening another stale timeframe: one refresh for it as well.
    await page.locator('#timeframe-pills [data-timeframe="1h"]').click();
    await page.waitForFunction(() => /^Data: VALID · fresh · BTC 1h$/.test(document.querySelector("#desk-freshness").textContent), null, { timeout: 15000 });
    await page.waitForTimeout(1500);
    assert.deepEqual(refreshes.slice(1), ["POST /api/research/spot/BTC-USDT-SPOT/refresh 1h"]);
  } finally {
    await page.close();
  }
});

test("R0.5: the data chip shows 'loading <tf>…' while a timeframe switch loads, not the old state", async () => {
  let release;
  const hold = (url) => url.searchParams.get("timeframe") === "1h";
  hold.wait = new Promise((resolve) => { release = resolve; });
  const { page } = await openDesk({ hold });
  try {
    await page.waitForFunction(() => /^Data: VALID · fresh · BTC 4h$/.test(document.querySelector("#desk-freshness").textContent));
    await page.locator('#timeframe-pills [data-timeframe="1h"]').click();
    await page.waitForFunction(() => document.querySelector("#desk-freshness").textContent === "Data: loading 1h…");
    assert.equal(await page.locator("#desk-freshness").getAttribute("data-state"), "loading");
    release();
    await page.waitForFunction(() => /^Data: VALID · fresh · BTC 1h$/.test(document.querySelector("#desk-freshness").textContent));
  } finally {
    await page.close();
  }
});
