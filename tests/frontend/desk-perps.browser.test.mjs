// #762 follow-up in the browser: the added perpetuals in the symbol picker's
// BINANCE USDⓈ-M PERP tab, from GET /api/research/futures/desk-perps. Every API
// response below is SYNTHETIC (labelled; not market data or real validation
// results). No network is used.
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
const H = 3_600_000;
const START = Math.floor(Date.now() / H) * H - 120 * H;
const iso = (ms) => new Date(ms).toISOString().replace(".000Z", "Z");
const COINS = [["BTC-USDT-SPOT", "BTCUSDT"], ["ETH-USDT-SPOT", "ETHUSDT"], ["BNB-USDT-SPOT", "BNBUSDT"], ["SOL-USDT-SPOT", "SOLUSDT"], ["XRP-USDT-SPOT", "XRPUSDT"]];
const AUTHORITY = { qualification_authorized: false, approval_authorized: false, execution_authorized: false };

let server;
let origin;
let browser;
test.before(async () => {
  server = createServer(async (request, response) => {
    try {
      const raw = new URL(request.url, "http://localhost").pathname;
      const path = resolve(root, "." + (raw === "/" ? "/index.html" : raw));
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

// SYNTHETIC OF2 body. DOGEUSDT's older block says recorded: true (the recorder *can* record it).
function futuresBody(symbol) {
  const candle = (i, base = 1) => ({ open_time: iso(START + i * H), close_time: iso(START + (i + 1) * H), open: String(base + i * 0.001), high: String(base + i * 0.001 + 0.006), low: String(base + i * 0.001 - 0.004), close: String(base + i * 0.001 + 0.002), volume: "12.5" });
  return {
    label: "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER", symbol, market: "usdm", research_only: true, temporal_context: "RESEARCH_SNAPSHOT", interval: "1h",
    window: { start: iso(START), end: iso(START + 120 * H), limit: 500 },
    perp_candles: Array.from({ length: 120 }, (_, i) => candle(i)),
    premium_index: Array.from({ length: 120 }, (_, i) => ({ ...candle(i, 0), open: "0.0001", high: "0.0002", low: "0.00005", close: "0.00012", volume: "0" })),
    funding: [{ funding_time: iso(START + 8 * H), funding_rate: "0.00010000" }], funding_interval_ms: 8 * H, mark_candles: null, mark_unavailable_reason: "MARK_FILE_NOT_FETCHED",
    provenance: ["klines", "premium", "funding"].map((dataset) => ({ dataset, interval: "1h", venue: "BINANCE-USDM", fetched_at: "2026-12-18T00:00:00Z" })),
    order_flow: symbol === "DOGEUSDT" || symbol === "BTCUSDT" ? { recorded: true, reason: null } : { recorded: false, reason: "SYNTHETIC older reason" },
    authority: AUTHORITY,
  };
}
const FLOW = { recorded: false, reason: "ORDER_FLOW_NOT_RECORDED (the recorder does not record this symbol)" };
const entry = (symbol) => ({ symbol, shown: true, instrument_id: `${symbol.replace(/USDT$/, "")}-USDT-PERP`, venue: "BINANCE-USDM", intervals: ["1h", "4h", "1d"], fetched_at: "2026-12-18T00:00:00Z", last_1h_close: "2026-12-18T00:00:00Z", order_flow: FLOW });
const DESK_PERPS = { label: "SYNTHETIC", market: "usdm", research_only: true, instruments: [entry("DOGEUSDT"), entry("LINKUSDT"), entry("AVAXUSDT")],
  hidden: [{ symbol: "ADAUSDT", shown: false, code: "FUTURES_DATA_NOT_FOUND", reason: "ADAUSDT klines 4h: no file fetched yet" }] };

async function openDesk({ deskPerps = DESK_PERPS } = {}) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15_000);
  const errors = [];
  const requests = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route(`${API}/**`, (route) => {
    const url = new URL(route.request().url());
    requests.push(url.pathname + url.search);
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname === "/api/research/futures/desk-perps") return deskPerps ? json(deskPerps) : json({ code: "LOCAL_HOST_REQUIRED", detail: "SYNTHETIC: older API" }, 421);
    if (url.pathname.endsWith("/symbols") && url.pathname.includes("/spot/")) return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: COINS.map(([instrument_id, symbol]) => ({ instrument_id, symbol, venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" })) });
    if (url.pathname.endsWith("/candles")) { const id = url.pathname.split("/").at(-2); return json(createSnapshot({ instrumentId: id, symbol: COINS.find(([c]) => c === id)[1], timeframe: url.searchParams.get("timeframe"), count: 60 })); }
    if (url.pathname.startsWith("/api/research/futures/") && !url.pathname.endsWith("/symbols")) return ["1h", "4h"].includes(url.searchParams.get("interval")) ? json(futuresBody(url.pathname.split("/").at(-1))) : json({ code: "FUTURES_DATA_NOT_FOUND" }, 404);
    if (url.pathname.endsWith("/forward/verdicts")) return json({ items: [] });
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  await page.routeWebSocket(/stream\.binance\.com/, () => {});
  await page.route(/^https:\/\/f?api\.binance\.com\//, (route) => route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: "[]" }));
  await page.goto(`${origin}/#charts`);
  await page.locator("#chart-container svg.chart-overlay").waitFor();
  return { page, errors, requests };
}
const tabRows = (page) => page.locator("#symbol-rows .symbol-row").evaluateAll((rows) => rows.map((row) => [row.dataset.symbolKey, row.innerText.replace(/\s+/g, " ").trim()]));

test("#762: validated added perps follow the five in the PERP tab; hidden ones are listed nowhere; Spot and Gold tabs unchanged", async () => {
  const before = await openDesk({ deskPerps: null });
  const after = await openDesk();
  try {
    const tabs = {};
    for (const [name, { page }] of [["before", before], ["after", after]]) {
      await page.locator("#symbol-button").click();
      tabs[name] = { spot: await tabRows(page) };
      await page.locator("#symbol-venue-perp").click();
      if (name === "after") await page.waitForFunction(() => document.querySelectorAll("#symbol-rows .symbol-row").length === 8);
      tabs[name].perp = await tabRows(page);
      tabs[name].count = await page.locator("#symbol-count").innerText();
      await page.locator("#symbol-venue-gold").click();
      tabs[name].gold = await tabRows(page);
      await page.keyboard.press("Escape");
    }
    assert.deepEqual(tabs.after.spot, tabs.before.spot, "Spot tab as today");
    assert.deepEqual(tabs.after.gold, tabs.before.gold, "Gold tab as today");
    assert.deepEqual(tabs.after.perp.slice(0, 5), tabs.before.perp, "the five perps as today, first");
    assert.equal(tabs.before.perp.length, 5, "a failed read keeps today's five");
    assert.deepEqual(tabs.after.perp.slice(5).map(([key]) => key), ["DOGE-USDT-PERP", "LINK-USDT-PERP", "AVAX-USDT-PERP"]);
    assert.match(tabs.after.perp[5][1], /^DOGE-USDT PERP BINANCE USDⓈ-M Research data — Research data \(OF2 API\), not current market data$/);
    assert.equal(tabs.after.count, "8 pairs");
    assert.equal(await after.page.evaluate(() => document.body.innerText.includes("ADAUSDT") || document.body.innerText.includes("ADA-USDT")), false, "a hidden coin is shown nowhere");
    assert.deepEqual([...before.errors, ...after.errors], []);
  } finally {
    await before.page.close();
    await after.page.close();
  }
});

test("#762: choosing DOGE opens its research perpetual; the order-flow note comes from desk-perps (not recorded), not the older block", async () => {
  const { page, errors, requests } = await openDesk();
  try {
    await page.locator("#symbol-button").click();
    await page.locator("#symbol-venue-perp").click();
    await page.locator('#symbol-rows [data-symbol-key="DOGE-USDT-PERP"]').click();
    assert.equal(await page.locator("#symbol-button").innerText(), "DOGEUSDT PERP ▾");
    assert.equal(await page.locator('#of-market [data-market="futures"]').getAttribute("aria-pressed"), "true");
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length > 0);
    assert.ok(requests.some((path) => path.startsWith("/api/research/futures/DOGEUSDT?interval=")), "the OF2 research API serves its candles");
    await page.locator('#layout-switch button[data-layout="panels"]').click();
    await page.locator("#of-panels .order-flow-note").first().waitFor();
    assert.match(await page.locator("#of-panels .order-flow-note").first().innerText(), /^Order flow not recorded for this symbol \(DOGEUSDT\)\.$/);
    assert.equal(await page.locator("#of-panels .order-flow-note").first().getAttribute("title"), FLOW.reason);
    // Today's perps keep their own block: BTC (recorded) shows no note.
    await page.locator('#layout-switch button[data-layout="single"]').click();
    await page.locator("#symbol-button").click();
    await page.locator("#symbol-venue-perp").click();
    await page.locator('#symbol-rows [data-symbol-key="BTC-USDT-PERP"]').click();
    await page.locator('#layout-switch button[data-layout="panels"]').click();
    await page.waitForFunction(() => document.querySelector("#symbol-button").textContent.startsWith("BTCUSDT PERP"));
    await page.waitForTimeout(800);
    assert.equal(await page.locator("#of-panels .order-flow-note").count(), 0);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});
