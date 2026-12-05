// UF3 (#571): the Signals panel on the Order-flow desk.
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
import { syntheticPage, syntheticSignal } from "./signals-fixture.mjs";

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

// SYNTHETIC API responses, including the signal records (signals-fixture.mjs).
async function openSignalsDesk({ signals, preferences = { mode: "pro", visible: ["ema-20"], signals: false } }) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  await page.addInitScript((value) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-preferences.v1", value);
    sessionStorage.setItem("seeded", "1");
  }, JSON.stringify(preferences));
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
      return json(createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count: 60 }));
    }
    if (url.pathname === "/api/signals") return signals.list(url, json);
    if (url.pathname.startsWith("/api/signals/")) {
      const found = signals.items.find((item) => url.pathname.endsWith(item.signal_id));
      return found ? json({ label: "SIMULATED RESEARCH EVIDENCE - NOT AN ORDER", signal: { ...found, indicator_values: [{ name: "ema_20", value: "101.5" }, { name: "atr_14", value: "2.25" }] } })
        : json({ code: "SIGNAL_NOT_FOUND" }, 404);
    }
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  await page.goto(`${origin}/#charts`);
  await page.locator("#chart-container svg.chart-overlay").waitFor();
  return { page, requests };
}

test("UF3: Signals is the first research tab, off by default; actionable and research are separate with evidence beside the table", async () => {
  const buy = syntheticSignal({ validation_stage: "FORWARD_PASS", side: "BUY", symbol: "ETHUSDT", timeframe: "1d" });
  const research = syntheticSignal({ validation_stage: "FORWARD_TESTING", reason_codes: ["STAGE_NOT_FORWARD_PASS", "DATA_STALE"] });
  const signals = { items: [buy, research], list: (url, json) => json(syntheticPage(url.searchParams.get("stage") === "FAIL" ? [] : [buy, research], { scanned: 5000 })) };
  const { page, requests } = await openSignalsDesk({ signals });
  try {
    assert.equal(await page.locator("#of-research-tabs [role=tab]").first().innerText(), "Signals");
    assert.equal(await page.locator("#of-tab-signals").getAttribute("aria-selected"), "true");
    assert.match(await page.locator("#of-signals").innerText(), /SIGNALS is off/);
    assert.equal(requests.filter((request) => request.path.startsWith("/api/signals")).length, 0, "nothing is read while SIGNALS is off");
    await page.locator("#signals-turn-on").click();
    await page.locator("#signals-actionable table").waitFor();
    assert.equal(await page.locator("#pro-signals").getAttribute("aria-pressed"), "true", "the same SIGNALS switch as the toolbar");
    assert.equal(await page.locator("#signals-actionable-heading").innerText(), "Actionable (1)");
    assert.match(await page.locator("#signals-actionable").innerText(), /synthetic-strategy v1[\s\S]*ETHUSDT · 1d \(Spot\)[\s\S]*BUY[\s\S]*FORWARD_PASS/);
    assert.equal(await page.locator("#signals-research-heading").innerText(), "Research signals (1)");
    assert.deepEqual(await page.locator("#signals-research th").allInnerTexts(), ["Strategy", "Symbol · timeframe", "Side", "Stage", "Reason", "Candle close"]);
    assert.match(await page.locator("#signals-research tbody").innerText(), /NO_TRADE[\s\S]*FORWARD_TESTING[\s\S]*STAGE_NOT_FORWARD_PASS \+1[\s\S]*2026-10-15 23:59 UTC/);
    assert.match(await page.locator("#signals-incomplete").innerText(), /List may be incomplete/);
    // Evidence opens beside the table (keyboard: the strategy cell is a button).
    await page.locator(`#signals-actionable .signal-open[data-signal-id="${buy.signal_id}"]`).focus();
    await page.keyboard.press("Enter");
    await page.locator("#signal-evidence h3").waitFor();
    const evidence = await page.locator("#signal-evidence").innerText();
    assert.match(evidence, /ACTIONABLE_SIMULATED[\s\S]*Strategy sha256\s+a{64}[\s\S]*Validation stage\s+FORWARD_PASS[\s\S]*Snapshot\s+synthetic-snapshot-1[\s\S]*Dataset sha256\s+b{64}/);
    assert.match(evidence, /ema_20\s+101\.5[\s\S]*SIMULATED levels — not an order[\s\S]*Entry\s+100\.00[\s\S]*Stop\s+95\.00[\s\S]*Target\s+110\.00[\s\S]*Size \(fraction of account\)\s+0\.02/);
    const box = await page.locator("#signal-evidence").boundingBox();
    const tableBox = await page.locator("#signals-research table").boundingBox();
    assert.ok(box.x > tableBox.x + tableBox.width - 1, "the evidence sits beside the table");
    if (process.env.UI_SCREENSHOT_DIR) {
      await page.locator("#of-research").scrollIntoViewIfNeeded();
      await page.screenshot({ path: `${process.env.UI_SCREENSHOT_DIR}/uf3-evidence-SYNTHETIC.png` });
    }
    // Filters reach the API; an empty filtered list shows NO_TRADE.
    await page.locator("#signal-filter-stage").focus();
    await page.locator("#signal-filter-stage").selectOption("FAIL");
    await page.locator("#signals-notrade").waitFor();
    assert.match(await page.locator("#signals-notrade").innerText(), /^NO_TRADE — no strategy has reached FORWARD_PASS for these filters$/m);
    assert.equal(await page.evaluate(() => document.activeElement.id), "signal-filter-stage", "focus stays on the filter");
    assert.ok(requests.some((request) => request.path === "/api/signals" && request.search === "?stage=FAIL"));
    assert.ok(requests.every((request) => request.method === "GET"), "the panel only reads");
    assert.equal(await page.locator("#of-signals button", { hasText: /buy|sell|order|trade/i }).count(), 0, "no order or trade button");
  } finally {
    await page.close();
  }
});

test("UF3: with the signals API down the panel says so and shows no signal", async () => {
  const signals = { items: [], list: (url, json) => json({ code: "SIGNALS_STORAGE_UNAVAILABLE" }, 503) };
  const { page } = await openSignalsDesk({ signals, preferences: { mode: "beginner", visible: ["ema-20"], signals: true } });
  try {
    await page.locator("#signals-status[data-state=error]").waitFor();
    assert.match(await page.locator("#signals-status").innerText(), /^Signals unavailable — The local research API or its signal storage is unavailable\. \[SIGNALS_STORAGE_UNAVAILABLE\] No signal is shown\.$/);
    assert.equal(await page.locator("#signals-actionable").count(), 0);
  } finally {
    await page.close();
  }
});
