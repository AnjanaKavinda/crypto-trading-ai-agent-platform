// UI Bundle 3 (UF1/UF2): the Order-flow desk shell on the Charts tab.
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
import { barCount } from "./chart-model.mjs";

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
      return json(createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count: 60, endTime: Date.now() })); // SYNTHETIC candles up to now (U1 re-judges freshness)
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

test("UF1: toolbar order, symbol picker (search, venues, Esc/✕), Spot and Futures, 3 panels with maximise", async () => {
  const { page, requests } = await openDesk();
  try {
    const order = await page.locator("#charts-workspace .of-toolbar").evaluate((bar) =>
      ["#symbol-button", "#of-market", "#timeframe-pills", "#chart-style-control", "#order-flow-control", "#strategy-control", "#replay-button", "#layout-switch", ".of-chips"]
        .map((selector) => [...bar.querySelectorAll("*")].indexOf(bar.querySelector(selector))));
    assert.deepEqual([...order].sort((a, b) => a - b), order, "toolbar left-to-right order");
    // One data status (header); the toolbar repeats RESEARCH / Live trading OFF only in full screen.
    assert.match(await page.locator("#desk-freshness").innerText(), /^Data: VALID · fresh · BTC 4h · as of .+$/);
    assert.equal(await page.locator("#of-data-chip").count(), 0);
    assert.equal(await page.locator(".of-chips .chip-live").isVisible(), false);
    assert.equal(await page.locator("#symbol-button").innerText(), "BTC/USDT ▾");

    // Symbol picker: a labelled dialog with search, venue tabs and a pair count.
    await page.locator("#symbol-button").click();
    const dialog = page.getByRole("dialog", { name: "Choose a symbol" });
    await dialog.waitFor();
    await page.locator('#symbol-rows [data-symbol-key="BTC-USDT-SPOT"] .symbol-price').filter({ hasText: /\d/ }).waitFor();
    assert.match(await page.locator("#symbol-count").innerText(), /^5 pairs · prices as of (\d{1,2} \w{3} )?\d\d:\d\d \(Colombo\)$/, "U1: how old the Spot prices are");
    assert.match(await page.locator('#symbol-rows [data-symbol-key="BTC-USDT-SPOT"]').innerText(), /BTC\/USDT[\s\S]*BINANCE SPOT[\s\S]*Approved[\s\S]*\d+\.\d{2}[\s\S]*%/);
    await page.locator("#symbol-search").fill("eth");
    assert.deepEqual(await page.locator("#symbol-rows .symbol-pair").allInnerTexts(), ["ETH/USDT"]);
    await page.locator("#symbol-search").fill("");
    await page.locator("#symbol-venue-perp").click();
    assert.equal(await page.locator("#symbol-rows .symbol-row").count(), 5);
    assert.match(await page.locator("#symbol-rows .symbol-row").first().innerText(), /BTC-USDT PERP[\s\S]*Research data[\s\S]*Research data \(OF2 API\), not current market data/);
    await page.keyboard.press("ArrowRight");
    assert.equal(await page.locator("#symbol-venue-gold").getAttribute("aria-selected"), "true");
    assert.match(await page.locator("#symbol-rows").innerText(), /PAXG\/USDT[\s\S]*Research only/);
    await page.keyboard.press("Escape");
    assert.equal(await dialog.isVisible(), false);
    assert.equal(await page.evaluate(() => document.activeElement.id), "symbol-button");
    await page.locator("#symbol-button").click();
    await page.locator("#symbol-close").click();
    assert.equal(await dialog.isVisible(), false);

    // Selecting a Spot row switches the symbol.
    await page.locator("#symbol-button").click();
    await page.locator('#symbol-rows [data-symbol-key="ETH-USDT-SPOT"]').click();
    await page.waitForFunction(() => document.querySelector("#chart-heading").textContent === "ETH/USDT");
    assert.equal(await page.locator("#symbol-button").innerText(), "ETH/USDT ▾");

    // Selecting a perpetual switches the market to Futures; the Single chart reads the OF2 research API (#652).
    await page.locator("#symbol-button").click();
    await page.locator("#symbol-venue-perp").click();
    await page.locator('#symbol-rows [data-symbol-key="SOL-USDT-PERP"]').click();
    assert.equal(await page.locator('#of-market [data-market="futures"]').getAttribute("aria-pressed"), "true");
    assert.equal(await page.locator("#symbol-button").innerText(), "SOLUSDT PERP ▾");
    assert.equal(await page.locator("#of-pending").isVisible(), false);
    assert.equal(await page.locator(".chart-card").isVisible(), true);
    await page.locator("#chart-container .futures-blocked, #chart-container .lw-root").first().waitFor();

    // Order-flow menu: Futures-only rows appear only in Futures.
    await page.locator("#order-flow-menu summary").click();
    assert.equal(await page.locator('#order-flow-panel [data-tool="liquidation-map"]').count(), 1);
    await page.keyboard.press("Escape");
    await page.locator('#of-market [data-market="spot"]').click();
    await page.locator("#order-flow-menu summary").click();
    assert.equal(await page.locator('#order-flow-panel [data-tool="liquidation-map"]').count(), 0);
    await page.keyboard.press("Escape");

    // 3 panels, each with its readiness; one can be maximised.
    await page.locator('#layout-switch [data-layout="panels"]').click();
    assert.equal(await page.locator("#of-panels .of-panel").count(), 3);
    assert.match(await page.locator('[data-panel="heatmap"]').innerText(), /Book heatmap[\s\S]*Needs book[\s\S]*Live view[\s\S]*Live view — not evidence/);
    assert.equal(await page.locator(".chart-card").isVisible(), false);
    await page.getByRole("button", { name: "Maximise Footprint" }).click();
    assert.equal(await page.locator("#of-panels .of-panel:visible").count(), 1);
    await page.getByRole("button", { name: "Restore Footprint" }).click();
    await page.locator('#layout-switch [data-layout="single"]').click();
    assert.equal(await page.locator(".chart-card").isVisible(), true);
    assert.ok(requests.every((request) => request.method === "GET"), "the desk only reads");
  } finally {
    await page.close();
  }
});

test("UF1/UF2: order-flow tools, strategy menu, replay, status bar and research tabs", async () => {
  const { page } = await openDesk({ preferences: { mode: "pro", visible: ["ema-20"], signals: false } });
  try {
    await page.locator("#order-flow-menu summary").click();
    // UI Bundle 4: the menu lists the order-flow panels only; overlays moved to Indicators.
    // #516 Item 2: plus the footprint reading aids (stacked imbalances, CVD pane), off by default.
    assert.deepEqual(await page.locator("#order-flow-panel .menu-section").allTextContents(), ["Order-flow panels", "Footprint reading aids"]);
    assert.match(await page.locator('[data-tool="book-heatmap"]').innerText(), /Book heatmap[\s\S]*Live view/);
    // #660 B6: Footprint and Tape are drawn from the live view (3-panel layout, T&S), so they say so.
    assert.match(await page.locator('[data-tool="footprint"]').innerText(), /Footprint[\s\S]*Live view/);
    assert.equal(await page.locator('[data-control="show-flow-footprint"]').isDisabled(), false);
    assert.match(await page.locator('[data-tool="tape"]').innerText(), /Tape[\s\S]*Live view/);
    assert.match(await page.locator("#order-flow-menu summary").innerText(), /^Order flow 5$/);
    await page.keyboard.press("Escape");
    await page.locator("#indicators-button").click();
    await page.locator('[data-control="toggle-study-volume-profile"]').click();
    await page.keyboard.press("Escape");
    await page.locator("#chart-container .volume-profile-overlay").waitFor();
    // #614 B6: computed from the validated candles on screen at 60 rows (candle proxy), in its own strip.
    assert.match(await page.locator("#chart-container .overlay-legend").textContent(), /POC [\d.]+–[\d.]+ · VAH [\d.]+ · VAL [\d.]+ \(candle proxy, 60 rows, visible range\)/);

    await page.locator("#strategy-menu summary").click();
    await page.locator("#strategy-panel .strategy-row", { hasText: "synthetic-strategy v1" }).waitFor();
    assert.match(await page.locator("#strategy-panel").innerText(), /synthetic-strategy v1[\s\S]*FAIL[\s\S]*ema-trend-atr-stop v1[\s\S]*Signals show only for a strategy at FORWARD_PASS/);
    await page.keyboard.press("Escape");

    // Replay steps through the closed candles only.
    await page.locator("#replay-button").click();
    assert.match(await page.locator("#replay-label").innerText(), /^Replay · candle 37 of 60 · closed candles only$/);
    assert.equal(await barCount(page), 37);
    await page.getByRole("button", { name: "Replay: one candle forward" }).click();
    assert.equal(await barCount(page), 38);
    await page.getByRole("button", { name: "Exit replay" }).click();
    assert.equal(await barCount(page), 60);

    // Status bar: real values for price/volume/data, readiness for the rest.
    const status = await page.locator("#of-status").innerText();
    assert.match(status, /PRICE\s+\d+\.\d{2}[\s\S]*BAR VOL\s+[\d.,]+[\s\S]*BAR Δ\s+Needs trades[\s\S]*CVD\s+Needs trades[\s\S]*SPREAD\s+Needs book[\s\S]*DATA\s+VALID · fresh/);

    // Research panel tabs (keyboard), readiness table and the journal. Signals is the first tab (UF3).
    await page.locator("#of-tab-evidence").click();
    assert.match(await page.locator("#of-evidence").innerText(), /Decision now\s+NO_TRADE[\s\S]*No strategy has passed validation/);
    await page.locator("#of-tab-evidence").focus();
    await page.keyboard.press("ArrowRight");
    assert.equal(await page.locator("#of-tab-readiness").getAttribute("aria-selected"), "true");
    assert.match(await page.locator("#of-readiness-rows").innerText(), /Footprint[\s\S]*Needs trades/);
    await page.keyboard.press("ArrowRight");
    assert.equal(await page.locator("#of-panel-decision").isVisible(), true);
    await page.locator('#decision-body [data-action="ABSTAIN"]').waitFor();
  } finally {
    await page.close();
  }
});
