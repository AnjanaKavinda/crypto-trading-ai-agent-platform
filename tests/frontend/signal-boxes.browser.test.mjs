// Signal position boxes (#516): opening a signal in the Signals panel draws
// its position from GET /api/signals/{id}/position on the main chart, only
// for the signal's own market, symbol and timeframe. Every API response,
// candle and signal is SYNTHETIC: the position bodies were produced by the
// #733 backend code from synthetic inputs (signal-position-fixture.json).
// Each test page has its own fresh storage. No network is used.
import assert from "node:assert/strict";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import { extname, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";
import { quietAutoRefresh } from "./browser-defaults.mjs";
import { createSnapshot } from "./spot-fixture.mjs";
import { syntheticPage } from "./signals-fixture.mjs";

const require = createRequire(new URL("../../apps/web/package.json", import.meta.url));
const { chromium } = require("playwright");
const root = fileURLToPath(new URL("../../apps/web", import.meta.url));
const API = "http://127.0.0.1:8000";
const COINS = [["BTC-USDT-SPOT", "BTCUSDT"], ["ETH-USDT-SPOT", "ETHUSDT"]];
const FIXTURE = JSON.parse(readFileSync(new URL("./signal-position-fixture.json", import.meta.url), "utf8"));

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

// The chart's candles are the chosen scenario's SYNTHETIC candles (same grid
// as the spot fixture: daily, last close 2026-10-16).
async function openDesk({ chart, names, timeframe = "1d" }) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  await page.addInitScript((frame) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-preferences.v1", JSON.stringify({ mode: "pro", visible: [], signals: true }));
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: frame }));
    localStorage.setItem("spot-research.desk-market.v1", "spot");
    localStorage.setItem("spot-research.auto-refresh.v1", "off");
    sessionStorage.setItem("seeded", "1");
  }, timeframe);
  const bars = new Map(FIXTURE[chart].candles.map((bar) => [Date.parse(bar.open_time), bar]));
  const items = names.map((name) => FIXTURE[name].signal);
  await page.route(`${API}/**`, (route) => {
    const url = new URL(route.request().url());
    requests.push({ method: route.request().method(), path: url.pathname });
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname.endsWith("/symbols")) {
      return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: COINS.map(([instrument_id, symbol]) => ({ instrument_id, symbol, venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" })) });
    }
    if (url.pathname.endsWith("/candles")) {
      const instrumentId = url.pathname.split("/").at(-2);
      const body = createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count: 60 });
      for (const candle of body.candles) {
        const bar = bars.get(Date.parse(candle.open_time));
        if (!bar) continue;
        for (const key of ["open", "high", "low", "close"]) candle.metrics[key].value = bar[key];
      }
      return json(body);
    }
    if (url.pathname === "/api/signals") return json(syntheticPage(items));
    const name = names.find((key) => url.pathname.startsWith(`/api/signals/${FIXTURE[key].signal.signal_id}`));
    if (name && url.pathname.endsWith("/position")) return json(FIXTURE[name].position);
    if (name) return json({ label: "SIMULATED RESEARCH EVIDENCE - NOT AN ORDER", signal: FIXTURE[name].signal });
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  await page.goto(`${origin}/#charts`);
  await page.locator("#chart-container svg.chart-overlay").waitFor();
  await page.locator("#signals-research table").waitFor();
  return { page, requests };
}

async function openSignal(page, name) {
  await page.locator(`.signal-open[data-signal-id="${FIXTURE[name].signal.signal_id}"]`).click();
  await page.locator("#signal-position dl, #signal-position .error-text").first().waitFor();
}

const near = (a, b, tolerance = 1.5) => Math.abs(a - b) <= tolerance;

test("open long with a stop: entry at the served fill, the strategy's stop, 1R/2R references, the live rule-exit level and the panel", async () => {
  const { page, requests } = await openDesk({ chart: "openStop", names: ["openStop"] });
  try {
    await openSignal(page, "openStop");
    const box = page.locator("#chart-container g.signal-box");
    await box.waitFor();
    assert.equal(await box.getAttribute("data-status"), "OPEN");
    assert.equal(await box.getAttribute("data-drawn"), "true");
    const text = (await box.locator("text").allTextContents()).join("\n");
    assert.match(text, /^Long 90\.0\d* · fill at next open$/m);
    assert.match(text, /^Stop 84\.6\d* · the strategy's stop at fill$/m);
    assert.match(text, /^1R 95\.4\d* · reference, not a target$/m);
    assert.match(text, /^2R 100\.9\d* · reference, not a target$/m);
    assert.match(text, /^rule-exit level now 98\.15\d* \(moves with price\)$/m);
    assert.match(text, /^Exit by rule: exit at the next open after a close at or above the middle Bollinger band/m);
    assert.match(text, /^Open · \+2\.07% now · 3 bars held/m);
    assert.match(await box.locator("text.signal-box-pill title").textContent(), /funding not included/, "the pill names what P\/L includes");
    assert.match(text, /^RESEARCH — not an order · FORWARD_TESTING$/m);
    assert.equal(await box.locator("rect.signal-box-stop-zone").count(), 1);
    // Placed by the chart's own price scale and the entry candle's open time.
    const geometry = await page.evaluate(() => {
      const target = document.querySelector("#chart-container");
      const entry = target.querySelector("g.signal-box line.signal-box-entry");
      const stop = target.querySelector("g.signal-box line.signal-box-stop");
      return { entryY: Number(entry.getAttribute("y1")), stopY: Number(stop.getAttribute("y1")), fillY: target.priceToY(90.045), stopAt: target.priceToY(84.61642857142857), x1: Number(entry.getAttribute("x1")), x2: Number(entry.getAttribute("x2")) };
    });
    assert.ok(near(geometry.entryY, geometry.fillY), JSON.stringify(geometry));
    assert.ok(near(geometry.stopY, geometry.stopAt), JSON.stringify(geometry));
    assert.ok(geometry.x2 > geometry.x1, "an open box runs to the right edge");
    const panel = await page.locator("#signal-position").innerText();
    assert.match(panel, /Entry \(long\)\s+90\.0450 at 2026-10-13 00:00 UTC/);
    assert.match(panel, /Stop at fill\s+84\.61642857142857142857142857/);
    assert.match(panel, /P\/L now\s+\+2\.07% — unrealised, .*funding not included/);
    assert.match(panel, /Target\s+None: the strategy defines no target/);
    assert.match(panel, /Tested expectations[\s\S]*Trades\s+40[\s\S]*Win rate\s+35\.00%[\s\S]*Average win\s+\+9\.00%[\s\S]*Average loss\s+-3\.00%[\s\S]*Expectancy\s+\+1\.20% per trade/);
    assert.match(panel, /history, not a forecast/);
    assert.ok(requests.every((request) => request.method === "GET"), "read-only");
    if (process.env.UI_SCREENSHOT_DIR) {
      await page.locator("#chart-container").screenshot({ path: `${process.env.UI_SCREENSHOT_DIR}/signal-box-open-SYNTHETIC.png` });
      await page.locator("#signal-position").screenshot({ path: `${process.env.UI_SCREENSHOT_DIR}/signal-box-open-panel-SYNTHETIC.png` });
    }
    // SIGNALS off removes the box.
    await page.locator("#pro-signals").click();
    await page.waitForFunction(() => !document.querySelector("#chart-container g.signal-box"));
  } finally {
    await page.close();
  }
});

test("no stop: no red zone and no 1R/2R lines; a two-average exit is not a price level", async () => {
  const { page } = await openDesk({ chart: "openStopless", names: ["openStopless"] });
  try {
    await openSignal(page, "openStopless");
    const box = page.locator("#chart-container g.signal-box");
    await box.waitFor();
    assert.equal(await box.locator(".signal-box-stop-zone, .signal-box-stop, .signal-box-r, .signal-box-exit-level").count(), 0);
    const text = (await box.locator("text").allTextContents()).join("\n");
    assert.match(text, /^No stop · exit at the next open after EMA20 crosses below EMA50$/m);
    const panel = await page.locator("#signal-position").innerText();
    assert.match(panel, /Stop\s+No stop: exit by rule/);
    assert.match(panel, /Rule-exit level now\s+not a price level — now EMA20 100\.86\d* · EMA50 100\.37/);
    assert.match(panel, /UNAVAILABLE — NO_RECORDED_REPORT/);
    if (process.env.UI_SCREENSHOT_DIR) await page.locator("#chart-container").screenshot({ path: `${process.env.UI_SCREENSHOT_DIR}/signal-box-nostop-SYNTHETIC.png` });
  } finally {
    await page.close();
  }
});

test("closed from C-111: the box ends at the exit with the outcome", async () => {
  const { page } = await openDesk({ chart: "closedStop", names: ["closedStop"] });
  try {
    await openSignal(page, "closedStop");
    const box = page.locator("#chart-container g.signal-box");
    await box.waitFor();
    assert.equal(await box.getAttribute("data-status"), "CLOSED");
    assert.equal(await box.locator("circle.signal-box-exit").count(), 1);
    assert.match((await box.locator("text").allTextContents()).join("\n"), /^Closed · stopped -6\.26% net · 1 bar held$/m);
    const width = await page.evaluate(() => {
      const entry = document.querySelector("#chart-container g.signal-box line.signal-box-entry");
      return { x2: Number(entry.getAttribute("x2")), right: document.querySelector("#chart-container svg.chart-overlay").clientWidth };
    });
    assert.ok(width.x2 < width.right - 50, "a closed box does not run to the right edge");
    assert.match(await page.locator("#signal-position").innerText(), /Outcome\s+stopped \(STOP\) — from C-111[\s\S]*Net return\s+-6\.26%/);
  } finally {
    await page.close();
  }
});

test("UNAVAILABLE, awaiting entry and another timeframe draw nothing and say why", async () => {
  const { page } = await openDesk({ chart: "openStop", names: ["short", "awaiting", "unstoredExit", "openStop"], timeframe: "4h" });
  try {
    for (const [name, reason] of [
      ["short", /UNAVAILABLE — NO_SHORT_ENTRIES_IN_ENGINE/],
      ["awaiting", /AWAITING_ENTRY — the candle after the signal has not closed yet/],
      ["unstoredExit", /UNAVAILABLE — EXITED_OUTCOME_NOT_STORED/],
    ]) {
      await openSignal(page, name);
      const panel = await page.locator("#signal-position").innerText();
      assert.match(panel, reason, name);
      assert.match(panel, /Nothing is drawn on the chart for this signal\./, name);
      assert.equal(await page.locator("#chart-container g.signal-box").count(), 0, name);
    }
    // A 1d signal on a 4h chart: listed, not drawn.
    await openSignal(page, "openStop");
    assert.match(await page.locator("#signal-position").innerText(), /Drawn on the main chart when it shows Spot · BTCUSDT · 1d\./);
    assert.equal(await page.locator("#chart-container g.signal-box").count(), 0);
  } finally {
    await page.close();
  }
});
