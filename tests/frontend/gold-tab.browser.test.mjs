// #713 part 2 in the browser: the Gold tab (XAU-USDT PERP from OF2, PAXG/USDT
// from the gold research API) and the order_flow block in the panels. Every API
// response below is SYNTHETIC (labelled; not market data or real results). No
// network is used.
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
const now = () => Date.now();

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

async function openDesk({ gold = null, recorder = null, preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single", served = null, verdicts = { items: [] }, market = "spot", futures = null, width = 1440, height = 900, autoRefresh = "off", snapshot = null } = {}) {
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
    if (url.pathname.startsWith("/api/research/recorder/") && recorder) return recorder(url, json);
    if (url.pathname.startsWith("/api/research/gold/") && gold) return gold(url, json);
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
      const last = Math.floor(now() / ms) * ms;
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
const errorsOf = (page) => { const errors = []; page.on("pageerror", (error) => errors.push(error.message)); return errors; };
const H = 3_600_000;
const iso = (ms) => new Date(ms).toISOString().replace(".000Z", "Z");
const NOT_RECORDED = { recorded: false, reason: "ORDER_FLOW_NOT_RECORDED (the recorder covers BTCUSDT and ETHUSDT only)" };

// SYNTHETIC XAUUSDT OF2 body (shaped like GET /api/research/futures/XAUUSDT, #718): 1h with mark, 1d without.
function xauBody(interval, count = 60) {
  const step = interval === "1d" ? 24 * H : H;
  const start = Math.floor(now() / step) * step - count * step;
  const candle = (i, base = 3700) => ({ open_time: iso(start + i * step), close_time: iso(start + (i + 1) * step), open: String(base + i), high: String(base + i + 6), low: String(base + i - 4), close: String(base + i + 2), volume: "120.5" });
  return {
    label: "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER", symbol: "XAUUSDT", market: "usdm", research_only: true, temporal_context: "RESEARCH_SNAPSHOT", interval,
    window: { start: iso(start), end: iso(start + count * step), limit: 500 },
    perp_candles: Array.from({ length: count }, (_, i) => candle(i)),
    premium_index: Array.from({ length: count }, (_, i) => ({ ...candle(i, 0), open: "0.0001", high: "0.0002", low: "0.00005", close: "0.00012", volume: "0" })),
    funding: [{ funding_time: iso(start + 8 * H), funding_rate: "0.00010000" }], funding_interval_ms: 8 * H,
    mark_candles: interval === "1h" ? Array.from({ length: count }, (_, i) => candle(i)) : null,
    mark_unavailable_reason: interval === "1d" ? "MARK_NOT_STORED_AT_1D (the XAU forward check stores mark at 1h only)" : null,
    provenance: ["klines", "premium", "funding"].map((dataset) => ({ dataset, interval, venue: "BINANCE-USDM", fetched_at: "2026-12-10T06:00:00Z" })),
    order_flow: NOT_RECORDED, data_folder: "xau-forward/um-futures",
    authority: { qualification_authorized: false, approval_authorized: false, execution_authorized: false },
  };
}
const XAU_REASON = "XAUUSDT is validated at 1h, 1d only (the files the XAU forward check stores).";
// SYNTHETIC OF2: XAUUSDT at 1h and 1d; any other interval refused as the API refuses it.
const futuresApi = (url, json) => {
  const interval = url.searchParams.get("interval");
  // SYNTHETIC GET /api/research/futures/timeframes (#768): XAUUSDT lists 1h and 1d only (refused intervals are left out, as the API does).
  if (url.pathname.endsWith("/timeframes")) return json({ research_only: true, instruments: [{ symbol: url.searchParams.get("symbol"), market: "usdm", timeframes: url.searchParams.get("symbol") === "XAUUSDT" ? [{ timeframe: "1h", stale: false }, { timeframe: "1d", stale: false }] : [], invalid: [] }] });
  if (url.pathname.endsWith("/XAUUSDT")) {
    return ["1h", "1d"].includes(interval) ? json(xauBody(interval)) : json({ code: "FUTURES_INTERVAL_NOT_VALIDATED", title: "Futures research data unavailable", detail: XAU_REASON }, 422);
  }
  return json({ code: "FUTURES_DATA_NOT_FOUND", title: "Futures research data unavailable", detail: "SYNTHETIC: no file" }, 404);
};
// SYNTHETIC PAXG body (shaped like GET /api/research/gold/PAXGUSDT, #718): a fixed snapshot fetched 2026-11-20 08:15 UTC.
const PAXG_FETCHED = "2026-11-20T08:15:00Z";
function paxgBody(interval, count = 80) {
  const step = interval === "1h" ? H : 4 * H;
  const end = Date.parse("2026-11-20T08:00:00Z");
  const start = end - count * step;
  return {
    label: "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER", symbol: "PAXGUSDT", instrument_id: "PAXG-USDT-SPOT", market: "spot", research_only: true, temporal_context: "RESEARCH_SNAPSHOT", interval,
    window: { start: iso(start), end: iso(end), limit: 500 },
    candles: Array.from({ length: count }, (_, i) => ({ open_time: iso(start + i * step), close_time: iso(start + (i + 1) * step), open: String(2600 + i), high: String(2604 + i), low: String(2597 + i), close: String(2601 + i), volume: "3.25" })),
    provenance: { file: `gold/PAXGUSDT_${interval}.csv`, source: "binance-spot-public", venue: "BINANCE-SPOT", file_sha256: "a".repeat(64), fetched_at: PAXG_FETCHED, first: iso(start), last: iso(end - step), rows: count, accepted_exchange_events: [] },
    order_flow: { recorded: false, reason: "ORDER_FLOW_NOT_RECORDED (the recorder covers BTCUSDT and ETHUSDT only)" },
    authority: { qualification_authorized: false, approval_authorized: false, execution_authorized: false },
  };
}
const GOLD_REASON = "PAXGUSDT is validated at 1h, 4h only (the gold-study files).";
const goldApi = (url, json) => (["1h", "4h"].includes(url.searchParams.get("interval"))
  ? json(paxgBody(url.searchParams.get("interval")))
  : json({ code: "GOLD_INTERVAL_NOT_VALIDATED", title: "Gold research data unavailable", detail: GOLD_REASON }, 422));

async function pick(page, key) {
  await page.locator("#symbol-button").click();
  await page.locator("#symbol-venue-gold").click();
  await page.locator(`#symbol-rows [data-symbol-key="${key}"]`).click();
}
const refusedTitle = (page, id) => page.locator(`#timeframe-menu [data-control="interval-menu-${id}"], [data-control="interval-menu-${id}"]`).first().evaluate((node) => ({ disabled: node.disabled, title: node.title }));

test("#713: Gold tab XAU-USDT PERP: OF2 research data at 1h and 1d only (others disabled with the API's reason), the gold-perpetual note, the 1d mark note, panels say order flow is not recorded", async () => {
  const { page } = await openDesk({ market: "spot", timeframe: "1h", futures: futuresApi, gold: goldApi, preferences: { mode: "pro", visible: [], volume: false, signals: false } });
  const errors = errorsOf(page);
  try {
    await page.locator("#chart-container .lw-root").waitFor();
    await page.locator("#symbol-button").click();
    await page.locator("#symbol-venue-gold").click();
    assert.deepEqual(await page.locator("#symbol-rows .symbol-pair").allInnerTexts(), ["XAU-USDT PERP", "PAXG/USDT"]);
    assert.match(await page.locator('#symbol-rows [data-symbol-key="XAU-USDT-PERP"]').innerText(), /XAU-USDT PERP[\s\S]*Research data[\s\S]*Binance gold perpetual, 24\/7, funding — not broker spot XAU\/USD/);
    await page.locator('#symbol-rows [data-symbol-key="XAU-USDT-PERP"]').click();
    assert.equal(await page.locator("#symbol-button").innerText(), "XAUUSDT PERP ▾");
    assert.equal(await page.locator('#of-market [data-market="futures"]').getAttribute("aria-pressed"), "true");
    await page.locator("#chart-container .lw-root").waitFor();
    assert.match(await page.locator("#chart-futures-research").innerText(), /^RESEARCH DATA, as of 2026-12-10 06:00 UTC, not current market data · XAUUSDT perpetual/);
    assert.equal(await page.locator("#chart-xau-note").innerText(), "Binance gold perpetual, 24/7, funding — not broker spot XAU/USD.");
    assert.equal(await page.locator("#chart-mark-note").count(), 0, "1h has mark: no 1d note");
    // U3: the timeframes list (one read, no probes) marks 4h "no data"; reading it gets the API's refusal,
    // and from then on 4h is disabled with the API's own reason. 1d stays selectable.
    await page.waitForFunction(() => document.querySelector('[data-control="interval-menu-4h"]')?.dataset.futuresData === "none", null, { timeout: 15000 });
    await page.locator('[data-timeframe="4h"], [data-control="interval-shortcut-4h"]').first().click();
    await page.waitForFunction(() => document.querySelector('[data-control="interval-menu-4h"]')?.disabled === true, null, { timeout: 15000 });
    assert.deepEqual(await refusedTitle(page, "4h"), { disabled: true, title: `4 hours: ${XAU_REASON}` });
    assert.equal(await page.locator('[data-control="interval-menu-1d"]').evaluate((node) => node.disabled), false);
    // 1d: the API's MARK_NOT_STORED_AT_1D note is shown.
    await page.locator('[data-timeframe="1d"], [data-control="interval-shortcut-1d"]').first().click();
    await page.locator("#chart-mark-note").waitFor();
    assert.equal(await page.locator("#chart-mark-note").innerText(), "No mark price at 1d: MARK_NOT_STORED_AT_1D (the XAU forward check stores mark at 1h only)");
    // The picker reopens on Gold with XAU current.
    await page.locator("#symbol-button").click();
    assert.equal(await page.locator("#symbol-venue-gold").getAttribute("aria-selected"), "true");
    assert.equal(await page.locator('#symbol-rows [data-symbol-key="XAU-USDT-PERP"]').getAttribute("aria-current"), "true");
    await page.locator("#symbol-close").click();
    // 3 panels: each says order flow is not recorded for XAUUSDT (the API's order_flow block).
    await page.locator('#layout-switch [data-layout="panels"]').click();
    await page.waitForFunction(() => document.querySelectorAll("#of-panels .order-flow-note").length === 3);
    assert.deepEqual([...new Set(await page.locator("#of-panels .order-flow-note").allInnerTexts())], ["Order flow not recorded for this symbol (XAUUSDT)."]);
    assert.equal(await page.locator("#of-panels .order-flow-note").first().getAttribute("title"), NOT_RECORDED.reason);
    await page.locator('#layout-switch [data-layout="single"]').click();
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("#713: Gold tab PAXG/USDT: charted from the gold API (1h, 4h), research only with 'data to' the file's fetched_at; other intervals disabled; panels say order flow is not recorded; Spot restores its chip", async () => {
  const { page, requests } = await openDesk({ market: "spot", timeframe: "4h", futures: futuresApi, gold: goldApi, preferences: { mode: "pro", visible: ["ema-20"], volume: true, signals: false } });
  const errors = errorsOf(page);
  try {
    await page.locator("#chart-container .lw-root").waitFor();
    await pick(page, "PAXG-USDT-SPOT");
    assert.equal(await page.locator("#symbol-button").innerText(), "PAXG/USDT ▾");
    await page.waitForFunction(() => document.querySelector("#chart-gold-research"));
    assert.equal(await page.locator("#of-pending").isVisible(), false, "no 'Market data pending' card");
    assert.match(await page.locator("#chart-gold-research").innerText(), /^RESEARCH ONLY · data to 2026-11-20 08:15 UTC · PAXG\/USDT 4h candles from the gold-study files: a fixed snapshot that ends at its fetch time, not live data\./);
    assert.equal(await page.locator("#chart-heading").innerText(), "PAXG/USDT");
    const model = await page.evaluate(() => document.querySelector("#chart-container").chartModel);
    assert.equal(model.bars.length, 80);
    assert.equal(model.bars.at(-1).close, 2680, "the served last close, as served");
    assert.equal(await page.locator("#desk-freshness").innerText(), "Data: RESEARCH · PAXG 4h · data to 2026-11-20 08:15 UTC");
    assert.match(await page.locator("#of-status").innerText(), /DATA\s*RESEARCH · data to 2026-11-20 08:15/);
    assert.match(await page.locator("#decision-note").innerText(), /not on PAXG research data/);
    // Only the gold API's validated intervals: 1d refused with its reason.
    await page.waitForFunction(() => document.querySelector('[data-control="interval-menu-1d"]')?.disabled === true, null, { timeout: 15000 });
    assert.deepEqual(await refusedTitle(page, "1d"), { disabled: true, title: `1 day: ${GOLD_REASON}` });
    assert.ok(requests.some((item) => item.path === "/api/research/gold/PAXGUSDT" && /interval=4h/.test(item.search)));
    assert.ok(!requests.some((item) => item.path.startsWith("/api/research/futures/PAXG")), "PAXG never asks OF2");
    // 3 panels: the order_flow block instead of empty panels.
    await page.locator('#layout-switch [data-layout="panels"]').click();
    // (The Futures-only Liquidation map stays minimised outside Futures, as on Spot.)
    await page.waitForFunction(() => document.querySelectorAll("#of-panels .of-panel:not(.is-minimised) .empty-state").length === 2);
    assert.deepEqual([...new Set(await page.locator("#of-panels .of-panel:not(.is-minimised) .empty-state").allInnerTexts())], ["Order flow not recorded for this symbol (PAXGUSDT)."]);
    await page.locator('#layout-switch [data-layout="single"]').click();
    // Back to Spot: the Spot chip again, no gold note.
    await page.locator('#of-market [data-market="spot"]').click();
    await page.waitForFunction(() => !document.querySelector("#chart-gold-research") && document.querySelector("#desk-freshness").dataset.market !== "gold");
    assert.doesNotMatch(await page.locator("#desk-freshness").innerText(), /PAXG/);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("#713: PAXG/USDT when the gold API fails closed (503): nothing is drawn, the reason is said", async () => {
  const gold = (url, json) => json({ code: "GOLD_DATA_NOT_CONFIGURED", title: "Gold research data unavailable", detail: "SYNTHETIC: Set the root." }, 503);
  const { page } = await openDesk({ market: "spot", timeframe: "4h", futures: futuresApi, gold, preferences: { mode: "pro", visible: [], volume: false, signals: false } });
  const errors = errorsOf(page);
  try {
    await page.locator("#chart-container .lw-root").waitFor();
    await pick(page, "PAXG-USDT-SPOT");
    await page.locator("#chart-container .futures-blocked").waitFor();
    assert.match(await page.locator("#chart-container .futures-blocked").innerText(), /^The gold research data folder is not configured on this machine\. Nothing is drawn\.\s*GOLD_DATA_NOT_CONFIGURED$/);
    assert.equal(await page.locator("#chart-container .lw-root").count(), 0);
    assert.match(await page.locator("#desk-freshness").innerText(), /^Data: PAXG unavailable · GOLD_DATA_NOT_CONFIGURED$/);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});
