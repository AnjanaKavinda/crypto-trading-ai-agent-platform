// #705 in the browser: recorded (OF5) footprint and book history from the
// #699 / #703 API. Every API response, Binance message and trade below is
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
// #713 4a: the Single footprint test runs on a fixed clock. Every SYNTHETIC
// time it serves (research candles, recorder days and bars, Binance klines and
// trades) starts at 12:00 UTC on a fixed day and then runs at real speed, so
// the fixture's "today recorded up to two hours ago" never falls before
// today's start (between 00:00 and 02:00 UTC it did, and the test failed).
// The page reads its days from those served times, so its own clock is not
// faked. The other tests keep the real clock (offset 0).
const CLOCK_START = Date.UTC(2026, 11, 10, 12, 0, 0);
let clockOffset = 0;
const now = () => Date.now() + clockOffset;
const fixClock = () => { clockOffset = CLOCK_START - Date.now(); };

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

async function openDesk({ recorder = null, preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single", served = null, verdicts = { items: [] }, market = "spot", futures = null, width = 1440, height = 900, autoRefresh = "off", snapshot = null } = {}) {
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
const BM = "#panel-chart-heatmap .bookmap-v2";

// SYNTHETIC OF2 body shaped like GET /api/research/futures/{symbol} (not market data).
const H = 3_600_000;
function futuresBody(symbol = "BTCUSDT", interval = "4h", count = 30) {
  const step = interval === "1h" ? H : 4 * H;
  // SYNTHETIC: the research data ends at the last closed candle before now.
  const start = Math.floor(now() / step) * step - count * step;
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
  send({ e: "depthUpdate", E: now(), U: 99, u: 102, pu: 98, b: [["99.98", "2"], ["99.97", "1"], ["98.2", "1"]], a: [["100.02", "4"], ["101.8", "1"]] });
  for (let k = 0; k < 6; k += 1) send({ e: "aggTrade", p: (100 + (k % 3) * 0.01).toFixed(2), q: String(0.5 + k / 10), T: now(), m: k % 2 === 0 });
  return send;
}
const rangeOf = (text) => { const [, from, to] = text.match(/Showing candles (\d+)–(\d+)/); return { from: Number(from), to: Number(to), count: Number(to) - Number(from) + 1 }; };
const bm = (page) => page.locator(BM).evaluate((node) => ({ ...node.dataset, height: node.querySelector("canvas").height }));

async function trade(send, n = 30, spread = 0.03) {
  for (let k = 0; k < n; k += 1) {
    send({ e: "aggTrade", p: (100 + Math.sin(k) * spread).toFixed(2), q: String(0.2 + (k % 5) * 0.4), T: now(), m: k % 2 === 0 });
    send({ e: "depthUpdate", E: now(), U: 103 + 2 * k, u: 104 + 2 * k, pu: 102 + 2 * k, b: [["99.98", String(2 + (k % 3))], ["99.9", "0.5"], ["99.5", "1.5"], ["99.2", "2"]], a: [["100.02", String(4 + (k % 2))], ["100.1", "0.7"], ["100.5", "1.2"], ["100.8", "2"]] });
    await new Promise((resolve) => setTimeout(resolve, 60));
  }
}

// ---------------------------------------------------------------- #705
const errorsOf = (page) => { const errors = []; page.on("pageerror", (error) => errors.push(error.message)); return errors; };
const DAY_MS = 86_400_000;
const LABEL = "recorded (OF5) — not evidence";
const dayOf = (ms) => new Date(ms).toISOString().slice(0, 10);
// SYNTHETIC recorder: today and yesterday pulled and verified, the day before
// unverified, older days not pulled. Today's bars are OK up to two hours ago,
// then GAP (not recorded yet); each OK bar has two rows at the fixture price.
function syntheticRecorder({ requests }) {
  const at = now();
  const today = Math.floor(at / DAY_MS) * DAY_MS;
  const start = Math.floor(at / H) * H - 120 * H; // futuresBody(…, "1h", 120)
  const recordedUntil = Math.floor(at / H) * H - 2 * H;
  const served = new Map();
  const handler = (url, json) => {
    requests.push(url.pathname + url.search);
    if (url.pathname.endsWith("/days")) {
      return json({ label: LABEL, evidence: false, days: [
        { day: dayOf(today - 2 * DAY_MS), verified: false, reason: "SYNTHETIC sha256 mismatch" },
        { day: dayOf(today - DAY_MS), verified: true, reason: null }, { day: dayOf(today), verified: true, reason: null }] });
    }
    const from = Date.parse(url.searchParams.get("start"));
    const to = Date.parse(url.searchParams.get("end"));
    if (url.pathname.endsWith("/footprint")) {
      const bars = [];
      for (let t = from; t < to; t += H) {
        if (t >= recordedUntil) { bars.push({ t, status: "GAP", gap_minutes: 60 }); continue; }
        const price = Math.floor(100 + ((t - start) / H) * 0.1);
        const rows = [[String(price), "1.5", "0.25", 3, 1], [String(price + 1), "0.5", "2", 1, 4]];
        served.set(t, rows);
        bars.push({ t, status: "OK", rows, buy_volume: "2", sell_volume: "2.25" });
      }
      return json({ label: LABEL, evidence: false, market: "usdm", symbol: url.pathname.split("/")[5], timeframe: url.searchParams.get("timeframe"), row: "1",
        columns: ["price", "buy_volume", "sell_volume", "buy_trades", "sell_trades"], bars, provenance: [] });
    }
    // book: 5 s snapshots with two 5-USDT rows around 100.
    const snapshots = [];
    for (let t = Math.ceil(from / 5000) * 5000; t < to; t += 5000) snapshots.push({ t, status: "OK", bid: "99.98", ask: "100.02", lo: "95", hi: "105", rows: [["95", "3", "0"], ["100", "0", "4"]] });
    return json({ label: LABEL, evidence: false, market: url.pathname.split("/")[4], symbol: url.pathname.split("/")[5], row: "5", every_seconds: Number(url.searchParams.get("every")), columns: ["price", "bid_size", "ask_size"], snapshots, provenance: [] });
  };
  return { handler, served, recordedUntil };
}

test("#705: Single footprint (Futures BTC 1h): recorded cells exactly as served, GAP hatched and never filled, not-pulled / unverified states, the recorded → live handover; requests within the limits", async (t) => {
  fixClock();
  t.after(() => { clockOffset = 0; });
  const requests = [];
  const recorder = syntheticRecorder({ requests });
  const { page, sockets } = await openDesk({ recorder: recorder.handler, market: "futures", timeframe: "1h", futures: futuresApi, width: 1440, preferences: { mode: "pro", visible: [], volume: false, signals: false, chartStyle: "footprint" } });
  const errors = errorsOf(page);
  try {
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .footprint-cell.recorded").length > 0, null, { timeout: 15000 });
    // Yesterday's and today's recorder days are separate requests and only today's has the GAP bar:
    // wait for it too, or the read below can run before today's day is drawn (flaky on CI, noted on #760).
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .recorded-gap").length > 0, null, { timeout: 15000 });
    const drawn = await page.evaluate(() => ({
      cells: [...document.querySelectorAll("#chart-container .footprint-cell.recorded")].map((n) => [Number(n.dataset.low), Number(n.dataset.bid), Number(n.dataset.ask)]),
      gaps: [...document.querySelectorAll("#chart-container .recorded-gap")].map((n) => ({ minutes: Number(n.dataset.gapMinutes), fill: n.getAttribute("fill"), open: Number(n.dataset.open) })),
      status: document.querySelector("#chart-recorded-status")?.textContent ?? "",
      handover: document.querySelector("#chart-container .recorded-until-label")?.textContent ?? null,
    }));
    // Cells as served: bid = sell volume, ask = buy volume, at the 1 USDT rows (a coarser row sums whole rows only).
    assert.ok(drawn.cells.every(([low, bid, ask]) => Number.isInteger(low) && bid >= 0 && ask >= 0));
    const sums = drawn.cells.reduce((sum, [, bid, ask]) => sum + bid + ask, 0);
    assert.ok(Math.abs(sums / 4.25 - Math.round(sums / 4.25)) < 1e-9, `each recorded bar contributes exactly 4.25 (${sums})`);
    assert.ok(drawn.gaps.length > 0 && drawn.gaps.every((gap) => gap.minutes === 60 && /^url\(#recorded-gap-\d+\)$/.test(gap.fill)), JSON.stringify(drawn.gaps));
    const cellsInGap = await page.evaluate(() => {
      const gaps = [...document.querySelectorAll("#chart-container .recorded-gap")].map((n) => [Number(n.getAttribute("x")), Number(n.getAttribute("x")) + Number(n.getAttribute("width"))]);
      return [...document.querySelectorAll("#chart-container .footprint-cell")].filter((n) => gaps.some(([a, b]) => Number(n.getAttribute("x")) >= a && Number(n.getAttribute("x")) < b)).length;
    });
    assert.equal(cellsInGap, 0, "a GAP slot has no cells");
    assert.match(drawn.status, /^recorded \(OF5\) — not evidence · 2 days drawn · \d+ days? not pulled yet — run recorder-pull · 1 day unverified \(nothing drawn\) · Recorded days: 2 \(last \d{4}-\d{2}-\d{2}\)$/);
    assert.match(drawn.handover, /^recorded until \d\d:\d\d UTC$/, "live off: no '| live'");
    // The handover line sits on the boundary of the first unrecorded candle (its GAP slot), not elsewhere.
    const placed = await page.evaluate(() => {
      const until = document.querySelector("#chart-container .recorded-until");
      const gap = [...document.querySelectorAll("#chart-container .recorded-gap")].find((n) => n.dataset.open === until.dataset.until);
      return { line: Number(until.querySelector("line").getAttribute("x1")), slot: Number(gap.getAttribute("x")), width: Number(gap.getAttribute("width")) };
    });
    assert.ok(Math.abs(placed.line - placed.slot) <= placed.width * 0.1 + 1, JSON.stringify(placed));
    // Live on: the handover says live continues after it.
    const send = await liveOn(page, sockets);
    await trade(send, 10, 0.3);
    await page.waitForFunction(() => /\| live$/.test(document.querySelector("#chart-container .recorded-until-label")?.textContent ?? ""), null, { timeout: 15000 });
    // Requests: one per listed, verified day (never the unverified or unlisted ones), each one UTC day at the chart's timeframe.
    const footprints = requests.filter((path) => path.includes("/footprint")).map((path) => new URL(path, "http://x"));
    assert.ok(footprints.length >= 2);
    for (const url of footprints) {
      assert.equal(url.searchParams.get("timeframe"), "1h");
      assert.equal(Date.parse(url.searchParams.get("end")) - Date.parse(url.searchParams.get("start")), DAY_MS);
      assert.ok(url.pathname.startsWith("/api/research/recorder/usdm/BTCUSDT/"));
    }
    const days = new Set(footprints.map((url) => url.searchParams.get("start").slice(0, 10)));
    const today = Math.floor(now() / DAY_MS) * DAY_MS;
    assert.deepEqual([...days].sort(), [dayOf(today - DAY_MS), dayOf(today)]);
    assert.deepEqual(errors, []);
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("#705: Book heatmap: recorded 5 s snapshots before connect (labelled, paged ≤ 4320 snapshots and inside a UTC day); live continues after", async () => {
  const requests = [];
  const recorder = syntheticRecorder({ requests });
  const { page, sockets } = await openDesk({ recorder: recorder.handler, layout: "panels", market: "futures", timeframe: "1h", futures: futuresApi, width: 1440, preferences: { mode: "pro", visible: [], volume: false, signals: false } });
  const errors = errorsOf(page);
  try {
    await page.locator('#of-panels [data-panel="heatmap"]').waitFor();
    const send = await liveOn(page, sockets);
    await trade(send, 20, 0.03);
    await page.waitForFunction(() => Number(document.querySelector("#panel-chart-heatmap .bookmap-v2")?.dataset.recordedSnapshots) > 0, null, { timeout: 15000 });
    const bm = await page.locator("#panel-chart-heatmap .bookmap-v2").evaluate((node) => ({ ...node.dataset }));
    assert.equal(bm.beforeConnectLabel, "recorded");
    assert.equal(bm.recordedBook, "ready");
    assert.equal(bm.recordedRange, "95-105");
    const books = requests.filter((path) => path.includes("/book")).map((path) => new URL(path, "http://x"));
    assert.ok(books.length >= 1);
    for (const url of books) {
      const span = Date.parse(url.searchParams.get("end")) - Date.parse(url.searchParams.get("start"));
      assert.equal(url.searchParams.get("every"), "5");
      assert.ok(span > 0 && span / 5000 <= 4320, `${span / 5000} snapshots`);
      assert.equal(url.searchParams.get("start").slice(0, 10), new Date(Date.parse(url.searchParams.get("end")) - 1).toISOString().slice(0, 10), "inside one UTC day");
    }
    assert.deepEqual(errors, []);
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("#705 review: Book heatmap in log mode: a price-range change redraws the recorded layer for the current projection (levels at the right prices)", async () => {
  const requests = [];
  const recorder = syntheticRecorder({ requests });
  const { page, sockets } = await openDesk({ recorder: recorder.handler, layout: "panels", market: "futures", timeframe: "1h", futures: futuresApi, width: 1440, preferences: { mode: "pro", visible: [], volume: false, signals: false } });
  const errors = errorsOf(page);
  const sel = "#panel-chart-heatmap .bookmap-v2";
  const current = () => page.locator(sel).evaluate((node) => ({ drawn: node.dataset.recordedProjection, now: `log|${node.dataset.priceTop}|${node.dataset.priceBottom}`, scale: node.dataset.scale }));
  try {
    await page.locator('#of-panels [data-panel="heatmap"]').waitFor();
    const send = await liveOn(page, sockets);
    await trade(send, 20, 0.03);
    await page.waitForFunction((s) => Number(document.querySelector(s)?.dataset.recordedSnapshots) > 0, sel, { timeout: 15000 });
    await page.locator('[data-control="bookmap-scale-log"]').click();
    await page.waitForFunction((s) => { const n = document.querySelector(s); return n?.dataset.scale === "log" && n.dataset.recordedProjection === `log|${n.dataset.priceTop}|${n.dataset.priceBottom}`; }, sel, { timeout: 10000 });
    const before = await current();
    // Change the price range (Shift + wheel zooms price) and pan it.
    const box = await page.locator(`${sel} .bm-canvas`).first().boundingBox();
    await page.mouse.move(box.x + box.width * 0.3, box.y + box.height * 0.4);
    await page.keyboard.down("Shift");
    await page.mouse.wheel(0, -400);
    await page.keyboard.up("Shift");
    await page.waitForFunction((s, old) => { const n = document.querySelector(s); return `log|${n.dataset.priceTop}|${n.dataset.priceBottom}` !== old; }, sel, before.now, { timeout: 10000 });
    await page.waitForFunction((s) => { const n = document.querySelector(s); return n.dataset.recordedProjection === `log|${n.dataset.priceTop}|${n.dataset.priceBottom}`; }, sel, { timeout: 10000 });
    const after = await current();
    assert.notEqual(after.now, before.now, "the range changed");
    assert.equal(after.drawn, after.now, "the recorded layer was drawn for the current log projection");
    assert.deepEqual(errors, []);
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});
