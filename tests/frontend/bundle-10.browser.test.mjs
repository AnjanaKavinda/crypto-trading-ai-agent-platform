// #660 UI Bundle 10 in the browser: Futures chart (A2–A5), 3-panel
// interaction and layout (B1–B7), layout and menus (C1–C4), legend and
// axis tags (C5–C9). Every API response, Binance message and trade below is
// SYNTHETIC (labelled; not market data or real results). No network is used.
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
const BM = "#panel-chart-heatmap .bookmap-v2";

// SYNTHETIC OF2 body shaped like GET /api/research/futures/{symbol} (not market data).
const H = 3_600_000;
function futuresBody(symbol = "BTCUSDT", interval = "4h", count = 30) {
  const step = interval === "1h" ? H : 4 * H;
  const start = Date.UTC(2026, 11, 1);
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
// SYNTHETIC GET /api/research/futures/timeframes (#768): 1h and 4h validated, as the reads below.
const futuresApi = (url, json) => url.pathname.endsWith("/timeframes")
  ? json({ research_only: true, instruments: [{ symbol: url.searchParams.get("symbol"), market: "usdm", timeframes: [{ timeframe: "1h", stale: false }, { timeframe: "4h", stale: false }], invalid: [] }] })
  : (["1h", "4h"].includes(url.searchParams.get("interval"))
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

test("A2 + A4 + C4: Futures draws EMA / Bollinger / RSI on the research candles ('on research data'); intervals without data say 'no data'; one auto-refresh chip", async () => {
  const { page, requests } = await openDesk({ market: "futures", futures: futuresApi, autoRefresh: "on", preferences: { mode: "pro", visible: ["ema-20", "bollinger-bands-20", "rsi-14", "vwap"], volume: true, signals: false } });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length === 120);
    const model = await page.evaluate(() => { const m = document.querySelector("#chart-container").chartModel; return { overlays: m.overlays.map((o) => o.className), panes: m.panes.map((p) => p.id) }; });
    for (const series of ["ema-20", "bollinger-upper", "bollinger-middle", "bollinger-lower", "spot-vwap-line"]) assert.ok(model.overlays.includes(series), `${series} drawn on research data`);
    assert.ok(model.panes.includes("rsi-14"), "RSI pane on research data");
    assert.equal(await page.locator("#chart-legend-research").innerText(), "on research data");
    await page.locator("#indicators-button").click();
    assert.match(await page.locator("#indicators-footer").innerText(), /computed in the browser on the Futures research candles on screen \(research data, not current market data\)/);
    await page.keyboard.press("Escape");
    // A4: the API's 404 per interval, read once for the session.
    await page.waitForFunction(() => document.querySelector('#timeframe-pills [data-timeframe="1d"]')?.dataset.futuresData === "none");
    assert.match(await page.locator('#timeframe-pills [data-timeframe="1d"]').innerText(), /1D\s*no data/);
    assert.equal(await page.locator('#timeframe-pills [data-timeframe="1h"]').getAttribute("data-futures-data"), null);
    // U3: one timeframes read for the symbol, no per-interval probes (no expected 404s).
    assert.equal(requests.filter((item) => item.path === "/api/research/futures/timeframes").length, 1);
    assert.deepEqual(requests.filter((item) => /limit=2$/.test(item.search ?? "")), [], "no probe reads");
    // C4: one visible auto-refresh chip with the state for the market on screen.
    const chips = await page.evaluate(() => [...document.querySelectorAll("#auto-refresh-toggle, #auto-refresh-status")].filter((node) => node.offsetParent && !node.classList.contains("sr-only")).map((node) => node.textContent.trim()));
    // Item 2: on Futures the chip says the research API's refresh state; this SYNTHETIC body serves no freshness fields (fail-closed).
    assert.deepEqual(chips, ["Auto-refresh: not reported for this Futures data"]);
    assert.ok(requests.every((request) => request.method === "GET"), "read only");
  } finally {
    await page.close();
  }
});

test("B1–B4 + B7: in a panel, price-axis drag turns Auto off and stays; double-click resets; zoom is ×1.25; footprint Reset shows ~15 candles (fewer in a narrow panel, Bundle 13) at the right; depth in its own strip outside the axis", async () => {
  const { page, sockets } = await openDesk({ layout: "panels", count: 120, preferences: { mode: "pro", visible: ["ema-20"], signals: false } });
  try {
    await page.locator('#of-panels [data-panel="footprint"]').waitFor();
    const send = await liveOn(page, sockets);
    await page.waitForFunction(() => document.querySelector("#panel-chart-footprint .lw-root canvas"));
    const panel = page.locator('#of-panels [data-panel="footprint"]');
    const text = () => panel.locator(".chart-view-range").innerText();
    // B3 (Bundle 13): Reset → the last ~15 candles, fewer in a narrow panel (about 64 px each, at least 6) so numbers fit; latest at the right.
    await panel.locator('[data-chart-action="reset"]').click();
    await page.waitForTimeout(400);
    let range = rangeOf(await text());
    const plot = await page.locator("#panel-chart-footprint .lw-root").evaluate((node) => node.clientWidth - 70);
    const expected = Math.max(6, Math.min(15, Math.floor(plot / 64)));
    assert.ok(Math.abs(range.count - expected) <= 2, `Reset shows about ${expected} candles for a ${plot} px plot (${await text()})`);
    // B2: one "+" = ×1.25 fewer candles, never fewer than 5.
    await panel.locator('[data-chart-action="zoom-in"]').click();
    await page.waitForTimeout(300);
    const zoomed = rangeOf(await text());
    assert.ok(zoomed.count >= range.count - 4 && zoomed.count < range.count && zoomed.to === range.to, `${range.count} → ${zoomed.count}`);
    for (let k = 0; k < 10; k += 1) await panel.locator('[data-chart-action="zoom-in"]').click();
    await page.waitForTimeout(300);
    assert.ok(rangeOf(await text()).count >= 5, "never below 5 candles");
    // B1: price-axis drag → manual scale, Auto off, and it stays (no reset on the next live update).
    await page.locator("#panel-chart-footprint .lw-root").evaluate((node) => node.scrollIntoView({ block: "center" }));
    const box = await page.locator("#panel-chart-footprint .lw-root").boundingBox();
    const axisX = box.x + box.width - 20;
    await page.mouse.move(axisX, box.y + box.height * 0.3);
    await page.mouse.down();
    await page.mouse.move(axisX, box.y + box.height * 0.7, { steps: 8 });
    await page.mouse.up();
    await page.waitForFunction(() => /manual \(Auto off\)/.test(document.querySelector('#of-panels [data-panel="footprint"] .chart-view-range')?.textContent ?? ""));
    for (let k = 0; k < 4; k += 1) send({ e: "aggTrade", p: "100.01", q: "0.3", T: Date.now(), m: false });
    await page.waitForTimeout(1200);
    assert.match(await text(), /manual \(Auto off\)/, "still manual after live updates");
    assert.equal(await panel.locator('[data-chart-action="scale-auto"]').getAttribute("aria-pressed"), "false");
    await page.mouse.dblclick(box.x + box.width * 0.4, box.y + box.height * 0.5);
    await page.waitForFunction(() => document.querySelector('#of-panels [data-panel="footprint"] [data-chart-action="scale-auto"]')?.getAttribute("aria-pressed") === "true");
    // B4: the live depth is in its own strip right of the price axis, never over the plot.
    await page.waitForFunction(() => { const c = document.querySelector("#panel-chart-footprint .dom-ladder-strip"); return c && !c.hidden && c.style.left; });
    const strip = await page.evaluate(() => {
      const root = document.querySelector("#panel-chart-footprint .lw-root");
      const canvas = document.querySelector("#panel-chart-footprint .dom-ladder-strip");
      return { placement: canvas.dataset.placement, left: canvas.getBoundingClientRect().left, rootRight: root.getBoundingClientRect().right };
    });
    assert.equal(strip.placement, "outside");
    assert.ok(strip.left >= strip.rootRight - 1, `strip ${strip.left} starts after the chart (incl. its axis) ${strip.rootRight}`);
    // B7: the Bookmap's "book now →" stays whole in a narrow panel.
    await page.waitForFunction(() => document.querySelector("#panel-chart-heatmap .bookmap-v2")?.dataset.bookLabel);
    assert.ok(["left", "right"].includes(await page.locator("#panel-chart-heatmap .bookmap-v2").getAttribute("data-book-label")));
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

for (const width of [1170, 1570]) {
  test(`C1 + C2 + C3 at ${width} px: no sideways page scroll, panels fit the window, Bookmap display controls fold in narrow panels, the chart-type menu has no inner sideways scroll`, async () => {
    const { page, sockets } = await openDesk({ layout: "panels", market: "futures", futures: futuresApi, width, height: 900 });
    try {
      await page.locator('#of-panels [data-panel="heatmap"]').waitFor();
      await liveOn(page, sockets);
      await page.waitForTimeout(2500);
      const layout = await page.evaluate(() => ({
        scroll: document.documentElement.scrollWidth, client: document.documentElement.clientWidth,
        panels: [...document.querySelectorAll("#of-panels .of-panel")].map((panel) => ({ id: panel.dataset.panel, bottom: panel.getBoundingClientRect().bottom + scrollY, width: panel.getBoundingClientRect().width })),
        display: document.querySelector(".bookmap-v2")?.dataset.display, innerHeight,
      }));
      assert.ok(layout.scroll <= layout.client, `no sideways scroll (${layout.scroll} > ${layout.client})`);
      if (width >= 1300) for (const panel of layout.panels) assert.ok(panel.bottom <= layout.innerHeight + 1, `${panel.id} ends at ${panel.bottom} within ${layout.innerHeight}`);
      const heatmap = layout.panels.find((panel) => panel.id === "heatmap");
      if (heatmap.width < 600) assert.equal(layout.display, "closed", "Display controls folded in a narrow panel");
      // C3: the chart-type menu.
      await page.locator("details.chart-menu", { hasText: "Candlesticks" }).first().locator("summary").click();
      const menu = await page.evaluate(() => {
        const panel = document.querySelector("details.chart-menu[open] .chart-menu-panel");
        const footprint = panel.querySelector('[data-control="style-menu-footprint"]');
        return { scroll: panel.scrollWidth, client: panel.clientWidth, footprint: footprint ? !footprint.disabled : null, text: panel.textContent };
      });
      assert.ok(menu.scroll <= menu.client, `menu ${menu.scroll} > ${menu.client}`);
      // Bundle 13: Footprint is a chart type (live view, real trades since connect).
      assert.equal(menu.footprint, true, "Footprint can be chosen");
      assert.match(menu.text, /Footprint: live view — not evidence\. Cells come from real trades since connect; earlier candles have none \(never estimated\)\./);
    } finally {
      await page.close();
    }
  });
}

test("C5 + C7 + C8 + C9: VWAPs named apart; Supertrend shows its active side; realized vol in %; panned back, the legend and pane headers name and show the last candle on screen (the axis tags' candle)", async () => {
  const { page } = await openDesk({ timeframe: "1h", count: 120, preferences: { mode: "pro", visible: ["ema-20", "supertrend", "realized-volatility-20", "rsi-14", "vwap"], volume: false, signals: false } });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length === 120);
    // C5: the backend VWAP's description names it apart from the chart's VWAP (UTC day).
    assert.match(await page.locator("body").textContent(), /Backend VWAP: cumulative bar-based typical-price VWAP anchored to the first candle[\s\S]*the chart draws VWAP \(UTC day\)/);
    // C7: one Supertrend value, its active side.
    assert.match(await page.locator("#chart-container .legend-supertrend-value").innerText(), /^[▲▼] [\d,.]+$/);
    assert.equal(await page.locator("#chart-container .legend-supertrend-up, #chart-container .legend-supertrend-down").count(), 0);
    // C8: realized volatility, annualised, in percent.
    assert.match(await page.locator('#chart-container .indicator-pane[data-pane="realized-volatility-20"]').innerText(), /^Realized vol 20 \(annualised\)\s+RV\s+[\d.]+%/);
    // C9: pan back so the latest candle is off-screen.
    for (let k = 0; k < 4; k += 1) await page.locator('#chart-container [data-chart-action="zoom-in"]').click();
    for (let k = 0; k < 3; k += 1) await page.locator('#chart-container [data-chart-action="pan-left"]').click();
    await page.mouse.move(2, 2);
    await page.waitForFunction(() => /last on screen/.test(document.querySelector("#chart-legend-at")?.textContent ?? ""));
    const check = await page.evaluate(() => {
      const target = document.querySelector("#chart-container");
      const model = target.chartModel;
      const index = Number(target.dataset.inspectedIndex);
      const time = model.bars[index].time;
      const at = (data) => data.find((point) => point.time === time && "value" in point)?.value ?? null;
      const ema = model.overlays.find((o) => o.className === "ema-20");
      const rsi = model.panes.find((p) => p.id === "rsi-14").series[0];
      return {
        index, last: model.bars.length - 1, legendAt: document.querySelector("#chart-legend-at").textContent,
        candleTime: new Date(time * 1000).toISOString().slice(0, 16).replace("T", " "),
        ema: [document.querySelector('.legend-value[data-series="ema-20"]').textContent, at(ema.data)],
        rsi: [document.querySelector(`.legend-value[data-series="${rsi.key}"]`).textContent, at(rsi.data)],
        latestShown: !document.querySelector('[data-control="legend-latest"]').hidden,
      };
    });
    assert.ok(check.index < check.last, "the latest candle is off-screen");
    assert.equal(check.legendAt, `at ${check.candleTime} UTC · last on screen`);
    assert.equal(Number(check.ema[0].replace(/,/g, "")).toFixed(2), Number(check.ema[1]).toFixed(2), "EMA20 legend = its value at that candle");
    assert.equal(Number(check.rsi[0]).toFixed(2), Number(check.rsi[1]).toFixed(2), "RSI pane header = its value at that candle");
    assert.ok(check.latestShown, "a way back to the latest candle");
    await page.locator('[data-control="legend-latest"]').click();
    await page.waitForFunction(() => /· latest$/.test(document.querySelector("#chart-legend-at")?.textContent ?? ""));
  } finally {
    await page.close();
  }
});

test("A4 review: a NOT_CONFIGURED answer is asked once per interval, not re-requested in a loop", async () => {
  const reads = [];
  const futures = (url, json) => { reads.push(url.search); return problem(503, "FUTURES_DATA_NOT_CONFIGURED", "SYNTHETIC: not configured.")(url, json); };
  const { page } = await openDesk({ market: "futures", futures });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container")?.dataset.futures === "blocked");
    await page.waitForTimeout(2500);
    const settled = reads.length;
    await page.waitForTimeout(2500);
    assert.equal(reads.length, settled, `no further reads (${settled} then ${reads.length})`);
    assert.ok(settled <= 20, `${settled} reads: the chart's own and one per interval`);
    assert.match(await page.locator("#chart-container .futures-blocked").innerText(), /not configured on this machine/);
  } finally {
    await page.close();
  }
});
