// #516 zoom reset with the live view on: the DOM ladder strip shown or hidden
// (the live book against the visible price range) and live candle updates
// keep the user's zoom; the chart is not rebuilt. Every API response, candle,
// book level and trade is SYNTHETIC (no network, not market data).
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

async function openDesk({ preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single", served = null, verdicts = { items: [] }, market = "spot", futures = null, width = 1440, height = 900, autoRefresh = "off" } = {}) {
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
      return json(createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count }));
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
// SYNTHETIC live book and trades around the fixtures' prices (about 100).
async function liveOn(page, sockets) {
  await page.locator("#live-chip").click();
  await page.waitForFunction(() => ["SYNCING", "LIVE"].includes(document.querySelector("#live-chip").dataset.state));
  const ws = () => sockets.find((item) => /@depth@100ms/.test(item.url))?.ws;
  await page.waitForFunction(() => true);
  for (let wait = 0; wait < 50 && !ws(); wait += 1) await new Promise((resolve) => setTimeout(resolve, 100));
  const send = (data) => ws().send(JSON.stringify({ stream: "synthetic", data }));
  send({ e: "depthUpdate", E: Date.now(), U: 101, u: 102, b: [["99.98", "2"], ["99.97", "1"], ["98.2", "1"]], a: [["100.02", "4"], ["101.8", "1"]] });
  for (let k = 0; k < 6; k += 1) send({ e: "aggTrade", p: (100 + (k % 3) * 0.01).toFixed(2), q: String(0.5 + k / 10), T: Date.now(), m: k % 2 === 0 });
  return send;
}
const showing = (page) => page.evaluate(() => (document.querySelector("#chart-container")?.textContent.match(/Showing candles (\d+)–(\d+)/) ?? []).slice(1, 3).join("–"));
const stripShown = (page) => page.evaluate(() => [...document.querySelectorAll("#chart-container canvas.dom-ladder-strip")].some((canvas) => !canvas.hidden));

test("zoom is kept while the live book shows and hides the ladder strip and live candles update; Reset still refits", async () => {
  const { page, sockets } = await openDesk({ preferences: { mode: "pro", visible: [], volume: true, signals: false } });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length === 60);
    const send = await liveOn(page, sockets);
    // Zoom in and pan left with the chart's own buttons (the user's view).
    for (let i = 0; i < 3; i += 1) await page.locator('#chart-container [data-chart-action="zoom-in"]').click();
    await page.locator('#chart-container [data-chart-action="pan-left"]').click();
    await page.waitForTimeout(300);
    const zoomed = await showing(page);
    assert.match(zoomed, /^\d+–\d+$/);
    // Mark the drawn chart: a rebuilt chart is a new element.
    await page.evaluate(() => { document.querySelector("#chart-container .lw-root").firstElementChild.dataset.synthetic = "same-chart"; });
    const kline = (k, close) => send({ e: "kline", k: { t: Math.floor(Date.now() / 14_400_000) * 14_400_000, T: Math.floor(Date.now() / 14_400_000) * 14_400_000 + 14_399_999, i: "4h", o: "100", h: "101", l: "99", c: String(close), v: String(5 + k), x: false } });
    const seen = new Set();
    for (let round = 0; round < 3; round += 1) {
      // A near book about 2 wide (fits the price range): the ladder strip shows.
      send({ e: "depthUpdate", E: Date.now(), U: 103 + round * 4, u: 104 + round * 4, b: [["99.0", "3"]], a: [["101.0", "3"]] });
      kline(round, 100.1 + round / 100);
      await page.waitForTimeout(400);
      seen.add(await stripShown(page));
      assert.equal(await showing(page), zoomed, `round ${round}: book wide`);
      // The wide levels removed (a thin book): the strip hides.
      send({ e: "depthUpdate", E: Date.now(), U: 105 + round * 4, u: 106 + round * 4, b: [["99.0", "0"], ["99.5", "0"], ["98.2", "0"]], a: [["101.0", "0"], ["100.5", "0"], ["101.8", "0"]] });
      kline(round, 100.2 + round / 100);
      await page.waitForTimeout(400);
      seen.add(await stripShown(page));
      assert.equal(await showing(page), zoomed, `round ${round}: book thin`);
    }
    assert.deepEqual([...seen].sort(), [false, true], "the strip was shown and hidden");
    assert.equal(await page.locator('#chart-container .lw-root > [data-synthetic="same-chart"]').count(), 1, "the chart was not rebuilt");
    // Reset (and double-click) still refit to every candle.
    await page.locator('#chart-container [data-chart-action="reset"]').click();
    await page.waitForFunction((before) => { const m = document.querySelector("#chart-container")?.textContent.match(/Showing candles (\d+)–(\d+)/); return m && `${m[1]}–${m[2]}` !== before; }, zoomed);
    assert.match(await showing(page), /^1–\d+$/);
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});
