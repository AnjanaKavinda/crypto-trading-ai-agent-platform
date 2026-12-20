// #613 UI Bundle 5a chart fixes in the browser: initial fit (F2), live feed
// reuse across layouts (F3, with the F6 dividers), live-only short
// timeframes (F7) and the strategy evidence wording (F8). Every API
// response, Binance message and marker below is SYNTHETIC (labelled; not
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

async function openDesk({ preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single" } = {}) {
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

// #516 owner-answer:default-zoom-candle-selector: the first-load fit now shows the most recent 100 candles (the "Show" default).
test("F2: the chart fits its default view (the most recent 100 candles) on first load, also when it was built on another tab", async () => {
  for (const hash of ["#charts", "#today"]) {
    const { page } = await openDesk({ count: 501, hash });
    try {
      if (hash === "#today") {
        await page.waitForTimeout(500);
        await page.locator("#tab-charts").click();
      }
      await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
      await page.waitForFunction(() => /^Showing candles 402–501 of 501/.test(document.querySelector("#chart-view-range")?.textContent ?? ""));
      const model = await chartModel(page);
      // (the fit starts half a candle before the first one shown, so the left edge reads the candle before it)
      assert.ok([model.bars[400].time, model.bars[401].time].map(String).includes(await page.locator("#chart-container").getAttribute("data-visible-from")), `${hash}: the view starts at the 100th-last candle`);
    } finally {
      await page.close();
    }
  }
});

test("F3 + F6: layout changes reuse the running live connection; dividers and minimise are saved", async () => {
  const { page, sockets, requests } = await openDesk();
  try {
    await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
    await page.locator("#live-chip").click();
    const main = (url) => /@aggTrade/.test(url);
    await page.waitForFunction(() => /since \d\d:\d\d:\d\d/.test(document.querySelector("#ladder-slot .live-status")?.textContent ?? ""));
    const since = async () => (await page.locator("#ladder-slot .live-status").innerText()).match(/since (\d\d:\d\d:\d\d)/)[1];
    const first = await since();
    assert.equal(sockets.filter((item) => main(item.url)).length, 1);
    assert.match(sockets.at(-1).url, /btcusdt@kline_4h$/);
    await page.waitForTimeout(1100);
    // Single → 3 panels → maximise → restore → Single.
    await page.locator('#layout-switch [data-layout="panels"]').click();
    await page.waitForFunction(() => document.querySelector("#charts-workspace").dataset.layout === "panels");
    await page.getByRole("button", { name: "Maximise Footprint" }).click();
    await page.getByRole("button", { name: "Restore Footprint" }).click();
    await page.locator('#layout-switch [data-layout="single"]').click();
    await page.locator('#layout-switch [data-layout="panels"]').click();
    assert.equal(sockets.filter((item) => main(item.url)).length, 1, "the trade and book stream is never reopened");
    assert.ok(sockets.some((item) => /btcusdt@kline_1m$/.test(item.url)), "only the kline socket follows the panel interval");
    assert.equal(await since(), first, "'since connect' is kept across layout changes");
    assert.ok(["SYNCING", "LIVE"].includes(await page.locator("#live-chip").getAttribute("data-state")));
    // F6: a divider resizes its neighbours (keyboard), minimise collapses a pane; both are saved.
    const divider = page.locator('#of-panels .of-divider[data-left="heatmap"]');
    assert.equal(await divider.getAttribute("aria-valuenow"), "50");
    await divider.focus();
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowRight");
    assert.equal(await divider.getAttribute("aria-valuenow"), "60");
    // (#614 B7: on Spot the Futures-only Liquidation map starts minimised.)
    assert.equal(await page.locator('#of-panels [data-panel="liquidation"]').getAttribute("class"), "of-panel card is-minimised");
    await page.getByRole("button", { name: "Minimise Footprint" }).click();
    await page.getByRole("button", { name: "Expand Footprint" }).click();
    const saved = JSON.parse(await page.evaluate(() => localStorage.getItem("spot-research.panel-sizes.v1")));
    assert.deepEqual([saved.minimised, saved.spotLiquidationOpen], [[], false]);
    assert.ok(Math.abs(saved.sizes.heatmap / (saved.sizes.heatmap + saved.sizes.footprint) - 0.6) < 1e-9);
    assert.match(await page.locator("#of-panels").evaluate((node) => node.style.getPropertyValue("--panel-columns")), /^2\.6rem 8px minmax\(0, 1\.2fr\) 8px minmax\(0, 0\.8fr\)$/);
    assert.ok(requests.every((request) => request.method === "GET"), "the live view never writes to the backend");
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("F7: 1m is a live-only chart timeframe; validated-only features are off with the reason, and 4h brings them back", async () => {
  const { page, requests, binance } = await openDesk({ preferences: { mode: "pro", visible: ["ema-20"], signals: false } });
  try {
    await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
    await page.locator("#timeframe-menu > summary").click();
    const oneMinute = page.locator('[data-control="interval-menu-1m"]');
    assert.equal(await oneMinute.isDisabled(), false);
    assert.equal(await oneMinute.getAttribute("data-live"), "true");
    assert.equal(await page.locator('[data-control="interval-menu-2h"]').isDisabled(), true, "2h–1W stay crossed out until TF1");
    await oneMinute.click();
    // The live view turns on; the chart draws the public 1m candles, labelled.
    await page.waitForFunction(() => document.querySelector("#chart-container")?.dataset.liveOnly === "true" && (document.querySelector("#chart-container").chartModel?.bars?.length ?? 0) >= 20);
    // The chip updates on the live view's throttled redraw.
    await page.waitForFunction(() => document.querySelector("#live-chip").getAttribute("aria-pressed") === "true");
    assert.ok(binance.some((path) => /\/api\/v3\/klines\?symbol=BTCUSDT&interval=1m&limit=300$/.test(path)), "REST history for 1m");
    assert.match(await page.locator("#chart-live-only").innerText(), /^Live view — not evidence · 1m candles from the public Binance stream/);
    assert.equal(await page.locator('[data-control="interval-menu-1m"], [data-timeframe="1m"]').first().getAttribute("aria-pressed"), "true");
    // Validated-only features are off, each with the reason.
    assert.equal(await page.locator("#pro-signals").isDisabled(), true);
    assert.match(await page.locator("#plain-reading").innerText(), /Plain reading — Off on 1m: Live view — not evidence/);
    assert.match(await page.locator("#markers-controls").innerText(), /Strategy markers — Off on 1m/);
    assert.match(await page.locator("#decision-note").innerText(), /Record my decision — Off on 1m/);
    assert.equal((await chartModel(page)).overlays.length, 0, "no backend indicators on live-only candles");
    assert.ok(requests.every((request) => request.method === "GET" && !/timeframe=1m/.test(request.search)), "1m is never requested from (or sent to) the backend");
    // Back to a validated timeframe.
    await page.locator('#timeframe-pills [data-timeframe="4h"]').click();
    await page.waitForFunction(() => document.querySelector("#chart-container")?.dataset.liveOnly === "false");
    assert.equal(await page.locator("#chart-live-only").count(), 0);
    assert.equal(await page.locator("#pro-signals").isDisabled(), false);
    assert.doesNotMatch(await page.locator("#decision-note").innerText(), /Off on 1m/);
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("F8: the evidence names its marker, warns about a replay on another timeframe and states the verdict plainly", async () => {
  const stored = createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: "1h", count: 120 });
  const fact = (value) => ({ label: "VERIFIED_FACT", value, reason: null });
  const markers = () => ({
    instrument_id: stored.instrument_id, symbol: stored.symbol, timeframe: stored.timeframe, as_of: stored.as_of, snapshot_id: stored.snapshot_id,
    data_quality_status: "VALID", quality_report_id: stored.data_quality.report_id,
    strategy: { strategy_id: "ema-trend-atr-stop", version: 1, content_sha256: "c".repeat(64), parameters: {} },
    costs: { fee_bps_per_side: "10", slippage_bps_per_side: "5", basis: "assumption", label: "RESEARCH_PROPOSAL" },
    evidence_scope: "SYNTHETIC markers.", not_applicable: {}, status: "AVAILABLE", reason_code: null, position: "FLAT",
    study_verdict: { status: "NO_RESULT_RECORDED", reason: "No study report has been imported for this exact strategy version." },
    markers: Array.from({ length: 12 }, (_, index) => ({
      side: index % 2 ? "SELL" : "BUY", status: "FILLED", time: fact(stored.candles[10 + index * 8].open_time), fill_time: fact(stored.candles[11 + index * 8].open_time),
      conditions: [{ condition: "SYNTHETIC condition", met: true }],
    })),
  });
  const { page } = await openDesk({ timeframe: "1h", count: 120, markers, preferences: { mode: "pro", visible: [], signals: true, strategy: "ema-trend-atr-stop@1" } });
  try {
    await page.locator("#chart-container polygon.strategy-marker").first().waitFor();
    assert.equal(await page.locator("#chart-signal-banner .chart-banner-title").innerText(),
      "ema-trend-atr-stop v1 — Verdict: FAIL (recorded on #516, 2026-11-26) · study report not imported into the platform. Illustration only, not a trade signal.");
    assert.match(await page.locator("#markers-banner").innerText(), /Platform import: NO_RESULT_RECORDED — No study report has been imported/);
    assert.match(await page.locator("#chart-signal-banner .timeframe-mismatch").innerText(), /Studied on 4h — this 1h replay is not the studied configuration/);
    const fill = (index) => `${stored.candles[11 + index * 8].open_time.slice(0, 16).replace("T", " ")} UTC`;
    assert.equal(await page.locator("#marker-detail-title").innerText(), `Details for ▲ BUY · fill ${fill(0)} (1 of 12)`);
    await page.locator('[data-control="marker-next"]').click();
    assert.equal(await page.locator("#marker-detail-title").innerText(), `Details for ▼ SELL · fill ${fill(1)} (2 of 12)`);
    assert.equal(await page.locator('[data-control="marker-previous"]').isDisabled(), false);
    // The last marker, chosen on the chart, is scrolled into view in the list.
    await page.locator('#chart-container polygon.strategy-marker[data-marker-index="11"]').click();
    assert.equal(await page.locator("#marker-detail-title").innerText(), `Details for ▼ SELL · fill ${fill(11)} (12 of 12)`);
    assert.equal(await page.locator('[data-control="marker-next"]').isDisabled(), true);
    const inView = await page.locator(".marker-list").evaluate((list) => {
      const item = list.querySelector('[data-marker-index="11"]');
      const a = list.getBoundingClientRect();
      const b = item.getBoundingClientRect();
      return b.top >= a.top - 1 && b.bottom <= a.bottom + 1;
    });
    assert.equal(inView, true, "the selected marker is visible in the list");
    // Switch to the studied timeframe.
    await page.locator('#chart-signal-banner [data-control="switch-studied-timeframe"]').click();
    await page.waitForFunction(() => document.querySelector('#timeframe-pills [data-timeframe="4h"]')?.getAttribute("aria-pressed") === "true");
  } finally {
    await page.close();
  }
});
