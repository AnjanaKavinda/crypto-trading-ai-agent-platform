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
import { PRICE_DECIMALS } from "../../apps/web/src/signal-pages.mjs";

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

test("K12 + K7 + K10 + K11: from the moment of connecting the window is the preset (incremental redraws, before-connect labelled); fine rows; volume-sized bubbles ≥ 4 px; trades on the book's clock with one clock chip", async () => {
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
    // Bubbles: at least 4 px across, sized against a stable volume reference.
    assert.ok(Number(last.bubbleMinPx) >= 4, `smallest bubble ${last.bubbleMinPx}`);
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

// #667 M6 (owner-answer:M6-live-indicators, "Include live") replaces X1 for
// indicators that can continue: they include the live candles, labelled once.
test("M6 (was X1): live view on: indicators continue over the live candles (display only, one note); research values unchanged", async () => {
  const futures = (url, json) => json(futuresBody(url.pathname.split("/").at(-1), url.searchParams.get("interval"), 120));
  const { page, sockets } = await openDesk({ market: "futures", timeframe: "1h", futures, preferences: { mode: "pro", visible: ["ema-20"], volume: false, signals: false } });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length === 120);
    const emaOf = () => page.evaluate(() => document.querySelector("#chart-container").chartModel.overlays.find((o) => o.className === "ema-20").data.filter((point) => "value" in point));
    const before = await emaOf();
    await liveOn(page, sockets);
    await page.waitForFunction(() => (document.querySelector("#chart-container")?.chartModel?.bars?.length ?? 0) > 120, null, { timeout: 15000 });
    await page.mouse.move(2, 2);
    await page.waitForFunction(() => document.querySelector(".legend-live-note"));
    const after = await emaOf();
    const legend = await page.evaluate(() => ({
      text: document.querySelector('.legend-value[data-series="ema-20"]').textContent,
      bars: document.querySelector("#chart-container").chartModel.bars.map((bar) => bar.time),
      notes: [...document.querySelectorAll(".legend-live-note")].map((node) => node.textContent),
      earlier: document.querySelectorAll(".legend-earlier").length,
      at: document.querySelector("#chart-legend-at").textContent,
    }));
    assert.deepEqual(after.slice(0, before.length), before, "values on the research candles unchanged");
    assert.equal(after.at(-1).time, legend.bars.at(-1), "EMA reaches the live candle");
    assert.equal(legend.text.replace(/,/g, ""), Number(after.at(-1).value).toFixed(PRICE_DECIMALS.BTCUSDT), "the legend shows the live value with the coin's own decimals (as its axis tag)");
    assert.deepEqual(legend.notes, ["incl. live candles — display only"], "labelled once");
    assert.equal(legend.earlier, 0, "no 'last research candle' note where a value exists");
    assert.match(legend.at, /· latest$/, "the legend's candle is the live latest one");
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

// ---------- #667 UI Bundle 11 ----------
// SYNTHETIC trades and book updates spread over a few seconds.
async function trade(send, n = 30, spread = 0.03) {
  for (let k = 0; k < n; k += 1) {
    send({ e: "aggTrade", p: (100 + Math.sin(k) * spread).toFixed(2), q: String(0.2 + (k % 5) * 0.4), T: Date.now(), m: k % 2 === 0 });
    send({ e: "depthUpdate", E: Date.now(), U: 103 + 2 * k, u: 104 + 2 * k, pu: 102 + 2 * k, b: [["99.98", String(2 + (k % 3))], ["99.9", "0.5"], ["99.5", "1.5"], ["99.2", "2"]], a: [["100.02", String(4 + (k % 2))], ["100.1", "0.7"], ["100.5", "1.2"], ["100.8", "2"]] });
    await new Promise((resolve) => setTimeout(resolve, 60));
  }
}

test("#667 M1 + M2 + M3: Bookmap Auto grouping (2–4 px rows), p95 heat reference, bubbles ≤ 9% of the plot height, before-connect labelled", async () => {
  const { page, sockets } = await openDesk({ layout: "panels", width: 1570 });
  try {
    await page.locator('#of-panels [data-panel="heatmap"]').waitFor();
    await page.locator('[data-control="bookmap-preset-scalp"]').click();
    const send = await liveOn(page, sockets);
    await trade(send);
    await page.waitForFunction((selector) => Number(document.querySelector(selector)?.dataset.bubbles) > 0, BM);
    const s = await bm(page);
    assert.equal(s.grouping, "auto", "Auto grouping by default");
    assert.equal(await page.locator('[data-control="bookmap-group-auto"]').getAttribute("aria-pressed"), "true");
    const rowPx = Number(s.rowPx);
    assert.ok(rowPx >= 2 && (rowPx < 4 || Number(s.step) === 0.002), `row ${rowPx} px at step ${s.step}`);
    assert.ok(Number(s.heatReference) > 0, "a heat reference from the visible cells");
    // Same frame: the cap that frame used (9% of its plot height, ≤ 56 px) and its largest bubble.
    const limit = Number(s.bubbleLimitPx);
    const heatPx = Number(s.rowPx) * (Number(s.priceSpan) / Number(s.step));
    assert.ok(limit <= 56 && Math.abs(limit - Math.min(56, heatPx * 0.09)) < 0.2, `cap ${limit} px for a ${heatPx.toFixed(0)} px plot`);
    assert.ok(Number(s.bubbleMaxPx) <= limit + 0.05, `bubbles ≤ the cap: ${s.bubbleMaxPx} ≤ ${limit}`);
    assert.ok(Number(s.beforeConnect) > 16 && s.beforeConnectLabel !== "none", `before connect labelled: ${s.beforeConnectLabel} at ${s.beforeConnect} px`);
    // Manual 1× stays a choice.
    await page.locator('[data-control="bookmap-group-1"]').click();
    await page.waitForFunction((selector) => document.querySelector(selector).dataset.grouping === "1", BM);
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

// At 1170 px the panels are stacked full width (the footprint's default ~12 candles
// leave room for numbers) and the depth strip sits outside the axis.
test("#667 M4 + M8: panel overlays are exactly the chart root's box (bands clipped on all four sides); footprint numbers on every row, cells in their slot", async () => {
  const { page, sockets } = await openDesk({ layout: "panels", width: 1170, market: "futures", timeframe: "1h", futures: futuresApi, preferences: { mode: "pro", visible: ["ema-20"], volume: false, signals: false } });
  try {
    await page.locator('#of-panels [data-panel="footprint"]').waitFor();
    const send = await liveOn(page, sockets);
    await trade(send, 40, 0.3);
    await page.waitForFunction(() => document.querySelectorAll("#panel-chart-footprint .footprint-cell").length > 0, null, { timeout: 15000 });
    const geometry = await page.evaluate(() => Object.fromEntries(["liquidation", "footprint"].map((id) => {
      const target = document.querySelector(`#panel-chart-${id}`);
      const box = (node) => { const r = node.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round); };
      const root = target.querySelector(".lw-root");
      const under = target.querySelector(".liquidation-under");
      const bands = [...target.querySelectorAll(".liq-band")];
      const plot = target.querySelector(".liquidation-model")?.dataset.plot?.split(",").map(Number);
      return [id, { root: box(root), overlay: box(target.querySelector(".chart-overlay")), under: under ? box(under) : null, gutter: root.style.right, bands: bands.length, plot,
        cells: [...target.querySelectorAll(".footprint-cell")].map((n) => [Number(n.getAttribute("x")), Number(n.getAttribute("width")), Number(n.getAttribute("height"))]),
        texts: target.querySelectorAll(".footprint-text").length, wicks: [...target.querySelectorAll(".footprint-wick")].map((n) => Number(n.getAttribute("x1"))),
        spacing: target.querySelector(".footprint-layer") ? null : null }];
    })));
    for (const id of ["liquidation", "footprint"]) {
      const g = geometry[id];
      assert.ok(g.gutter, `${id}: the depth strip is outside the axis (the case that stretched the layers)`);
      assert.deepEqual(g.overlay, g.root, `${id}: the overlay is the root's box, not stretched over the depth strip`);
    }
    const liq = geometry.liquidation;
    assert.ok(liq.bands > 0, "bands drawn");
    assert.deepEqual(liq.under, liq.root, "the band layer is the root's box");
    assert.ok(liq.plot[2] <= liq.root[2] && liq.plot[3] <= liq.root[3], "clipped to the price plot inside it");
    const fp = geometry.footprint;
    assert.ok(fp.cells.length > 0);
    assert.equal(fp.texts, fp.cells.length, "bid × ask on every row");
    assert.ok(fp.cells.every(([, , h]) => h >= 12), `rows tall enough: ${fp.cells.map((c) => c[2].toFixed(1))}`);
    // The cell block starts just right of its candle's wick and ends within the slot (spacing ≥ the footprint's minimum).
    const wick = fp.wicks.at(-1);
    const [x, w] = fp.cells.at(-1);
    assert.ok(x > wick && x + w - wick < 90, `cells ${x}–${x + w} beside the wick at ${wick}`);
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("#667 M7: Futures Single at 1170 px: pane headers never sit on the legend's 'N indicators' button; Time & Sales in the right column has no cut column", async () => {
  const { page } = await openDesk({ market: "futures", timeframe: "1h", futures: futuresApi, width: 1170, preferences: { mode: "pro", visible: ["ema-20", "rsi-14"], volume: true, signals: false } });
  try {
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .indicator-pane").length >= 2);
    await page.waitForTimeout(500);
    const overlap = await page.evaluate(() => {
      const toggle = document.querySelector("#chart-container .legend-toggle").getBoundingClientRect();
      return [...document.querySelectorAll("#chart-container .indicator-pane")].filter((node) => {
        const r = node.getBoundingClientRect();
        return r.left < toggle.right && toggle.left < r.right && r.top < toggle.bottom && toggle.top < r.bottom;
      }).map((node) => node.textContent);
    });
    assert.deepEqual(overlap, []);
  } finally {
    await page.close();
  }
  const { page: wide, sockets } = await openDesk({ layout: "panels", width: 1570 });
  try {
    await wide.locator('#of-panels [data-panel="heatmap"]').waitFor();
    const send = await liveOn(wide, sockets);
    await trade(send, 12);
    await wide.waitForFunction(() => document.querySelectorAll(".ladder-slot .tape-row").length > 0);
    const list = await wide.evaluate(() => { const node = document.querySelector(".ladder-slot .tape-list"); return { sw: node.scrollWidth, cw: node.clientWidth }; });
    assert.ok(list.sw <= list.cw, `no inner sideways scroll: ${list.sw} > ${list.cw}`);
    await wide.locator("#live-chip").click();
  } finally {
    await wide.close();
  }
});

// #667 M6 review: the served Spot panes MACD 12-26-9, Stochastic 14-3 and CCI 20
// continue over the live candles; the note only when something got live points.
// SYNTHETIC: the fixture snapshot moved in time so its last 1h candle closes 3 h
// before the current hour; the SYNTHETIC 1h klines then continue it.
const nowShifted = (body) => {
  const HOUR = 3_600_000;
  const lastClose = Date.parse(body.candles.at(-1).source?.close_time ?? body.candles.at(-1).close_time);
  const delta = Math.floor(Date.now() / HOUR) * HOUR - 3 * HOUR - lastClose;
  return JSON.parse(JSON.stringify(body).replace(/\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z/g, (iso) => new Date(Date.parse(iso) + delta).toISOString().replace(".000Z", iso.includes(".") ? ".000Z" : "Z")));
};
test("#667 M6: with only MACD / Stochastic / CCI and the live view on, the panes continue over the live candles and the note says so; one without a live value keeps its last-value note", async () => {
  const preferences = { mode: "pro", visible: ["macd-12-26-9", "stochastic-14-3", "cci-20"], volume: false, signals: false };
  const panes = (page) => page.evaluate(() => {
    const model = document.querySelector("#chart-container").chartModel;
    const lastBar = model.bars.at(-1).time;
    return { lastBar, bars: model.bars.length, panes: Object.fromEntries(model.panes.map((pane) => [pane.id, pane.series.map((s) => { const valued = s.data.filter((p) => "value" in p); return { key: s.key, last: valued.at(-1)?.time ?? null, points: valued.map((p) => [p.time, p.value]) }; })])) };
  });
  for (const [count, macdLive] of [[120, true], [20, false]]) {
    const { page, sockets } = await openDesk({ timeframe: "1h", count, preferences, snapshot: nowShifted });
    try {
      await page.waitForFunction((n) => document.querySelector("#chart-container")?.chartModel?.bars?.length === n, count);
      const before = await panes(page);
      await liveOn(page, sockets);
      await page.waitForFunction((n) => (document.querySelector("#chart-container")?.chartModel?.bars?.length ?? 0) > n, count, { timeout: 15000 });
      await page.mouse.move(2, 2);
      await page.waitForTimeout(400);
      const after = await panes(page);
      const legend = await page.evaluate(() => ({ notes: [...document.querySelectorAll(".legend-live-note")].map((n) => n.textContent),
        earlier: Object.fromEntries([...document.querySelectorAll(".indicator-pane")].map((n) => [n.dataset.pane, n.querySelector(".legend-earlier")?.textContent ?? null])) }));
      for (const id of ["macd-12-26-9", "stochastic-14-3", "cci-20"]) {
        for (const [index, series] of after.panes[id].entries()) {
          const served = before.panes[id][index].points;
          assert.deepEqual(series.points.slice(0, served.length), served, `${count}: ${series.key} values on the validated candles unchanged`);
          const continues = id !== "macd-12-26-9" || macdLive;
          if (continues) assert.equal(series.last, after.lastBar, `${count}: ${series.key} reaches the live candle`);
          else assert.equal(series.last, before.panes[id][index].last, `${count}: ${series.key} has no live value (too few candles)`);
        }
      }
      if (macdLive) {
        assert.deepEqual(legend.notes, ["incl. live candles — display only"]);
        assert.ok(Object.values(legend.earlier).every((text) => text === null), "no last-value notes");
      } else {
        assert.deepEqual(legend.notes, ["incl. live candles — display only (not MACD: last value)"]);
        assert.match(legend.earlier["macd-12-26-9"] ?? "", /^· at .+ UTC \(last validated\)$/, "MACD keeps its last-value note");
        assert.equal(legend.earlier["cci-20"], null);
      }
      await page.locator("#live-chip").click();
    } finally {
      await page.close();
    }
  }
});
