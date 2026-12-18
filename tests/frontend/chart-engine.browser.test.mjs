// #598 Lightweight Charts engine (CE1, CE2, CE5, CE6) in the browser.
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
import { chartModel, drawnSeries } from "./chart-model.mjs";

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

// SYNTHETIC API responses (spot-fixture.mjs); no network or real data.
async function openChart({ preferences, mutate, count = 60, timeframe = "4h", refresh = null, beforeLoad = null } = {}) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  await page.addInitScript(([value, frame]) => {
    if (sessionStorage.getItem("seeded")) return;
    if (value) localStorage.setItem("spot-research.desk-preferences.v1", value);
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: frame }));
    sessionStorage.setItem("seeded", "1");
  }, [preferences ? JSON.stringify(preferences) : null, timeframe]);
  await beforeLoad?.(page);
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
      const fixture = createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count });
      mutate?.(fixture);
      return json(fixture);
    }
    if (url.pathname.endsWith("/refresh") && refresh) return refresh(url, json, request);
    if (url.pathname.endsWith("/forward/verdicts")) return json({ items: [] });
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  await page.goto(`${origin}/#charts`);
  await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
  return { page, requests };
}
const rangeText = (page) => page.locator("#chart-view-range").innerText();
const visibleCount = async (page) => {
  const [, from, to] = (await rangeText(page)).match(/Showing candles (\d+)–(\d+)/);
  return Number(to) - Number(from) + 1;
};

test("CE1: Lightweight Charts engine with attribution; wheel zoom, drag pan, double-click reset, keyboard readout", async () => {
  const { page, requests } = await openChart();
  try {
    assert.match(await page.locator("#chart-container").getAttribute("data-engine"), /^TradingView Lightweight Charts 5\.2\.1$/);
    assert.equal(await page.locator('#chart-container a[href*="tradingview.com"]').count() >= 2, true, "TradingView logo and text attribution");
    assert.equal(await visibleCount(page), 60);
    const stage = page.locator("#chart-container .lw-stage");
    const box = await stage.boundingBox();
    // Wheel zoom (in), then drag pan (earlier), then double-click reset.
    let label = await rangeText(page);
    await page.mouse.move(box.x + box.width * 0.6, box.y + box.height * 0.4);
    await page.mouse.wheel(0, -600);
    await page.waitForFunction((text) => document.querySelector("#chart-view-range").textContent !== text, label);
    const zoomed = await visibleCount(page);
    assert.ok(zoomed < 60, `wheel zoom shows fewer candles (${zoomed})`);
    label = await rangeText(page);
    await page.mouse.down();
    await page.mouse.move(box.x + box.width * 0.85, box.y + box.height * 0.4, { steps: 8 });
    await page.mouse.up();
    await page.waitForFunction((text) => document.querySelector("#chart-view-range").textContent !== text, label);
    const [, from] = (await rangeText(page)).match(/Showing candles (\d+)–/);
    assert.ok(Number(from) < 60 - zoomed + 1, "drag pans to earlier candles");
    label = await rangeText(page);
    await page.mouse.dblclick(box.x + box.width * 0.5, box.y + box.height * 0.4);
    await page.waitForFunction(() => /Showing candles 1–60 of 60/.test(document.querySelector("#chart-view-range").textContent));
    // Keyboard: the readout follows ← → over the exact candles.
    await page.mouse.move(2, 2);
    await stage.focus();
    await page.keyboard.press("End");
    await page.keyboard.press("ArrowLeft");
    assert.equal(await page.locator("#chart-container").getAttribute("data-inspected-index"), "58");
    assert.match(await page.locator("#chart-inspector").getAttribute("data-exact"), /Close: \d+\.\d{4} USDT/);
    assert.ok(requests.every((request) => request.method === "GET"), "the chart only reads");
  } finally {
    await page.close();
  }
});

test("CE2: indicators draw (overlays on price, oscillators in their own panes); the legend opens expanded and collapses (#635 C1)", async () => {
  const visible = ["ema-20", "ema-50", "bollinger-bands-20", "rsi-14", "macd-12-26-9", "stochastic-14-3", "atr-14", "cci-20", "realized-volatility-20", "adx", "obv"];
  // 160 candles: EMA 50 is not "warming up" (#635 C9 flags periods above a third of the candles).
  const { page } = await openChart({ preferences: { mode: "pro", visible, signals: false }, count: 160 });
  try {
    const series = await drawnSeries(page);
    const drawn = (className) => series.find((item) => item.className === className && item.values.length > 1);
    for (const className of ["ema-20", "ema-50", "bollinger-upper", "bollinger-lower"]) assert.equal(drawn(className)?.pane, null, `${className} on the price pane`);
    const model = await chartModel(page);
    assert.deepEqual(model.panes.map((pane) => pane.id), ["volume", "atr-14", "realized-volatility-20", "rsi-14", "macd-12-26-9", "stochastic-14-3", "cci-20", "adx", "obv"]);
    for (const className of ["volume", "atr-line", "realized-volatility-line", "rsi-line", "macd-line", "macd-histogram", "stochastic-k", "cci-line", "adx-line", "obv-line"]) {
      assert.ok(drawn(className), `${className} is drawn`);
    }
    for (const pane of model.panes) assert.equal(await page.locator(`#chart-container .indicator-pane[data-pane="${pane.id}"]`).count(), 1, `${pane.id} header`);
    const toggle = page.locator("#chart-container .legend-toggle");
    assert.match(await toggle.innerText(), /^\d+ indicators ▾$/);
    assert.equal(await page.locator("#chart-container .legend-body").isVisible(), true, "#635 C1: expanded by default");
    await toggle.click();
    assert.equal(await page.locator("#chart-container .legend-body").isHidden(), true, "collapsed: the chart stays visible");
    assert.match(await toggle.innerText(), /▸$/);
    assert.equal(await page.evaluate(() => localStorage.getItem("spot-research.legend-open.v1")), "closed", "the choice is remembered");
  } finally {
    await page.close();
  }
});

test("CE2 levels (598-levels): exactly four labelled level lines by default; History draws stepped lines", async () => {
  const { page } = await openChart({ preferences: { mode: "pro", visible: ["prev-hl"], signals: false }, timeframe: "1h", count: 501 });
  try {
    const model = await chartModel(page);
    assert.deepEqual(model.priceLines.map((line) => line.title), ["PDH", "PDL", "PWH", "PWL"]);
    assert.ok(model.priceLines.every((line) => Number.isFinite(line.price)));
    assert.equal(model.overlays.length, 0, "no per-day dashes");
    assert.match(await page.locator('#chart-container .legend-study[data-study="prev-hl"]').textContent(), /PDH .* · PDL .* · PWH .* · PWL /);
    await page.locator("#indicators-button").click();
    await page.locator('[data-row="prev-hl"] .study-settings > summary').click();
    await page.locator('[data-control="setting-prev-hl-history"]').selectOption("on");
    await page.keyboard.press("Escape");
    const history = await chartModel(page);
    assert.equal(history.priceLines.length, 4);
    assert.deepEqual(history.overlays.map((overlay) => overlay.className).sort(), ["prev-day-high", "prev-day-low", "prev-week-high", "prev-week-low"]);
  } finally {
    await page.close();
  }
});

test("CE5: Order-flow Show opens the matching panel; one ▾ on More; Indicators has an icon", async () => {
  const { page } = await openChart();
  try {
    const more = page.locator("#timeframe-menu > summary");
    assert.equal(await more.innerText(), "More");
    assert.equal(await more.evaluate((node) => getComputedStyle(node, "::after").content), '" ▾"', "exactly one ▾, from the menu style");
    assert.equal(await page.locator("#indicators-button svg.toolbar-icon").count(), 1);
    for (const [row, panel] of [["book-heatmap", "heatmap"], ["trade-bubbles", "footprint"]]) {
      await page.locator("#order-flow-menu > summary").click();
      await page.locator(`[data-control="show-flow-${row}"]`).click();
      assert.equal(await page.locator("#charts-workspace").getAttribute("data-layout"), "panels");
      assert.equal(await page.locator("#of-panels").getAttribute("data-maximised"), panel);
      assert.equal(await page.locator(`#of-panels [data-panel="${panel}"]`).isVisible(), true);
      assert.equal(await page.locator("#of-panels .of-panel:visible").count(), 1, "the matching panel, maximised");
    }
    await page.locator("#order-flow-menu > summary").click();
    await page.locator('[data-control="show-flow-dom-ladder"]').click();
    assert.equal(await page.evaluate(() => document.activeElement.id), "ladder-slot");
  } finally {
    await page.close();
  }
});

test("CE6: a candle close triggers exactly one validated refresh and updates the data chip", async () => {
  const refreshes = [];
  const { page } = await openChart({
    // The stored snapshot is STALE; the refresh returns a VALID one.
    mutate: (fixture) => { fixture.data_quality.status = "STALE"; },
    refresh: (url, json, request) => {
      refreshes.push({ method: request.method(), path: url.pathname });
      // SYNTHETIC: the first refresh (11:59:40) ends at the 08:00 close, the one after the 12:00 close at 12:00.
      return json(createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: "4h", count: 60, snapshotId: "00000000-0000-4000-8000-0000000000ce", endTime: Date.parse(refreshes.length === 1 ? "2026-12-05T11:59:40Z" : "2026-12-05T12:00:05Z") }));
    },
    beforeLoad: async (target) => {
      await target.clock.install({ time: new Date("2026-12-05T11:59:40Z") });
      await target.addInitScript(() => localStorage.setItem("spot-research.auto-refresh.v1", "on"));
    },
  });
  try {
    // #631 R0.3: opening the STALE snapshot runs one refresh at once…
    await page.waitForFunction(() => /^Data: VALID · fresh · BTC 4h · as of .+$/.test(document.querySelector("#desk-freshness").textContent));
    await page.waitForFunction(() => /^Auto-refresh on · next 12:00:05 UTC$/.test(document.querySelector("#auto-refresh-status").textContent));
    assert.equal(refreshes.length, 1, "one refresh on opening the stale snapshot");
    // …then the close schedule: exactly one refresh for the 12:00 close.
    await page.clock.runFor(30_000);
    await page.waitForFunction(() => /^Auto-refresh on · next 16:00:05 UTC$/.test(document.querySelector("#auto-refresh-status").textContent));
    assert.deepEqual(refreshes, Array(2).fill({ method: "POST", path: "/api/research/spot/BTC-USDT-SPOT/refresh" }), "exactly one refresh for the close");
    await page.waitForFunction(() => /^Data: VALID · fresh · BTC 4h · as of .+$/.test(document.querySelector("#desk-freshness").textContent));
    await page.clock.runFor(60_000);
    assert.equal(refreshes.length, 2, "no second refresh for the same close");
    // The toggle turns it off (remembered).
    await page.locator("#auto-refresh-toggle").click();
    assert.equal(await page.locator("#auto-refresh-toggle").getAttribute("aria-pressed"), "false");
    assert.equal(await page.locator("#auto-refresh-toggle").innerText(), "Auto-refresh: off");
    assert.equal(await page.locator("#auto-refresh-status").isHidden(), true, "no second chip repeating the toggle");
  } finally {
    await page.close();
  }
});
