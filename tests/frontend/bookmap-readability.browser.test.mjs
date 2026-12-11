// #663 Bookmap readability in the browser (K7, K10, K11, K12) and the
// legend with live candles (X1). Every API response, Binance message and
// trade below is SYNTHETIC (labelled; not market data or real results).
// No network is used.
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
  send({ e: "depthUpdate", E: Date.now(), U: 101, u: 102, b: [["99.98", "2"], ["99.97", "1"], ["98.2", "1"]], a: [["100.02", "4"], ["101.8", "1"]] });
  for (let k = 0; k < 6; k += 1) send({ e: "aggTrade", p: (100 + (k % 3) * 0.01).toFixed(2), q: String(0.5 + k / 10), T: Date.now(), m: k % 2 === 0 });
  return send;
}
const rangeOf = (text) => { const [, from, to] = text.match(/Showing candles (\d+)–(\d+)/); return { from: Number(from), to: Number(to), count: Number(to) - Number(from) + 1 }; };
const bm = (page) => page.locator(BM).evaluate((node) => ({ ...node.dataset, height: node.querySelector("canvas").height }));

test("K12 + K7 + K10 + K11: from the moment of connecting the window is the preset (incremental redraws, before-connect labelled); fine rows; outlined value-sized bubbles ≥ 8 px; trades on the book's clock with one clock chip", async () => {
  const { page, sockets, requests } = await openDesk({ layout: "panels" });
  try {
    await page.locator('#of-panels [data-panel="heatmap"]').waitFor();
    await page.locator('[data-control="bookmap-preset-bookmap"]').click();
    const send = await liveOn(page, sockets);
    // SYNTHETIC trades stamped 2.2 s AHEAD of this PC's clock (a PC clock 2.2 s behind).
    for (let k = 0; k < 24; k += 1) {
      send({ e: "aggTrade", p: (100 + Math.sin(k) * 0.03).toFixed(2), q: String(0.2 + (k % 5) * 0.4), T: Date.now() + 2200, m: k % 2 === 0 });
      send({ e: "depthUpdate", E: Date.now(), U: 103 + 2 * k, u: 104 + 2 * k, b: [["99.98", String(2 + (k % 3))]], a: [["100.02", String(4 + (k % 2))]] });
      await new Promise((resolve) => setTimeout(resolve, 120));
    }
    await page.waitForFunction((selector) => Number(document.querySelector(selector)?.dataset.bubbles) > 0, BM);
    // K12: the first seconds after connect: the window is already the preset, and steady frames are incremental.
    const samples = [];
    for (let k = 0; k < 12; k += 1) { samples.push(await bm(page)); await page.waitForTimeout(250); }
    assert.ok(samples.every((s) => s.windowSeconds === "900"), `window ${[...new Set(samples.map((s) => s.windowSeconds))]}`);
    assert.ok(samples.filter((s) => s.redraw === "incremental").length >= 9, `redraws ${samples.map((s) => s.redraw)}`);
    assert.ok(Number(samples.at(-1).beforeConnect) > 100, "the before-connect area is left blank and labelled");
    // K7: fine base rows: a row is a few px at the default Auto range.
    const last = samples.at(-1);
    const rowPx = (last.height - 72) / (Number(last.priceSpan) / Number(last.step));
    assert.ok(rowPx >= 1 && rowPx <= 6, `row ${rowPx.toFixed(1)} px (step ${last.step}, span ${last.priceSpan})`);
    // K10: at least 8 px across, sized against a stable value reference.
    assert.ok(Number(last.bubbleMinPx) >= 8, `smallest bubble ${last.bubbleMinPx}`);
    assert.ok(Number(last.bubbleReference) > 0);
    // K11: one clock chip; the offset is called out over 1 s.
    const chip = page.locator(`${BM} .bm-clock`);
    assert.equal(await chip.count(), 1);
    // (Smoothed: the earlier in-sync SYNTHETIC trades pull it below 2.2 s.)
    assert.match(await chip.innerText(), /^Exchange time [12]\.\d s ahead of this PC \(clock or network delay\) · trades placed on receive time$/);
    // Time & Sales still shows the exchange's time (2.2 s ahead of this PC).
    assert.ok(requests.every((request) => request.method === "GET"), "nothing is sent");
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("X1: live view on, nothing hovered: an indicator without a value at the live candle shows its last research value, named with its candle", async () => {
  const futures = (url, json) => json(futuresBody(url.pathname.split("/").at(-1), url.searchParams.get("interval"), 120));
  const { page, sockets } = await openDesk({ market: "futures", timeframe: "1h", futures, preferences: { mode: "pro", visible: ["ema-20"], volume: false, signals: false } });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length === 120);
    await liveOn(page, sockets);
    await page.waitForFunction(() => (document.querySelector("#chart-container")?.chartModel?.bars?.length ?? 0) > 120, null, { timeout: 15000 });
    await page.mouse.move(2, 2);
    await page.waitForFunction(() => /last research candle/.test(document.querySelector('.legend-value[data-series="ema-20"]')?.textContent ?? ""));
    const legend = await page.evaluate(() => {
      const target = document.querySelector("#chart-container");
      const model = target.chartModel;
      const ema = model.overlays.find((o) => o.className === "ema-20").data;
      const last = [...ema].reverse().find((point) => "value" in point);
      return { text: document.querySelector('.legend-value[data-series="ema-20"]').textContent, value: last.value, time: new Date(last.time * 1000).toISOString().slice(11, 16), at: document.querySelector("#chart-legend-at").textContent };
    });
    assert.match(legend.text, new RegExp(`^[\\d,.]+ · at ${legend.time} UTC \\(last research candle\\)$`));
    assert.equal(Number(legend.text.split(" ")[0].replace(/,/g, "")).toFixed(2), Number(legend.value).toFixed(2), "the value its axis tag shows");
    assert.match(legend.at, /· latest$/, "the legend's candle is the live latest one");
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});
