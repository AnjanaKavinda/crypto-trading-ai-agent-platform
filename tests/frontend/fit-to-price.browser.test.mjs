// #516 fit-to-price (owner, 2026-12-20) in the browser: the Auto scale fits the candles and the
// drawn signal's levels, not the indicator overlays ("Scale includes indicators" brings them back);
// chart labels Normal / Large; the pane tools sit after the pane's title and values; "All" reads
// from candle 1. Every API response and candle below is SYNTHETIC (not market data). No network.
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
function futuresBody(symbol, mark = false, count = N, due = false, slope = 0.1) {
  const candle = (i, base = 100) => ({ open_time: iso(START + i * H), close_time: iso(START + (i + 1) * H), open: String(base + i * slope), high: String(base + i * slope + 0.6), low: String(base + i * slope - 0.4), close: String(base + i * slope + 0.2), volume: "12.5" });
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
const listBody = () => ({ notice: NOTICE, authority: AUTHORITY, rules_version: "practice-signals-v1", coins: ["BTCUSDT"], engine: { disabled_reason: null, status: "RUNNING", updated_at: iso(START + 299 * H) }, s4_status: "AVAILABLE", complete: true, items: [ITEM] });
const detailBody = () => ({ notice: NOTICE, authority: AUTHORITY, signal: { ...ITEM, strength: { stars: 4, points: 6, max_points: 7, parts: {}, meaning: "SYNTHETIC" }, words: { what_is_happening: "SYNTHETIC", not_full_marks: [], levels_not_available: [] }, sizing: null, history: [], decisions: [], inputs: { candles: [] } } });

async function openDesk({ width = 1570, layout = "single", practice = null, show = null, mark = false, market = "futures", due = false, candles = N, display = null, preferences = null, slope = 0.1 } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  let futuresReads = 0;
  page.setDefaultTimeout(15_000);
  const errors = [];
  const writes = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(([mode, stored, chosen, desk, shown, prefs]) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-market.v1", desk);
    localStorage.setItem("spot-research.desk-preferences.v1", prefs ?? JSON.stringify({ mode: "pro", visible: [], volume: false, signals: false }));
    if (shown) localStorage.setItem("spot-research.chart-display.v1", shown);
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: "1h" }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    if (stored) localStorage.setItem("spot-research.practice-signals.v1", stored);
    if (chosen) localStorage.setItem("spot-research.chart-show.v1", chosen);
    sessionStorage.setItem("seeded", "1");
  }, [layout, practice ? JSON.stringify(practice) : null, show, market, display ? JSON.stringify(display) : null, preferences ? JSON.stringify(preferences) : null]);
  await page.route(`${API}/**`, (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (request.method() !== "GET") writes.push(url.pathname);
    if (url.pathname.startsWith("/api/research/practice-signals")) {
      if (url.pathname.endsWith("/track-record") || url.pathname.endsWith("/watching")) return json(EMPTY);
      return json(url.pathname.split("/").at(-1).length === 36 ? detailBody() : listBody());
    }
    if (url.pathname.endsWith("/symbols")) return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: [{ instrument_id: "BTC-USDT-SPOT", symbol: "BTCUSDT", venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" }] });
    if (url.pathname.endsWith("/candles")) return json(createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: url.searchParams.get("timeframe"), count: 60 }));
    if (url.pathname.startsWith("/api/research/futures/")) return ["1h", "4h"].includes(url.searchParams.get("interval")) ? json(futuresBody(url.pathname.split("/").at(-1), mark, (futuresReads += 1) > 1 && due ? candles + 1 : candles, due, slope)) : json({ code: "FUTURES_DATA_NOT_FOUND" }, 404);
    if (url.pathname.endsWith("/forward/verdicts")) return json({ items: [] });
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  await page.routeWebSocket(/stream\.binance\.com/, () => {});
  await page.route(/^https:\/\/f?api\.binance\.com\//, (route) => route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: "[]" }));
  await page.goto(`${origin}/#charts`);
  if (layout === "single") await page.waitForFunction((count) => document.querySelector("#chart-container")?.chartModel?.bars?.length === count, market === "futures" ? candles : 60);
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


// The lowest overlay value on screen (an indicator line), from the chart's own model.
const lowestOverlay = (page) => page.evaluate(() => {
  const model = document.querySelector("#chart-container").chartModel;
  const last = model.bars.at(-100).time;
  const values = model.overlays.flatMap((o) => o.data.filter((p) => p.time >= last && Number.isFinite(p.value)).map((p) => p.value));
  return values.length ? Math.min(...values) : null;
});
const PRO = (visible) => ({ mode: "pro", visible, volume: false, signals: false });

test("Auto scale: the candles and the drawn signal's levels, not the indicator overlays; '+ indicators' (remembered) brings the overlays back", async () => {
  // SYNTHETIC steep rise: EMA 50 lags about 25 below the candles on screen.
  const { page, errors, writes } = await openDesk({ preferences: PRO(["ema-50"]), slope: 1 });
  try {
    await waitShowing(page, "Showing candles 201–300 of 300");
    const low = await lowestOverlay(page);
    assert.ok(low !== null && low < 285, `an indicator line far below the candles on screen (${low})`);
    assert.equal(await paneY(page, low), null, "the overlay runs off the pane");
    assert.notEqual(await paneY(page, 399), null, "the latest candle is on the pane");
    assert.equal(await page.locator(".chart-head .chart-display-settings").count(), 1, "the setting is in the chart's title row");
    assert.equal(await page.getAttribute('[data-control="chart-scale-indicators"]', "aria-pressed"), "false", "off by default");
    await page.click('[data-control="chart-scale-indicators"]');
    await page.waitForFunction((value) => { const c = document.querySelector("#chart-container"); const y = c.priceToY?.(value); const h = Number(c.querySelector('.chart-overlay clipPath[id^="price-pane-clip"] rect')?.getAttribute("height")); return Number.isFinite(y) && y >= 0 && y <= h; }, low);
    assert.equal(JSON.parse(await page.evaluate(() => localStorage.getItem("spot-research.chart-display.v1"))).scaleIndicators, true);
    // Log and % follow the same rule.
    await page.click('[data-control="chart-scale-indicators"]');
    await page.locator('[data-chart-action="scale-log"]').click();
    await page.waitForTimeout(500);
    assert.equal(await paneY(page, low), null, "Log: the overlay is still left out");
    assert.deepEqual(writes, []);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("with the boxes on, the drawn signal's entry, stop and target stay inside the Auto scale (no Show on chart needed)", async () => {
  const { page, errors } = await openDesk({ practice: { boxes: true } });
  try {
    await page.waitForSelector(`#chart-container .practice-badge[data-signal-id="${S1}"]`);
    await page.waitForFunction(() => { const c = document.querySelector("#chart-container"); const y = c.priceToY?.(140); return Number.isFinite(y) && y >= 0; });
    assert.notEqual(await paneY(page, 140), null, "target (above every candle on screen) in view");
    assert.notEqual(await paneY(page, 126.4), null, "stop in view");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("label size: Normal (10 px) / Large (13 px) for signal levels, R ticks, Auto Fib and Wyckoff labels; remembered after a reload", async () => {
  const { page, errors } = await openDesk({ practice: { boxes: true } });
  try {
    await page.waitForSelector("#chart-container .signal-level-label");
    const sizes = () => page.evaluate(() => ({ mode: document.querySelector("#chart-container").dataset.labelSize,
      level: getComputedStyle(document.querySelector("#chart-container .signal-level-label")).fontSize,
      tick: getComputedStyle(document.querySelector("#chart-container .signal-level-tick-label")).fontSize,
      fib: (() => { const svg = document.querySelector("#chart-container .chart-overlay"); const probe = document.createElementNS("http://www.w3.org/2000/svg", "text"); probe.setAttribute("class", "hint-label"); svg.append(probe); const size = getComputedStyle(probe).fontSize; probe.remove(); return size; })() }));
    assert.deepEqual(await sizes(), { mode: "normal", level: "10px", tick: "10px", fib: "10px" });
    await page.click('[data-control="chart-label-size"]');
    await page.waitForFunction(() => document.querySelector("#chart-container")?.dataset.labelSize === "large");
    assert.deepEqual(await sizes(), { mode: "large", level: "13px", tick: "13px", fib: "13px" });
    await page.reload();
    await page.waitForSelector("#chart-container .signal-level-label");
    assert.equal(await page.getAttribute('[data-control="chart-label-size"]', "aria-pressed"), "true");
    assert.equal((await sizes()).level, "13px");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("pane tools (collapse, up, down) sit after the ATR and RSI panes' title and values, visible, and still work", async () => {
  for (const width of [1570, 3200]) {
    const { page, errors } = await openDesk({ width, preferences: PRO(["atr-14", "rsi-14"]) });
    try {
      await page.waitForSelector("#chart-container .pane-headers .indicator-pane .pane-tools");
      const tools = await page.evaluate(() => [...document.querySelectorAll("#chart-container .pane-headers .indicator-pane")].filter((h) => h.querySelector(".pane-tools")).map((header) => {
        const box = header.querySelector(".pane-tools").getBoundingClientRect();
        const texts = [...header.children].filter((n) => !n.classList.contains("pane-tools")).map((n) => n.getBoundingClientRect()).filter((r) => r.width > 0);
        const style = getComputedStyle(header.querySelector(".pane-tool"));
        return { pane: header.dataset.pane, after: box.left >= Math.max(...texts.map((r) => r.right)), background: style.backgroundColor, border: style.borderTopWidth, color: style.color };
      }));
      assert.equal(tools.length, 2, JSON.stringify(tools));
      for (const tool of tools) {
        assert.ok(tool.after, `${width}: ${tool.pane} tools after its text`);
        assert.notEqual(tool.background, "rgba(0, 0, 0, 0)");
        assert.equal(tool.border, "1px");
      }
      const first = tools[0].pane;
      await page.click(`#chart-container .pane-tool[data-pane-action="collapse"][data-pane="${first}"]`);
      await page.waitForFunction((id) => document.querySelector(`#chart-container .indicator-pane[data-pane="${id}"]`)?.dataset.collapsed === "true", first);
      assert.deepEqual(errors, []);
    } finally {
      await page.close();
    }
  }
});

test("'All' reads from candle 1 right after the click (500 SYNTHETIC candles)", async () => {
  const { page, errors } = await openDesk({ candles: 500 });
  try {
    await waitShowing(page, "Showing candles 401–500 of 500");
    await page.click('[data-control="chart-show-All"]');
    await page.waitForTimeout(400);
    await waitShowing(page, "Showing candles 1–500 of 500");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});
