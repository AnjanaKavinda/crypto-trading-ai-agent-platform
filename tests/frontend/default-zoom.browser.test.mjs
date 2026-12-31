// #516 owner-answer:default-zoom-candle-selector in the browser: the Single chart opens
// on the most recent candles (default 100) with the price axis fitted to them, a
// "Show: 50 · 100 · 200 · All" selector in the title row (remembered), "Show on chart"
// keeping the signal's box in view, and R ticks left of the widest axis tag. Every API
// response and candle below is SYNTHETIC (not market data, not real signals). No network.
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
const AUTHORITY = { qualification_authorized: false, approval_authorized: false, execution_authorized: false };
const NOTICE = "SYNTHETIC test fixture: not real signals.";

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

// SYNTHETIC OF2 body: N rising 1h candles ending at the current hour; optional mark line.
const N = 300;
function futuresBody(symbol, mark = false, count = N, due = false) {
  const candle = (i, base = 100) => ({ open_time: iso(START + i * H), close_time: iso(START + (i + 1) * H), open: String(base + i * 0.1), high: String(base + i * 0.1 + 0.6), low: String(base + i * 0.1 - 0.4), close: String(base + i * 0.1 + 0.2), volume: "12.5" });
  const perp = Array.from({ length: count }, (_, i) => candle(i));
  return {
    label: "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER", symbol, market: "usdm", research_only: true, temporal_context: "RESEARCH_SNAPSHOT", interval: "1h",
    window: { start: iso(START), end: iso(START + count * H), limit: 500 }, perp_candles: perp,
    // The first read is due for an update now (the desk re-reads it 30 s later: a new snapshot); the next one much later.
    next_update_expected_at: due && count === N ? new Date().toISOString() : iso(START + 400 * H),
    premium_index: perp.map((c, i) => ({ ...candle(i, 0), open: "0.0001", high: "0.0002", low: "0.00005", close: "0.00012", volume: "0" })),
    funding: [], funding_interval_ms: 8 * H, mark_candles: mark ? perp : null, mark_unavailable_reason: mark ? null : "MARK_FILE_NOT_FETCHED",
    provenance: ["klines", "premium", "funding"].map((dataset, i) => ({ dataset, interval: "1h", venue: "BINANCE-USDM", fetched_at: `2026-12-0${5 + i}T10:00:00Z` })),
    authority: AUTHORITY,
  };
}
// SYNTHETIC practice signal: LONG at candle 290 (price ~129), target 140 — above every candle on screen.
const S1 = "00000000-0000-4000-8000-000000000001";
const ITEM = { signal_id: S1, label: "Practice — not validated", rules_version: "practice-signals-v1", market: "usdm", coin: "BTCUSDT", timeframe: "1h", expires_at: null, levels_not_available: [], decision: null, decision_allowed: true, outcome: null,
  costs: { round_trip_percent: "0.16", share_of_risk_percent: "4.4" }, setup: "S1", setup_name: "Failed selling/buying at a level", side: "LONG", candle_close_time: iso(START + 291 * H), created_at: iso(START + 291 * H),
  level: { name: "prior_day_poc", price: "128.5" }, plan: { entry: "129.4", stop: "126.4", target: "140", target_level: "prior_week_high", levels_in_the_way: [], reward_to_risk: "3.53", cancel_price: "126.7" }, stars: 4, points: 6, max_points: 7, status: "TRIGGERED" };
const EMPTY = { notice: NOTICE, authority: AUTHORITY, label: "SYNTHETIC", note: "SYNTHETIC", as_of: iso(START + 299 * H), stale: false, unavailable: {}, items: [], by_setup: [], by_stars: [], notes: [] };
const listBody = (item = ITEM) => ({ notice: NOTICE, authority: AUTHORITY, rules_version: "practice-signals-v1", coins: ["BTCUSDT"], engine: { disabled_reason: null, status: "RUNNING", updated_at: iso(START + 299 * H) }, s4_status: "AVAILABLE", complete: true, items: [item] });
const detailBody = (item = ITEM) => ({ notice: NOTICE, authority: AUTHORITY, signal: { ...item, strength: { stars: 4, points: 6, max_points: 7, parts: {}, meaning: "SYNTHETIC" }, words: { what_is_happening: "SYNTHETIC", not_full_marks: [], levels_not_available: [] }, sizing: null, history: [], decisions: [], inputs: { candles: [] } } });

async function openDesk({ width = 1570, layout = "single", practice = null, show = null, mark = false, market = "futures", due = false, visible = [], item = ITEM } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  let futuresReads = 0;
  page.setDefaultTimeout(15_000);
  const errors = [];
  const writes = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(([mode, stored, chosen, desk, indicators]) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-market.v1", desk);
    localStorage.setItem("spot-research.desk-preferences.v1", JSON.stringify({ mode: "pro", visible: indicators, volume: false, signals: false }));
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: "1h" }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    if (stored) localStorage.setItem("spot-research.practice-signals.v1", stored);
    if (chosen) localStorage.setItem("spot-research.chart-show.v1", chosen);
    sessionStorage.setItem("seeded", "1");
  }, [layout, practice ? JSON.stringify(practice) : null, show, market, visible]);
  await page.route(`${API}/**`, (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (request.method() !== "GET") writes.push(url.pathname);
    if (url.pathname.startsWith("/api/research/practice-signals")) {
      if (url.pathname.endsWith("/track-record") || url.pathname.endsWith("/watching")) return json(EMPTY);
      return json(url.pathname.split("/").at(-1).length === 36 ? detailBody(item) : listBody(item));
    }
    if (url.pathname.endsWith("/symbols")) return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: [{ instrument_id: "BTC-USDT-SPOT", symbol: "BTCUSDT", venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" }] });
    if (url.pathname.endsWith("/candles")) return json(createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: url.searchParams.get("timeframe"), count: 60 }));
    if (url.pathname.startsWith("/api/research/futures/")) return ["1h", "4h"].includes(url.searchParams.get("interval")) ? json(futuresBody(url.pathname.split("/").at(-1), mark, (futuresReads += 1) > 1 && due ? N + 1 : N, due)) : json({ code: "FUTURES_DATA_NOT_FOUND" }, 404);
    if (url.pathname.endsWith("/forward/verdicts")) return json({ items: [] });
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  await page.routeWebSocket(/stream\.binance\.com/, () => {});
  await page.route(/^https:\/\/f?api\.binance\.com\//, (route) => route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: "[]" }));
  await page.goto(`${origin}/#charts`);
  if (layout === "single") await page.waitForFunction((count) => document.querySelector("#chart-container")?.chartModel?.bars?.length === count, market === "futures" ? N : 60);
  return { page, errors, writes, reads: () => futuresReads };
}
const showing = (page) => page.evaluate(() => document.querySelector(".chart-toolbar")?.innerText.match(/Showing candles \d+–\d+ of \d+/)?.[0] ?? null);
const waitShowing = (page, text) => page.waitForFunction((want) => document.querySelector(".chart-toolbar")?.innerText.includes(want), text);
// Where a price sits on the price pane (null: off the pane).
const paneY = (page, price) => page.evaluate((value) => {
  const c = document.querySelector("#chart-container");
  const height = Number(c.querySelector('.chart-overlay clipPath[id^="price-pane-clip"] rect')?.getAttribute("height"));
  const y = c.priceToY?.(value);
  return Number.isFinite(y) && y >= 0 && y <= height ? y : null;
}, price);

test("default view: the most recent 100 candles with the price axis fitted to them; the selector in the title row; Spot too", async () => {
  const { page, errors, writes } = await openDesk();
  try {
    await waitShowing(page, "Showing candles 201–300 of 300");
    assert.equal(await page.locator(".chart-head .chart-show").count(), 1, "in the chart's title row");
    assert.deepEqual(await page.$$eval(".chart-show button", (n) => n.map((b) => [b.textContent, b.getAttribute("aria-pressed")])), [["50", "false"], ["100", "true"], ["200", "false"], ["All", "false"]]);
    assert.equal(await page.textContent(".chart-show .chart-show-label"), "Show:");
    // Auto scale: the latest candle's price is on the pane, the first candle's (≈100) is not.
    assert.notEqual(await paneY(page, 129.9), null);
    assert.equal(await paneY(page, 100), null, "the price axis is fitted to the visible candles");
    assert.equal((await page.evaluate(() => document.querySelector("#chart-container").chartModel.bars.length)), 300, "the downloaded history is unchanged");
    assert.deepEqual(writes, []);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
  const spot = await openDesk({ market: "spot" });
  try {
    await waitShowing(spot.page, "Showing candles 1–60 of 60");
    assert.deepEqual(spot.errors, []);
  } finally {
    await spot.page.close();
  }
});

test("selector: 50 / 200 / All change the view only, remembered after a reload; the user's zoom is kept until a selector value or a new timeframe; zoom, Reset and Auto still work", async () => {
  const { page, errors } = await openDesk();
  try {
    await waitShowing(page, "Showing candles 201–300 of 300");
    await page.click('[data-control="chart-show-50"]');
    await waitShowing(page, "Showing candles 251–300 of 300");
    assert.equal(await page.evaluate(() => localStorage.getItem("spot-research.chart-show.v1")), "50");
    await page.click('[data-control="chart-show-All"]');
    await waitShowing(page, "Showing candles 1–300 of 300");
    await page.click('[data-control="chart-show-200"]');
    await waitShowing(page, "Showing candles 101–300 of 300");
    // The user's own zoom is kept across a redraw (an indicator added) ...
    await page.locator('[data-chart-action="zoom-in"]').click();
    await page.waitForFunction(() => !document.querySelector(".chart-toolbar")?.innerText.includes("Showing candles 101–300 of 300"));
    const zoomed = await showing(page);
    await page.locator("#indicators-button").click();
    await page.locator('[data-control="toggle-study-vwap"]').click();
    await page.keyboard.press("Escape");
    await page.waitForTimeout(600);
    assert.equal(await showing(page), zoomed, "a redraw keeps the user's zoom");
    // ... Reset returns to the chosen view; a new timeframe opens on it too.
    await page.locator('[data-chart-action="reset"]').click();
    await waitShowing(page, "Showing candles 101–300 of 300");
    await page.locator('[data-chart-action="zoom-in"]').click();
    await page.locator('#timeframe-pills [data-timeframe="4h"]').click();
    await page.waitForFunction(() => document.querySelector('#timeframe-pills [data-timeframe="4h"]')?.getAttribute("aria-pressed") === "true");
    await waitShowing(page, "Showing candles 101–300 of 300");
    // Log and Auto still work on the chosen view.
    await page.locator('[data-chart-action="scale-log"]').click();
    await page.waitForFunction(() => document.querySelector('[data-chart-action="scale-log"]')?.getAttribute("aria-pressed") === "true");
    await page.locator('[data-chart-action="scale-auto"]').click();
    await page.waitForFunction(() => document.querySelector('[data-chart-action="scale-auto"]')?.getAttribute("aria-pressed") === "true");
    assert.equal(await showing(page), "Showing candles 101–300 of 300");
    await page.reload();
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length === 300);
    await waitShowing(page, "Showing candles 101–300 of 300");
    assert.equal(await page.getAttribute('[data-control="chart-show-200"]', "aria-pressed"), "true", "remembered");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("the user's zoom survives a Futures re-read (a new snapshot with a new candle); only a coin, timeframe or selector change resets it", async () => {
  const { page, errors, reads } = await openDesk({ due: true });
  try {
    await waitShowing(page, "Showing candles 201–300 of 300");
    await page.locator('[data-chart-action="zoom-in"]').click();
    await page.locator('[data-chart-action="zoom-in"]').click();
    // The range settles (both zoom steps applied) before it is read.
    let zoomed = await showing(page);
    for (let settled = 0; settled < 3;) { await page.waitForTimeout(250); const now = await showing(page); settled = now === zoomed ? settled + 1 : 0; zoomed = now; }
    const [, from, to] = zoomed.match(/(\d+)–(\d+)/).map(Number);
    assert.ok(to - from < 90, zoomed);
    const before = reads();
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length === 301, null, { timeout: 60_000 });
    assert.ok(reads() > before, "re-read");
    await page.waitForTimeout(400);
    const after = await showing(page);
    const [, from2, to2] = after.match(/(\d+)–(\d+) of (\d+)/).map(Number);
    assert.ok(Math.abs(from2 - from) <= 1 && Math.abs(to2 - to) <= 1 && after.endsWith("of 301"), `zoom kept: ${zoomed} → ${after}`);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("Show on chart: the most recent candles with the signal's box, target and stop in view", async () => {
  const { page, errors, writes } = await openDesk({ practice: { boxes: false } });
  try {
    await waitShowing(page, "Showing candles 201–300 of 300");
    assert.equal(await paneY(page, 140), null, "the target is above the candles on screen");
    await page.click("#of-tab-practice");
    await page.click(`[data-show-chart="${S1}"]`);
    await page.waitForSelector(`#chart-container .practice-badge[data-signal-id="${S1}"]`);
    await page.waitForFunction((from) => document.querySelector("#chart-container")?.dataset.syncedFrom === String(from), (START + 200 * H) / 1000);
    await page.waitForFunction(() => { const c = document.querySelector("#chart-container"); const y = c.priceToY?.(140); return Number.isFinite(y) && y >= 0; });
    assert.notEqual(await paneY(page, 140), null, "target in view");
    assert.notEqual(await paneY(page, 126.4), null, "stop in view");
    assert.deepEqual(writes, []);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

// SYNTHETIC: the same signal, three candles old.
const NEW = { ...ITEM, candle_close_time: iso(START + 298 * H), created_at: iso(START + 298 * H), plan: { ...ITEM.plan, entry: "129.9", stop: "128.2", target: "131.5" } };
// The strip's left edge (where the boxes are cut), the right edge of the newest candle, and what is drawn of the signal.
const strip = (page) => page.evaluate((id) => {
  const c = document.querySelector("#chart-container");
  const cut = c.querySelector(".practice-under clipPath rect");
  const x = [298, 299].map((index) => c.indexToX(index));
  return { plot: Number(c.querySelector('.chart-overlay clipPath[id^="price-pane-clip"] rect').getAttribute("width")), cut: cut ? Number(cut.getAttribute("width")) : null, newest: x[1] + (x[1] - x[0]) / 2,
    box: c.querySelectorAll(`.practice-box[data-signal-id="${id}"]`).length, badge: c.querySelectorAll(`.practice-badge[data-signal-id="${id}"]`).length };
}, S1);
const showNew = async (page) => { await page.click("#of-tab-practice"); await page.click(`[data-show-chart="${S1}"]`); await page.waitForFunction(() => document.querySelector("#chart-container")?.dataset.syncedFrom); };
const clearOfStrip = (at, message) => { assert.deepEqual([at.box, at.badge], [1, 1], `${message}: ${JSON.stringify(at)}`); assert.ok(at.plot - at.cut > 40, `a strip: ${JSON.stringify(at)}`); assert.ok(at.newest <= at.cut + 1, `${message}: ${JSON.stringify(at)}`); };

for (const show of ["50", "200"]) {
  test(`Show on chart with the volume profile on, Show ${show}: a signal three candles old has its box and badge, left of the strip`, async () => {
    const { page, errors } = await openDesk({ practice: { boxes: false }, visible: ["volume-profile"], show, item: NEW });
    try {
      await waitShowing(page, `Showing candles ${301 - Number(show)}–300 of 300`);
      await showNew(page);
      await page.waitForTimeout(600);
      clearOfStrip(await strip(page), show);
      assert.equal(await showing(page), `Showing candles ${301 - Number(show)}–300 of 300`);
      if (process.env.SHOW_SHOTS && show === "50") await page.locator(".chart-card").screenshot({ path: `${process.env.SHOW_SHOTS}/practice.png` });
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  });
}

test("the strip grows after Show on chart: the box stays left of it; once the user has zoomed, the range is not touched", async () => {
  const { page, errors } = await openDesk({ practice: { boxes: false }, show: "50", item: NEW });
  try {
    await showNew(page);
    await page.locator(`.practice-badge[data-signal-id="${S1}"]`).waitFor();
    await page.waitForTimeout(3200); // the seconds in which the click itself is followed are over
    const profile = page.locator("#vp-toggle");
    await profile.click();
    await page.locator("#chart-container .volume-profile-overlay").waitFor();
    await page.waitForTimeout(400);
    clearOfStrip(await strip(page), "the strip has grown");
    // The user zooms in, then the strip goes and comes back.
    await page.locator("#chart-container .chart-stage, #chart-container").first().hover();
    await page.mouse.wheel(0, -400);
    await page.waitForTimeout(400);
    const range = () => page.evaluate(() => { const c = document.querySelector("#chart-container"); return [c.dataset.visibleFrom, c.dataset.visibleTo, Math.round(c.indexToX(299) - c.indexToX(298))]; });
    const zoomed = await range();
    await profile.click();
    await page.waitForFunction(() => !document.querySelector("#chart-container .volume-profile-overlay"));
    await profile.click();
    await page.locator("#chart-container .volume-profile-overlay").waitFor();
    await page.waitForTimeout(400);
    assert.deepEqual(await range(), zoomed);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("a zoom right after Show on chart stays, also when the chart is drawn again", async () => {
  const { page, errors } = await openDesk({ practice: { boxes: false }, show: "50", item: NEW });
  try {
    await showNew(page);
    await page.locator(`.practice-badge[data-signal-id="${S1}"]`).waitFor();
    await page.locator("#chart-container").hover();
    await page.mouse.wheel(0, -400);
    await page.waitForTimeout(200);
    const spacing = () => page.evaluate(() => { const c = document.querySelector("#chart-container"); return Math.round(c.indexToX(299) - c.indexToX(298)); });
    const zoomed = await spacing();
    await page.locator("#vp-toggle").click();
    await page.locator("#chart-container .volume-profile-overlay").waitFor();
    await page.waitForTimeout(300);
    assert.equal(await spacing(), zoomed);
    assert.deepEqual(errors, []);
  } finally { await page.close(); }
});

test("R ticks and signal-level labels end left of the widest price-axis tag (\"Mark (research)\"), the #780 rule", async () => {
  const { page, errors } = await openDesk({ practice: { boxes: true }, mark: true });
  try {
    await page.waitForSelector("#chart-container .signal-levels .signal-level-tick-label");
    const drawn = await page.evaluate(() => {
      const overlay = document.querySelector("#chart-container .chart-overlay");
      const plot = Number(overlay.querySelector('clipPath[id^="price-pane-clip"] rect').getAttribute("width"));
      const right = (n) => { const b = n.getBBox(); return b.x + b.width; };
      return { plot, ticks: Math.max(...[...overlay.querySelectorAll(".signal-level-tick, .signal-level-tick-label")].map(right)), labels: Math.max(0, ...[...overlay.querySelectorAll(".signal-level-label")].map(right)) };
    });
    const clear = "Mark (research)".length * 7 + 16;
    assert.ok(drawn.ticks <= drawn.plot - clear + 1, `ticks clear the Mark tag (${JSON.stringify(drawn)})`);
    assert.ok(drawn.labels <= drawn.plot - clear + 1, JSON.stringify(drawn));
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("3 panels at 1570 px: the price chart and its title row (with the selector) are not shown; Single then opens on the chosen view", async () => {
  const { page, errors } = await openDesk({ layout: "panels" });
  try {
    await page.waitForTimeout(1500);
    assert.equal(await page.locator('[data-control="chart-show-100"]').isVisible(), false);
    await page.locator('#layout-switch [data-layout="single"]').click();
    await page.waitForFunction((count) => document.querySelector("#chart-container")?.chartModel?.bars?.length === count, N);
    await waitShowing(page, "Showing candles 201–300 of 300");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});
