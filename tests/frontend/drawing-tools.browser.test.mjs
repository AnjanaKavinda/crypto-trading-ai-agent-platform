// Drawing tools on Spot, Futures and gold: "Clear my drawings" clears the key
// the chart on screen draws from; the Spot-only short note; the Text tool's
// box; Select + Delete / × removes one drawing. Every API response, price and
// drawing below is SYNTHETIC (labelled; not market data or real results). The
// drawings live only in each test page's own fresh storage. No network is used.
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

async function openDesk({ seed = null, gold = null, recorder = null, preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single", served = null, verdicts = { items: [] }, market = "spot", futures = null, width = 1440, height = 900, autoRefresh = "off", snapshot = null } = {}) {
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
  // SYNTHETIC drawings, seeded once into this fresh page's own storage.
  if (seed) await page.addInitScript((entries) => { if (sessionStorage.getItem("drawings-seeded")) return; for (const [key, value] of entries) localStorage.setItem(key, JSON.stringify(value)); sessionStorage.setItem("drawings-seeded", "1"); }, seed);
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
// SYNTHETIC OF2 body for any perpetual (prices about 100), 1h and 4h.
function perpBody(symbol, interval, count = 80) {
  const step = interval === "1h" ? H : 4 * H;
  const start = Math.floor(now() / step) * step - count * step;
  const candle = (i, base = 100) => ({ open_time: iso(start + i * step), close_time: iso(start + (i + 1) * step), open: String(base + i * 0.05), high: String(base + i * 0.05 + 0.6), low: String(base + i * 0.05 - 0.4), close: String(base + i * 0.05 + 0.2), volume: "12.5" });
  return {
    label: "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER", symbol, market: "usdm", research_only: true, temporal_context: "RESEARCH_SNAPSHOT", interval,
    window: { start: iso(start), end: iso(start + count * step), limit: 500 },
    perp_candles: Array.from({ length: count }, (_, i) => candle(i)),
    premium_index: [], funding: [], funding_interval_ms: 8 * H, mark_candles: null, mark_unavailable_reason: "MARK_FILE_NOT_FETCHED (SYNTHETIC)",
    provenance: ["klines", "premium", "funding"].map((dataset) => ({ dataset, interval, venue: "BINANCE-USDM", fetched_at: "2026-12-10T06:00:00Z" })),
    authority: { qualification_authorized: false, approval_authorized: false, execution_authorized: false },
  };
}
const futuresApi = (url, json) => (["1h", "4h"].includes(url.searchParams.get("interval"))
  ? json(perpBody(url.pathname.split("/").at(-1), url.searchParams.get("interval")))
  : json({ code: "FUTURES_DATA_NOT_FOUND", title: "Futures research data unavailable", detail: "SYNTHETIC: no file" }, 404));
const PAXG_FETCHED = "2026-11-20T08:15:00Z";
const goldApi = (url, json) => {
  const interval = url.searchParams.get("interval");
  if (!["1h", "4h"].includes(interval)) return json({ code: "GOLD_INTERVAL_NOT_VALIDATED", title: "Gold research data unavailable", detail: "SYNTHETIC" }, 422);
  const step = interval === "1h" ? H : 4 * H;
  const end = Date.parse("2026-11-20T08:00:00Z");
  const start = end - 60 * step;
  return json({ symbol: "PAXGUSDT", instrument_id: "PAXG-USDT-SPOT", market: "spot", research_only: true, interval,
    candles: Array.from({ length: 60 }, (_, i) => ({ open_time: iso(start + i * step), close_time: iso(start + (i + 1) * step), open: String(2600 + i), high: String(2604 + i), low: String(2597 + i), close: String(2601 + i), volume: "3.25" })),
    provenance: { fetched_at: PAXG_FETCHED, file_sha256: "a".repeat(64) }, order_flow: { recorded: false, reason: "SYNTHETIC" } });
};
const KEY = (instrument, timeframe) => `spot-research.drawings.v1:${instrument}:${timeframe}`;
const SPOT_KEY = KEY("BTC-USDT-SPOT", "4h");
const PERP_KEY = KEY("BTC-USDT-PERP", "4h");
const GOLD_KEY = KEY("PAXG-USDT-SPOT", "4h");
// SYNTHETIC drawings (an anchor time inside each chart's candles is not needed for the stored count).
const hline = (price, time = "2026-01-01T04:00:00Z") => ({ type: "hline", anchors: [{ time, price }] });
const stored = (page, key) => page.evaluate((k) => JSON.parse(localStorage.getItem(k) ?? "null"), key);
const count = (page) => page.locator("#chart-container .user-drawings").getAttribute("data-drawing-count");
const PRO = { mode: "pro", visible: [], volume: false, signals: false };
async function pickGold(page, key) {
  await page.locator("#symbol-button").click();
  await page.locator("#symbol-venue-gold").click();
  await page.locator(`#symbol-rows [data-symbol-key="${key}"]`).click();
}

test("Clear my drawings clears only the key the chart on screen draws from: Futures leaves Spot intact, Spot leaves Futures intact, gold its own", async () => {
  const seed = [[SPOT_KEY, [hline(99)]], [PERP_KEY, [hline(100.5), hline(101)]], [GOLD_KEY, [hline(2620)]]];
  const { page } = await openDesk({ seed, market: "spot", timeframe: "4h", futures: futuresApi, gold: goldApi, preferences: PRO });
  const errors = errorsOf(page);
  try {
    await page.locator("#chart-container .user-drawings").waitFor({ state: "attached" });
    assert.equal(await count(page), "1", "Spot draws the Spot key");
    // Futures: draws and clears the perpetual's key; the Spot key stays.
    await page.locator('#of-market [data-market="futures"]').click();
    await page.waitForFunction(() => document.querySelector("#chart-container .user-drawings")?.dataset.drawingCount === "2");
    await page.locator('[data-drawing-tool="clear"]').click();
    await page.waitForFunction(() => document.querySelector("#chart-container .user-drawings")?.dataset.drawingCount === "0");
    assert.equal(await stored(page, PERP_KEY), null, "the Futures key is cleared");
    assert.deepEqual(await stored(page, SPOT_KEY), [hline(99)], "the Spot key is untouched");
    // Spot: clears the Spot key; a Futures drawing made meanwhile stays.
    await page.evaluate(([k, v]) => localStorage.setItem(k, JSON.stringify(v)), [PERP_KEY, [hline(102)]]);
    await page.locator('#of-market [data-market="spot"]').click();
    await page.waitForFunction(() => document.querySelector("#chart-container .user-drawings")?.dataset.drawingCount === "1");
    await page.locator('[data-drawing-tool="clear"]').click();
    await page.waitForFunction(() => document.querySelector("#chart-container .user-drawings")?.dataset.drawingCount === "0");
    assert.equal(await stored(page, SPOT_KEY), null);
    assert.deepEqual(await stored(page, PERP_KEY), [hline(102)], "the Futures key is untouched");
    // Gold (PAXG): its own key only.
    await pickGold(page, "PAXG-USDT-SPOT");
    await page.waitForFunction(() => document.querySelector("#chart-gold-research") && document.querySelector("#chart-container .user-drawings")?.dataset.drawingCount === "1");
    await page.locator('[data-drawing-tool="clear"]').click();
    await page.waitForFunction(() => document.querySelector("#chart-container .user-drawings")?.dataset.drawingCount === "0");
    assert.equal(await stored(page, GOLD_KEY), null);
    assert.deepEqual(await stored(page, PERP_KEY), [hline(102)]);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("Short tool: 'Spot cannot short' on Spot only; the Text tool brings its note box into view and focuses it", async () => {
  const { page } = await openDesk({ market: "spot", timeframe: "4h", futures: futuresApi, gold: goldApi, preferences: PRO });
  const errors = errorsOf(page);
  const shortTitle = () => page.locator('[data-drawing-tool="short"]').getAttribute("title");
  try {
    await page.locator("#chart-container .user-drawings").waitFor({ state: "attached" });
    assert.match(await shortTitle(), /Spot cannot short — research only/);
    await page.locator('#of-market [data-market="futures"]').click();
    await page.waitForFunction(() => !/cannot short/.test(document.querySelector('[data-drawing-tool="short"]')?.title ?? "x"));
    assert.match(await shortTitle(), /^Short position: click entry, stop, target — /);
    await page.locator('[data-drawing-tool="note"]').click();
    assert.equal(await page.evaluate(() => document.activeElement?.id), "drawing-note-text");
    assert.equal(await page.locator("#drawing-note-text").isVisible(), true);
    await page.waitForFunction(() => { const r = document.querySelector("#drawing-note-text").getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; });
    const box = await page.locator("#drawing-note-text").boundingBox();
    const viewport = page.viewportSize();
    assert.ok(box && box.y >= 0 && box.y + box.height <= viewport.height, `note box in view: ${JSON.stringify(box)}`);
    await page.locator('[data-drawing-tool="cursor"]').click();
    await page.locator('#of-market [data-market="spot"]').click();
    await page.waitForFunction(() => /Spot cannot short/.test(document.querySelector('[data-drawing-tool="short"]')?.title ?? ""));
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("Select tool: click a drawing to select it; Delete removes only it, × removes only the next; same key, other keys untouched", async () => {
  const { page } = await openDesk({ market: "futures", timeframe: "4h", futures: futuresApi, gold: goldApi, preferences: PRO });
  const errors = errorsOf(page);
  try {
    await page.locator("#chart-container .lw-root").waitFor();
    // Three SYNTHETIC horizontal lines inside the visible range, plus a Spot one.
    const bars = await page.evaluate(() => document.querySelector("#chart-container").chartModel.bars);
    const prices = bars.slice(-20).flatMap((bar) => [bar.high, bar.low]);
    const lo = Math.min(...prices);
    const hi = Math.max(...prices);
    const levels = [lo + (hi - lo) * 0.25, lo + (hi - lo) * 0.5, lo + (hi - lo) * 0.75].map((p) => Number(p.toFixed(2)));
    const time = new Date(bars.at(-5).time * 1000).toISOString().replace(".000Z", "Z");
    await page.evaluate(([perp, spot, lines]) => { localStorage.setItem(perp, JSON.stringify(lines)); localStorage.setItem(spot, JSON.stringify([lines[0]])); }, [PERP_KEY, SPOT_KEY, levels.map((p) => hline(p, time))]);
    await page.locator('[data-drawing-tool="cursor"]').click();
    await page.waitForFunction(() => document.querySelector("#chart-container .user-drawings")?.dataset.drawingCount === "3");
    const lineAt = async (index) => page.evaluate((i) => {
      const overlay = document.querySelector("#chart-container .chart-overlay").getBoundingClientRect();
      const line = document.querySelector(`#chart-container .user-drawing[data-drawing-index="${i}"] line`);
      return { x: overlay.left + overlay.width * 0.4, y: overlay.top + Number(line.getAttribute("y1")) };
    }, index);
    // Select the middle line, Delete: only it goes.
    const middle = await lineAt(1);
    await page.mouse.click(middle.x, middle.y);
    await page.locator('#chart-container .user-drawing.selected[data-drawing-index="1"]').waitFor();
    assert.equal(await page.locator("#chart-container .user-drawing.selected").count(), 1);
    await page.keyboard.press("Delete");
    await page.waitForFunction(() => document.querySelector("#chart-container .user-drawings")?.dataset.drawingCount === "2");
    assert.deepEqual((await stored(page, PERP_KEY)).map((d) => d.anchors[0].price), [levels[0], levels[2]]);
    // Clicking empty space unselects; select the top line and remove it with ×.
    const top = await lineAt(1);
    await page.mouse.click(top.x, top.y);
    await page.locator("#chart-container .drawing-delete").waitFor();
    await page.locator("#chart-container .drawing-delete").click();
    await page.waitForFunction(() => document.querySelector("#chart-container .user-drawings")?.dataset.drawingCount === "1");
    assert.deepEqual((await stored(page, PERP_KEY)).map((d) => d.anchors[0].price), [levels[0]]);
    assert.equal(await page.locator("#chart-container .user-drawing.selected").count(), 0);
    // A drag (pan) never selects; the Spot key is untouched.
    const last = await lineAt(0);
    await page.mouse.move(last.x, last.y);
    await page.mouse.down();
    await page.mouse.move(last.x - 60, last.y, { steps: 5 });
    await page.mouse.up();
    assert.equal(await page.locator("#chart-container .user-drawing.selected").count(), 0, "a drag does not select");
    assert.deepEqual((await stored(page, SPOT_KEY)).map((d) => d.anchors[0].price), [levels[0]]);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});
