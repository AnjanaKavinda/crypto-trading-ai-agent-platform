// #516 practice signals UI (owner-answer:beginner-signals-design) in the browser:
// the new "Practice signals" tab, sizing from the API, the decision write only
// on click, and the Single-chart boxes (OFF by default, under the canvas,
// texts at the left, "details ›" on closed badges). Every API response and
// candle below is SYNTHETIC (labelled; not market data, not real signals or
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

// SYNTHETIC OF2 body (120 rising 1h candles ending at the current hour).
function futuresBody(symbol) {
  const candle = (i, base = 100) => ({ open_time: iso(START + i * H), close_time: iso(START + (i + 1) * H), open: String(base + i * 0.1), high: String(base + i * 0.1 + 0.6), low: String(base + i * 0.1 - 0.4), close: String(base + i * 0.1 + 0.2), volume: "12.5" });
  return {
    label: "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER", symbol, market: "usdm", research_only: true, temporal_context: "RESEARCH_SNAPSHOT", interval: "1h",
    window: { start: iso(START), end: iso(START + 120 * H), limit: 500 },
    perp_candles: Array.from({ length: 120 }, (_, i) => candle(i)),
    premium_index: Array.from({ length: 120 }, (_, i) => ({ ...candle(i, 0), open: "0.0001", high: "0.0002", low: "0.00005", close: "0.00012", volume: "0" })),
    funding: [{ funding_time: iso(START + 8 * H), funding_rate: "0.00010000" }],
    funding_interval_ms: 8 * H, mark_candles: null, mark_unavailable_reason: "MARK_FILE_NOT_FETCHED (fetch with --include-mark)",
    provenance: ["klines", "premium", "funding"].map((dataset, i) => ({ dataset, interval: "1h", venue: "BINANCE-USDM", fetched_at: `2026-12-0${5 + i}T10:00:00Z` })),
    authority: AUTHORITY,
  };
}

// SYNTHETIC practice signals: S1 active (candle 110), S2 closed (candle 60 to 75).
const S1 = "00000000-0000-4000-8000-000000000001";
const S2 = "00000000-0000-4000-8000-000000000002";
const item = (id, extra) => ({ signal_id: id, label: "Practice — not validated", rules_version: "practice-signals-v1", market: "usdm", coin: "BTCUSDT", timeframe: "1h", expires_at: null, levels_not_available: [], decision: null, decision_allowed: true, outcome: null, costs: { round_trip_percent: "0.1", share_of_risk_percent: "4.4" }, ...extra });
const ITEMS = [
  item(S1, { setup: "S1", setup_name: "Failed selling/buying at a level", side: "LONG", candle_close_time: iso(START + 111 * H), created_at: iso(START + 111 * H), level: { name: "prior_day_poc", price: "110.5" }, plan: { entry: "111.4", stop: "110.6", target: "113", reward_to_risk: "2.00", cancel_price: "110.7" }, stars: 4, points: 6, max_points: 7, status: "TRIGGERED" }),
  item(S2, { setup: "S2", setup_name: "Sweep and reclaim", side: "SHORT", candle_close_time: iso(START + 61 * H), created_at: iso(START + 61 * H), level: { name: "prior_day_high", price: "106.5" }, plan: { entry: "106.2", stop: "106.9", target: "104.8", reward_to_risk: "2.00", cancel_price: "106.6" }, stars: 3, points: 5, max_points: 7, status: "CLOSED", decision_allowed: false, outcome: { result: "CLOSED", reason: "TARGET", at: iso(START + 75 * H), price: "104.8", r_after_costs: "1.95" } }),
];
const PARTS = { level: { points: 2, max: 2, reason: "SYNTHETIC level reason" }, order_flow: { points: 2, max: 2, reason: "SYNTHETIC order-flow reason" }, trend: { points: 0, max: 1, reason: "SYNTHETIC trend reason" }, costs: { points: 1, max: 1, reason: "SYNTHETIC costs reason" }, event_risk: { points: 1, max: 1, reason: "SYNTHETIC event reason" } };
function listBody({ engineOff = false, items = ITEMS } = {}) {
  return { notice: NOTICE, authority: AUTHORITY, rules_version: "practice-signals-v1", coins: items === ITEMS ? ["BTCUSDT", "ETHUSDT"] : [...new Set(items.map((entry) => entry.coin))], engine: { disabled_reason: engineOff ? "PRACTICE_SIGNALS_NOT_ENABLED" : null, status: "RUNNING", updated_at: iso(START + 119 * H) }, s4_status: "AVAILABLE", complete: true, items };
}
// SYNTHETIC: the loss at the stop with costs for each account and risk, as the API would serve it.
const LOSS = { "1000|1": ["9.85", "0.55", "10.40"], "1000|2": ["19.70", "1.10", "20.80"], "2000|2": ["39.40", "2.20", "41.60"] };
const lossBlock = (account, risk) => { const [planned, costs, total] = LOSS[`${account}|${risk}`] ?? ["1.11", "0.11", "1.22"]; return { planned, costs, total, cost_multiple: "1.5", about_entry: true, funding_included: false }; };
function detailBody(id, risk, items = ITEMS, account = "1000", lossSent = true) {
  const base = items.find((entry) => entry.signal_id === id);
  return { notice: NOTICE, authority: AUTHORITY, signal: { ...base, strength: { stars: base.stars, points: base.points, max_points: 7, parts: PARTS, meaning: "Stars count quality checks. They are not a win chance." },
    words: { what_is_happening: "SYNTHETIC words.", entry: "SYNTHETIC entry words", stop: "SYNTHETIC stop words", target: "SYNTHETIC target words", cancelled_if: "SYNTHETIC cancel condition", time_exit: "SYNTHETIC time exit", levels_not_available: [], not_full_marks: [] },
    // Values as the API would serve them (the UI never computes them): a marker per risk to prove they are shown as served.
    sizing: { formula: "position size = risk amount / (stop % + round-trip cost %)", stop_percent: "0.7181", round_trip_cost_percent: "0.1", target_percent: "1.4363", account_size: "1000", risk_percent: risk, risk_amount: risk === "2" ? "20.00" : "10.00", position_size_usdt: risk === "2" ? "2444.99" : "1222.49", position_size_coin: "10.97389587", loss_if_stopped: "-10.00", win_if_target: "+16.33", position_to_account: "1.22", left_out: ["funding while held", "a price gap through the stop"], note: "The platform never places orders.", ...(lossSent ? { loss_at_stop_usdt: lossBlock(account, risk) } : {}) },
    history: [], decisions: [], inputs: { candles: [] } } };
}
const RECORD = { notice: NOTICE, authority: AUTHORITY, rules_version: "practice-signals-v1",
  by_setup: [{ setup: "S1", setup_name: "Failed selling/buying at a level", label: "Practice — not validated", n: 7, needed: 30, judgement: "too few to judge", win_percent: null, win_percent_range: null, average_r_after_costs: null, signals: 9, cancelled: 1, open: 1 },
    { setup: "S2", setup_name: "Sweep and reclaim", label: "Practice — not validated", n: 31, needed: 30, judgement: "judgeable", win_percent: "45.2", win_percent_range: ["29.1", "62.3"], average_r_after_costs: "0.12", signals: 33, cancelled: 1, open: 1 }],
  by_stars: [], range_meaning: "95% range of the win share (Wilson)", notes: [] };
const WATCHING = { notice: NOTICE, authority: AUTHORITY, label: "Watching: no trigger yet. Not a signal.", note: "SYNTHETIC note.", as_of: iso(START + 119 * H), stale: false, unavailable: {}, items: [
  { coin: "BTCUSDT", level_name: "prior_day_val", level_text: "the bottom of yesterday's value area (VAL)", level_price: "110.2", price: "110.9", distance_percent: "0.63", distance_atr_1h: "0.8", price_is: "ABOVE", could_set_up: "LONG" },
  { coin: "ETHUSDT", level_name: "prior_day_poc", level_text: "yesterday's busiest price (POC)", level_price: "1441.5", price: "1432.8", distance_percent: "0.6", distance_atr_1h: "0.7", price_is: "BELOW", could_set_up: "SHORT" },
] };

async function openDesk({ market = "futures", layout = "single", width = 1479, practice = "normal", storage = null, clock = null, timeframe = "1h", items = ITEMS, recordV2 = RECORD, recordDelay = {}, lossSent = true } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  page.setDefaultTimeout(15_000);
  const errors = [];
  const requests = [];
  const control = { failReads: false, failAll: false };
  if (clock !== null) await page.clock.install({ time: clock });
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(([chosen, mode, prefs, stored, tf]) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-market.v1", chosen);
    localStorage.setItem("spot-research.desk-preferences.v1", prefs);
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: tf }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    if (stored) localStorage.setItem("spot-research.practice-signals.v1", stored);
    sessionStorage.setItem("seeded", "1");
  }, [market, layout, JSON.stringify({ mode: "pro", visible: [], volume: false, signals: false }), storage ? JSON.stringify(storage) : null, timeframe]);
  await page.route(`${API}/**`, async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname.startsWith("/api/research/practice-signals")) {
      // SYNTHETIC delay per track-record version ("v1" / "v2"), for the switch race.
      if (url.pathname.endsWith("/track-record")) { const wait = recordDelay[url.searchParams.get("rules_version") === "practice-signals-v1" ? "v1" : "v2"]; if (wait) await new Promise((done) => setTimeout(done, wait)); }
      requests.push({ method: request.method(), path: url.pathname, query: url.search, body: request.postData() });
      if (practice === "not-served") return json({ code: "LOCAL_HOST_REQUIRED", detail: "SYNTHETIC: unknown route" }, 421);
      if (control.failReads && request.method() === "GET") return json({ code: "SYNTHETIC_UNAVAILABLE", detail: "SYNTHETIC: read failed" }, 503);
      if (request.method() === "POST") return json({ notice: NOTICE, authority: AUTHORITY, signal_id: S1, decision: { choice: JSON.parse(request.postData()).choice, reason: "", decided_at: iso(START + 119 * H) } }, 201);
      if (url.pathname.endsWith("/track-record")) return json(url.searchParams.get("rules_version") === "practice-signals-v1" ? RECORD : recordV2);
      if (url.pathname.endsWith("/watching")) return json(WATCHING);
      const id = url.pathname.split("/").at(-1);
      if (id.length === 36) return json(detailBody(id, url.searchParams.get("risk_percent"), items, url.searchParams.get("account_size"), lossSent));
      // The API filters by coin (SYNTHETIC stand-in for the server-side filter).
      const coin = url.searchParams.get("coin");
      if (control.failAll && !coin) return json({ code: "SYNTHETIC_UNAVAILABLE", detail: "SYNTHETIC: unfiltered read failed" }, 503);
      return json(listBody({ engineOff: practice === "engine-off", items: coin ? items.filter((entry) => entry.coin === coin) : items }));
    }
    if (url.pathname.endsWith("/symbols")) return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: [{ instrument_id: "BTC-USDT-SPOT", symbol: "BTCUSDT", venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" }] });
    if (url.pathname.endsWith("/candles")) return json(createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: url.searchParams.get("timeframe"), count: 60 }));
    if (url.pathname.startsWith("/api/research/futures/")) return url.searchParams.get("interval") === "1h" ? json(futuresBody(url.pathname.split("/").at(-1))) : json({ code: "FUTURES_DATA_NOT_FOUND" }, 404);
    if (url.pathname.endsWith("/forward/verdicts")) return json({ items: [] });
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  await page.routeWebSocket(/stream\.binance\.com/, () => {});
  await page.route(/^https:\/\/f?api\.binance\.com\//, (route) => route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: "[]" }));
  await page.goto(`${origin}/#charts`);
  // (a timeframe without SYNTHETIC research data draws no chart: it fails closed)
  if (timeframe === "1h") await page.waitForSelector("#chart-container canvas");
  else await page.waitForSelector("#chart-container [data-futures], #chart-container .futures-blocked, #chart-heading");
  return { page, errors, requests, control };
}
const setBoxes = async (page, on) => {
  await page.locator("#practice-menu > summary").click();
  const box = page.locator('[data-control="practice-boxes"]');
  if ((await box.isChecked()) !== on) await box.click();
  await page.locator("#practice-menu > summary").click();
};

test("practice signals: a new last tab, boxes OFF by default and nothing requested at rest; the list, strength parts and API sizing; the account and risk stay in this browser", async () => {
  const { page, errors, requests } = await openDesk();
  try {
    const tabs = await page.$$eval("#of-research-tabs [role=tab]", (nodes) => nodes.map((n) => n.textContent));
    assert.deepEqual(tabs, ["Signals", "Evidence & decision state", "Data readiness", "Record my decision", "Event reactions", "Practice signals"]);
    assert.equal(await page.getAttribute("#of-tab-signals", "aria-selected"), "true", "the existing first tab stays selected");
    assert.equal(await page.locator(".chart-head #practice-menu").count(), 1, "the chart menu is in the chart title row");
    // The toolbar's own menus still open over everything (the new menu never takes their clicks), at a narrow and a wide window.
    for (const size of [{ width: 1170, height: 900 }, { width: 1479, height: 900 }, { width: 1280, height: 720 }]) {
      await page.setViewportSize(size);
      for (const menu of ["#timeframe-menu", "#order-flow-menu", "#strategy-menu"]) {
        if (!(await page.locator(`${menu} > summary`).isVisible())) continue;
        await page.locator(`${menu} > summary`).click();
        const covered = await page.evaluate((id) => [...document.querySelectorAll(`${id} button, ${id} input`)].filter((n) => n.getClientRects().length).filter((n) => {
          const r = n.getBoundingClientRect();
          if (r.bottom > innerHeight || r.width < 2) return false;
          const top = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
          return top && !n.contains(top) && top.closest("#practice-menu");
        }).map((n) => n.textContent.trim()), menu);
        assert.deepEqual(covered, [], `${menu} items under the new menu at ${size.width}px`);
        await page.locator(`${menu} > summary`).click();
      }
    }
    await page.setViewportSize({ width: 1479, height: 900 });
    await page.waitForTimeout(1500);
    // Owner, 2026-12-19: on a Futures chart the list alone is read (the go-to-signal chip); nothing else until the tab is opened or the boxes are on.
    assert.deepEqual(requests.map((r) => `${r.method} ${r.path}`), ["GET /api/research/practice-signals"]);
    assert.equal(await page.locator("#chart-container .practice-box, #chart-container .practice-badge, #chart-container .practice-under").count(), 0, "no box until turned on");
    await page.click("#of-tab-practice");
    await page.waitForSelector("#practice-signals .ps-card");
    assert.deepEqual(await page.$$eval(".ps-card", (n) => n.map((c) => c.dataset.signalId)), [S1], "Active shows the active signal only");
    await page.click(`.ps-card[data-signal-id="${S1}"]`);
    await page.waitForSelector(".ps-strength .ps-part");
    assert.deepEqual(await page.$$eval(".ps-part", (n) => n.map((r) => r.dataset.part)), ["level", "order_flow", "trend", "costs", "event_risk"]);
    assert.match(await page.textContent(".ps-strength"), /SYNTHETIC trend reason/);
    assert.match(await page.textContent(".ps-sizing"), /1222\.49 USDT/, "the API's size, as served");
    assert.match(requests.find((r) => r.path.endsWith(S1)).query, /account_size=1000&risk_percent=1/);
    await page.fill('[data-sizing="risk"]', "2");
    await page.press('[data-sizing="risk"]', "Tab");
    await page.waitForFunction(() => /2444\.99 USDT/.test(document.querySelector(".ps-sizing")?.textContent ?? ""));
    assert.equal(JSON.parse(await page.evaluate(() => localStorage.getItem("spot-research.practice-signals.v1"))).risk, "2");
    const record = await page.textContent(".ps-record");
    assert.match(record, /too few to judge: 7 \/ 30 closed/);
    assert.match(record, /45\.2% \(29\.1–62\.3%\)/, "a judgeable row shows its win share with the 95% range");
    assert.equal(requests.filter((r) => r.method === "POST").length, 0, "nothing is written without a click");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("practice page: the loss at the stop with costs counted 1.5 times, as served, for the account and risk; the request for the list stays as it was (SYNTHETIC)", async () => {
  const words = (amount) => `Here your ${amount} USDT already include the costs once. Costs are fees and slippage, counted 1.5 times. Not included: funding, and a price jump past the stop. So the real loss can be larger.`;
  for (const width of [1479, 390]) {
    const { page, errors, requests } = await openDesk({ width });
    try {
      await page.click("#of-tab-practice");
      await page.click(`.ps-card[data-signal-id="${S1}"]`);
      const row = page.locator('.ps-sizing [data-row="loss-with-costs"]');
      await row.waitFor();
      const seen = async () => [(await row.innerText()).replace(/\s+/g, " ").trim(), await page.textContent('[data-control="loss-words"]')];
      assert.deepEqual(await seen(), ["The same, with costs counted 1.5 times about −10.40 USDT", words("10.00")]);
      assert.equal(await row.evaluate((node) => node.previousElementSibling.previousElementSibling.textContent), "Loss if stop hit (with costs)");
      await page.fill('[data-sizing="risk"]', "2");
      await page.press('[data-sizing="risk"]', "Tab");
      await page.waitForFunction(() => /20\.80 USDT/.test(document.querySelector(".ps-sizing")?.textContent ?? ""));
      assert.deepEqual(await seen(), ["The same, with costs counted 1.5 times about −20.80 USDT", words("20.00")]);
      await page.fill('[data-sizing="account"]', "2000");
      await page.press('[data-sizing="account"]', "Tab");
      await page.waitForFunction(() => /41\.60 USDT/.test(document.querySelector(".ps-sizing")?.textContent ?? ""));
      assert.doesNotMatch(await page.innerText("#practice-signals"), /maximum|largest loss|full loss|lose at most/i);
      if (process.env.LOSS_STATISTICS_SHOTS) await page.locator(".ps-sizing").screenshot({ path: `${process.env.LOSS_STATISTICS_SHOTS}/practice-page-${width}.png` });
      for (const one of requests.filter((r) => r.path === "/api/research/practice-signals")) assert.doesNotMatch(one.query, /account_size|risk_percent/);
      assert.equal(await page.locator(".ps-card").filter({ hasText: "costs counted" }).count(), 0, "not on the small cards");
      // One that has ended: no line.
      await page.click('#practice-signals [data-show="ALL"], #practice-signals .ps-show button:has-text("All")');
      await page.click(`.ps-card[data-signal-id="${S2}"]`);
      await page.waitForFunction(() => /BTCUSDT/.test(document.querySelector(".ps-sizing")?.textContent ?? "") || document.querySelector(".ps-sizing .ps-sizing-rows"));
      await page.waitForFunction(() => !document.querySelector('.ps-sizing [data-row="loss-with-costs"]'));
      assert.equal(await page.locator('[data-control="loss-words"]').count(), 0);
      assert.deepEqual(errors, []);
    } finally { await page.close(); }
  }
  const { page } = await openDesk({ lossSent: false });
  try {
    await page.click("#of-tab-practice");
    await page.click(`.ps-card[data-signal-id="${S1}"]`);
    await page.locator('.ps-sizing [data-row="loss-with-costs"]').waitFor();
    assert.match((await page.innerText('.ps-sizing [data-row="loss-with-costs"]')).replace(/\s+/g, " "), /counted 1\.5 times not sent yet$/);
  } finally { await page.close(); }
});

test("practice signals: a decision is sent only from an explicit click, with its optional reason", async () => {
  const { page, errors, requests } = await openDesk();
  try {
    await page.click("#of-tab-practice");
    await page.click(`.ps-card[data-signal-id="${S1}"]`);
    await page.waitForSelector('.ps-choice[data-choice="SKIP"]');
    await page.fill(".ps-reason", "against trend (SYNTHETIC)");
    assert.equal(requests.filter((r) => r.method === "POST").length, 0);
    await page.click('.ps-choice[data-choice="SKIP"]');
    await page.waitForFunction(() => true);
    await page.waitForTimeout(300);
    const posts = requests.filter((r) => r.method === "POST");
    assert.equal(posts.length, 1);
    assert.equal(posts[0].path, `/api/research/practice-signals/${S1}/decisions`);
    assert.deepEqual(JSON.parse(posts[0].body), { choice: "SKIP", reason: "against trend (SYNTHETIC)" });
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("practice boxes: zones under the canvas, texts at the left and out of the axis-tag gap, closed badge 'details ›', badge opens the signal, zoom kept, none in 3 panels", async () => {
  const { page, errors } = await openDesk();
  try {
    const range = () => page.evaluate(() => document.querySelector(".chart-toolbar")?.innerText.match(/Showing candles \d+–\d+/)?.[0]);
    const before = await range();
    await setBoxes(page, true);
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .practice-badge").length === 2);
    const drawn = await page.evaluate(() => {
      const c = document.querySelector("#chart-container");
      const plot = c.querySelector(".chart-overlay").getBoundingClientRect();
      const left = c.getBoundingClientRect().x;
      return {
        under: c.querySelectorAll(".chart-under .practice-under .practice-box").length,
        overlayZones: c.querySelectorAll(".chart-overlay .practice-box-target-zone, .chart-overlay .practice-box-stop-zone").length,
        textRight: Math.max(...[...c.querySelectorAll(".practice-box-texts text")].map((n) => n.getBoundingClientRect().right - left)),
        anchors: [...c.querySelectorAll(".practice-box-texts text")].map((n) => n.getAttribute("text-anchor")),
        plotWidth: plot.width,
        badges: [...c.querySelectorAll(".practice-badge-text")].map((n) => n.textContent),
        titles: [...c.querySelectorAll(".practice-badge")].map((n) => n.dataset.tip),
      };
    });
    assert.equal(drawn.under, 2, "both boxes' zones are drawn under the chart canvas");
    // Item 4: labels sit inside their box only (never left of it, over the candles); the numbers are always in the badge tooltip.
    assert.ok(drawn.anchors.every((anchor) => anchor === "start"), JSON.stringify(drawn.anchors));
    assert.ok(drawn.titles.every((title) => /entry \S+ · stop \S+ · target /.test(title)), JSON.stringify(drawn.titles));
    assert.equal(drawn.overlayZones, 0, "no zone is drawn over the canvas (the axis tags stay on top)");
    assert.ok(drawn.textRight <= drawn.plotWidth - 70 - 58 + 1, `texts stay left of the axis-tag gap (${JSON.stringify(drawn)})`);
    assert.ok(drawn.badges.some((text) => /^S1 LONG .* · entered · open ›$/.test(text)), JSON.stringify(drawn.badges));
    assert.ok(drawn.badges.some((text) => /^S2 SHORT .* · \+1\.95R after costs · details ›$/.test(text)), JSON.stringify(drawn.badges));
    assert.equal(await range(), before, "turning boxes on keeps the visible candles");
    await page.locator(`#chart-container .practice-badge[data-signal-id="${S2}"]`).click({ force: true });
    await page.waitForFunction((id) => document.querySelector(".ps-card.is-selected")?.dataset.signalId === id, S2);
    assert.equal(await page.getAttribute("#of-tab-practice", "aria-selected"), "true");
    await page.locator('#layout-switch button[data-layout="panels"]').click();
    await page.waitForTimeout(800);
    assert.equal(await page.locator(".practice-box, .practice-badge").count(), 0, "not drawn in 3 panels");
    await page.locator('#layout-switch button[data-layout="single"]').click();
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .practice-badge").length === 2);
    await setBoxes(page, false);
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .practice-box, #chart-container .practice-under").length === 0);
    assert.equal(JSON.parse(await page.evaluate(() => localStorage.getItem("spot-research.practice-signals.v1"))).boxes, false);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("practice signals: states — API without the routes, engine off, chart not evaluated (Spot)", async () => {
  for (const [practice, market, state, text] of [
    ["not-served", "futures", "not-served", /not served by the running API yet/],
    ["engine-off", "futures", "engine-off", /Engine off: new practice signals are not being looked for/],
    ["normal", "spot", "coin-not-evaluated", /Practice signals are for perpetual futures/],
  ]) {
    const { page, errors } = await openDesk({ practice, market });
    try {
      await page.click("#of-tab-practice");
      await page.waitForSelector(`#practice-signals [data-state="${state}"]`);
      assert.match(await page.textContent(`#practice-signals [data-state="${state}"]`), text);
      assert.deepEqual(errors, []);
    } finally {
      await page.close();
    }
  }
});

test("practice signals: with no signal selected the watching list is a table in the centre; selecting a signal restores today's layout", async () => {
  const { page, errors } = await openDesk({ width: 1479 });
  try {
    await page.click("#of-tab-practice");
    await page.waitForSelector(".ps-watching-table tbody tr");
    const table = await page.evaluate(() => ({
      inCentre: Boolean(document.querySelector(".ps-detail .ps-watching-table")),
      headers: [...document.querySelectorAll(".ps-watching-table th")].map((n) => n.textContent),
      rows: [...document.querySelectorAll(".ps-watching-table tbody tr")].map((r) => [...r.cells].map((c) => c.textContent)),
      left: { collapsed: document.querySelector(".ps-list .ps-watching")?.dataset.collapsed, items: document.querySelectorAll(".ps-list .ps-watching li").length, text: document.querySelector(".ps-list .ps-watching")?.innerText },
    }));
    assert.equal(table.inCentre, true);
    assert.deepEqual(table.headers, ["Coin", "Level", "Level price", "Price now", "Distance", "Nearness", "Could set up", "Updated"]);
    // U2: closest first by the served distance in 1h ATRs (ETH 0.7 before BTC 0.8), with its nearness word.
    assert.deepEqual(table.rows, [
      ["ETHUSDT", "yesterday's busiest price (POC)", "1441.5", "1432.8", "0.6% below", "Near", "SHORT", table.rows[0][7]],
      ["BTCUSDT", "the bottom of yesterday's value area (VAL)", "110.2", "110.9", "0.63% above", "Near", "LONG", table.rows[0][7]],
    ]);
    assert.match(table.rows[0][7], /^(\d{1,2} \w{3} )?\d\d:\d\d$/, "the list's own time (as_of), in Colombo time");
    assert.equal(table.left.collapsed, "true");
    assert.equal(table.left.items, 0, "the left column shows only the count");
    assert.match(table.left.text, /^Watching, no signal yet \(2\)/);
    await page.click(`.ps-card[data-signal-id="${S1}"]`);
    await page.waitForSelector(".ps-strength");
    assert.equal(await page.locator(".ps-watching-table").count(), 0, "no table while a signal is selected");
    assert.equal(await page.locator(".ps-list .ps-watching li").count(), 2, "the left list is back as today");
    assert.equal(await page.locator(".ps-list .ps-watching").getAttribute("data-collapsed"), null);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("practice signals live updates (U2): local times, next checks with countdowns, nearness, an explainer; re-read a minute after each 15m close and when the tab is shown, keeping the selection; a failed re-read keeps what is shown, marked", async () => {
  // A clock 14.5 minutes after a whole hour (SYNTHETIC data): the next 15m close is moments away.
  const at = Math.floor(Date.now() / H) * H + 14.5 * 60_000;
  const { page, errors, requests, control } = await openDesk({ width: 1479, clock: at });
  try {
    await page.click("#of-tab-practice");
    await page.waitForSelector(".ps-watching-table tbody tr");
    const before = await page.evaluate(() => ({
      next: document.querySelector("[data-control=practice-next-checks]")?.textContent,
      explainer: document.querySelector(".ps-watching-table .ps-explainer")?.textContent,
      near: [...document.querySelectorAll(".ps-watching-table td.ps-near")].map((n) => n.className),
      updatedTitle: document.querySelector(".ps-list .ps-head .ps-muted span")?.title,
    }));
    assert.match(before.next, /^Next checks: 15m at (\d{1,2} \w{3} )?\d\d:\d\d \(in <1 min\) · 1h at (\d{1,2} \w{3} )?\d\d:\d\d \(in 4[45] min\) · 4h at (\d{1,2} \w{3} )?\d\d:\d\d \(in (\d h )?\d+ min\) \(Colombo\)$/);
    assert.match(before.explainer, /^Levels the price is near right now, closest first\. Not signals/);
    assert.deepEqual(before.near, ["ps-near ps-near-near", "ps-near ps-near-near"]);
    assert.match(before.updatedTitle, /^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d UTC$/, "Colombo time on screen, the exact UTC in the tooltip");
    await page.click(`.ps-card[data-signal-id="${S1}"]`);
    await page.waitForSelector(".ps-strength");
    const reads = () => requests.filter((r) => r.method === "GET").map((r) => r.path.replace(/[0-9a-f-]{36}$/, "{id}"));
    const count = (path) => reads().filter((p) => p === path).length;
    const listBefore = count("/api/research/practice-signals");
    const detailBefore = count("/api/research/practice-signals/{id}");
    // The close passes: the next checks move on, but nothing is read before the close + 1 minute ...
    await page.clock.runFor(50_000);
    assert.equal(count("/api/research/practice-signals"), listBefore, "no re-read before close + 1 minute");
    assert.match(await page.locator(".ps-countdown").first().textContent(), /^\(in 14 min\)$/, "the next checks moved on without a re-read");
    // ... then everything is read again once, and the selection stays.
    await page.clock.runFor(50_000);
    await page.waitForFunction((n) => document.querySelectorAll(".ps-card.is-selected").length === 1 && n, listBefore);
    await page.waitForTimeout(200);
    assert.equal(count("/api/research/practice-signals"), listBefore + 1);
    assert.equal(count("/api/research/practice-signals/watching"), 2);
    assert.equal(count("/api/research/practice-signals/track-record"), 4, "once for each of the two versions, two times");
    assert.equal(count("/api/research/practice-signals/{id}"), detailBefore + 1);
    assert.equal(await page.getAttribute(".ps-card.is-selected", "data-signal-id"), S1, "the selected signal stays selected");
    // A failed re-read keeps the list, the signal and the record on screen, marked not up to date.
    // (re-read by showing the tab again, at most every 30 s)
    control.failReads = true;
    await page.clock.runFor(31_000);
    await page.click("#of-tab-signals");
    await page.click("#of-tab-practice");
    await page.waitForSelector(".ps-list [data-state=stale]");
    assert.equal(await page.locator(".ps-card").count() > 0, true);
    assert.equal(await page.locator(".ps-strength").count(), 1);
    assert.match(await page.locator(".ps-list [data-state=stale]").textContent(), /^Practice signals: not up to date\. The last re-read failed/);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("signal navigation (owner, 2026-12-19): back to the watching list (button, the selected card again, Esc) keeping the scroll; the go chip on another timeframe and Show on chart switch the chart to the signal with boxes on and its candle in view; one auto-refresh chip on Futures", async () => {
  const { page, errors, requests } = await openDesk({ width: 1479, timeframe: "4h" });
  try {
    // On BTC 4h (no SYNTHETIC research data there) the chip names the active BTC 1h signal.
    await page.waitForSelector("[data-control=practice-go-chip]:not([hidden])");
    assert.match(await page.locator("[data-control=practice-go-chip]").innerText(), /^1 signal on BTC: 1h LONG ★★★★ · go ›$/);
    assert.equal(await page.locator(".chart-head [data-control=practice-go-chip]").count(), 1, "in the chart title row");
    // One auto-refresh state on Futures: the Spot status line is taken out (also for screen readers).
    assert.equal(await page.locator("#auto-refresh-status").isHidden(), true);
    assert.equal(await page.locator("#auto-refresh-status").getAttribute("hidden"), "");
    // Back to the watching list.
    await page.click("#of-tab-practice");
    await page.waitForSelector(`.ps-card[data-signal-id="${S1}"]`);
    for (const how of ["button", "card", "esc"]) {
      await page.click(`.ps-card[data-signal-id="${S1}"]`);
      await page.waitForSelector("[data-control=practice-back]");
      const y = await page.evaluate(() => scrollY);
      // (clicked in the page: under the sticky header the test tool would scroll by itself first)
      if (how === "button") await page.locator("[data-control=practice-back]").evaluate((node) => node.click());
      if (how === "card") await page.click(`.ps-card[data-signal-id="${S1}"]`);
      if (how === "esc") { await page.locator("[data-control=practice-back]").evaluate((node) => node.focus({ preventScroll: true })); await page.keyboard.press("Escape"); }
      await page.waitForSelector(".ps-detail.is-wide .ps-watching-table");
      assert.equal(await page.locator(".ps-card.is-selected").count(), 0, how);
      assert.equal(await page.evaluate(() => scrollY), y, `${how}: the page keeps its scroll position`);
    }
    // Show on chart from the list: Futures, Single, BTC 1h, boxes on, the signal's candle in view.
    await page.click(`[data-show-chart="${S1}"]`);
    await page.waitForFunction(() => document.querySelector('#timeframe-pills [data-timeframe="1h"]')?.getAttribute("aria-pressed") === "true");
    await page.waitForSelector(`#chart-container .practice-badge[data-signal-id="${S1}"]`);
    assert.equal(JSON.parse(await page.evaluate(() => localStorage.getItem("spot-research.practice-signals.v1"))).boxes, true);
    // #516 default zoom: the most recent 100 candles (of the 120 SYNTHETIC ones), which include the signal's candle (110).
    await page.waitForFunction((from) => document.querySelector("#chart-container")?.dataset.syncedFrom === String(from), (START + 20 * H) / 1000);
    await page.waitForFunction(() => document.querySelector("[data-control=practice-go-chip]")?.hidden === true);
    assert.ok(requests.every((r) => r.method === "GET"), "nothing written");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

// #516 signal groups and conflicts (owner-answer:signal-groups-design). SYNTHETIC signals:
// a group of three 4h LONGs on one candle (BTC, ETH, SOL; ETH closed at -1.0925 R) and an
// open SOL 4h SHORT (a conflict with the open SOL LONG); S1 and S2 stay single.
const G = (n) => `00000000-0000-4000-8000-00000000010${n}`;
const GROUP_CLOSE = "2026-12-22T00:00:00Z";
const groupPlan = { entry: "58.26", stop: "56.44", target: "61.59", reward_to_risk: "1.83", cancel_price: "56.94" };
const GROUP_ITEMS = [
  ...ITEMS,
  item(G(1), { coin: "BTCUSDT", timeframe: "4h", setup: "S2", setup_name: "Sweep and reclaim", side: "LONG", candle_close_time: GROUP_CLOSE, created_at: GROUP_CLOSE, level: { name: "hours48_low", price: "57.07" }, plan: groupPlan, stars: 1, points: 3, max_points: 7, status: "TRIGGERED" }),
  item(G(2), { coin: "ETHUSDT", timeframe: "4h", setup: "S2", setup_name: "Sweep and reclaim", side: "LONG", candle_close_time: GROUP_CLOSE, created_at: GROUP_CLOSE, level: { name: "hours48_low", price: "57.07" }, plan: groupPlan, stars: 1, points: 3, max_points: 7, status: "CLOSED", decision_allowed: false, outcome: { result: "CLOSED", reason: "STOP", at: "2026-12-22T05:35:00Z", price: "56.44", r_after_costs: "-1.0925" } }),
  item(G(3), { coin: "SOLUSDT", timeframe: "4h", setup: "S2", setup_name: "Sweep and reclaim", side: "LONG", candle_close_time: GROUP_CLOSE, created_at: GROUP_CLOSE, level: { name: "hours48_low", price: "57.07" }, plan: groupPlan, stars: 1, points: 3, max_points: 7, status: "TRIGGERED" }),
  item(G(4), { coin: "SOLUSDT", timeframe: "4h", setup: "S2", setup_name: "Sweep and reclaim", side: "SHORT", candle_close_time: "2026-12-20T16:00:00Z", created_at: "2026-12-20T16:00:00Z", level: { name: "prior_day_high", price: "60.66" }, plan: { entry: "59.51", stop: "61.72", target: "55.96", reward_to_risk: "1.61", cancel_price: "60.79" }, stars: 2, points: 4, max_points: 7, status: "TRIGGERED" }),
];

test("signal groups and conflicts: a 'Group / conflict' line on each card, the amber group note and the red conflict note on the selected signal, one 'results by group' line in the track record; display only (SYNTHETIC)", async () => {
  const { page, errors, requests } = await openDesk({ items: GROUP_ITEMS });
  try {
    await page.click("#of-tab-practice");
    await page.waitForSelector(`.ps-card[data-signal-id="${G(3)}"]`);
    const tags = await page.$$eval(".ps-card", (cards) => Object.fromEntries(cards.map((c) => [c.dataset.signalId, c.querySelector(".ps-card-group")?.textContent])));
    assert.equal(tags[G(1)], "Group / conflict: group of 3");
    assert.equal(tags[G(3)], "Group / conflict: group of 3 · conflict");
    assert.equal(tags[G(4)], "Group / conflict: conflict");
    assert.equal(tags[S1], "Group / conflict: —");
    // The rest of each card is as before (the line is added last).
    assert.equal(await page.$eval(`.ps-card[data-signal-id="${S1}"]`, (c) => c.lastElementChild.className), "ps-card-group ps-muted");

    await page.click(`.ps-card[data-signal-id="${G(3)}"]`);
    await page.waitForSelector('.ps-detail [data-note="group"]');
    const notes = await page.$$eval(".ps-detail .ps-group-note", (n) => n.map((x) => ({ tone: x.dataset.note, text: [...x.children].map((c) => c.textContent) })));
    assert.deepEqual(notes, [
      { tone: "group", text: ["⚠ Moves together with 2 other signals", "3 LONG signals fired on the same 4h candle (22 Dec 05:30 Colombo): BTC, ETH, SOL.", "Crypto coins usually move together, so taking all of them is one large trade, not 3 small ones. Treat the group as one trade."] },
      { tone: "conflict", text: ["⚠ Conflicting signal on this coin", "SOLUSDT 4h also has an open SHORT (S2, signal 20 Dec 21:30 Colombo, entered at 59.51).", "Following both would cancel out. The rules allow one signal per side; this note only makes it visible."] },
    ]);
    // The notes come right after the signal's status line, before the mini chart.
    assert.deepEqual(await page.$$eval(".ps-detail > *", (n) => n.slice(2, 6).map((x) => x.className.split(" ")[0] || x.tagName)), ["ps-muted", "ps-group-note", "ps-group-note", "ps-minichart-holder"]);

    await page.click(`.ps-card[data-signal-id="${G(4)}"]`);
    await page.waitForFunction(() => /open LONG/.test(document.querySelector('.ps-detail [data-note="conflict"]')?.textContent ?? ""));
    assert.equal(await page.locator('.ps-detail [data-note="group"]').count(), 0, "the SHORT is in no group");
    assert.match(await page.locator('.ps-detail [data-note="conflict"]').textContent(), /SOLUSDT 4h also has an open LONG \(S2, signal 22 Dec 05:30 Colombo, entered at 58\.26\)\./);

    await page.click(`.ps-card[data-signal-id="${S1}"]`);
    await page.waitForFunction((id) => document.querySelector(".ps-card.is-selected")?.dataset.signalId === id, S1);
    assert.equal(await page.locator(".ps-detail .ps-group-note").count(), 0, "a single signal gets no note");

    // These SYNTHETIC signals are v1: the line follows the chosen track-record version.
    await page.click('[data-control="practice-record-v1"]');
    await page.waitForSelector('.ps-record-groups[data-version="practice-signals-v1"]');
    assert.equal(await page.locator(".ps-record-groups").textContent(),
      "Results by group (closed signals loaded, all coins, after costs; information only): single 1 (too few to judge) · grouped 1 (too few to judge)");
    assert.deepEqual(requests.filter((r) => r.method !== "GET"), [], "display only: nothing written");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("signal groups and conflicts: a coin filter never hides a real group or conflict (counted from an unfiltered read); if that read fails, none are marked and the panel says so (SYNTHETIC)", async () => {
  const { page, errors, requests, control } = await openDesk({ items: GROUP_ITEMS });
  try {
    await page.click("#of-tab-practice");
    await page.waitForSelector(`.ps-card[data-signal-id="${G(3)}"]`);
    await page.selectOption('#practice-signals [data-filter="coin"]', "SOLUSDT");
    await page.waitForFunction(() => [...document.querySelectorAll(".ps-card")].every((c) => /SOLUSDT/.test(c.textContent)));
    await page.waitForSelector(".ps-card-group");
    const tags = await page.$$eval(".ps-card", (cards) => Object.fromEntries(cards.map((c) => [c.dataset.signalId, c.querySelector(".ps-card-group")?.textContent])));
    assert.deepEqual(tags, { [G(3)]: "Group / conflict: group of 3 · conflict", [G(4)]: "Group / conflict: conflict" }, "SOL is still in its group of 3 with BTC and ETH");
    await page.click(`.ps-card[data-signal-id="${G(3)}"]`);
    await page.waitForSelector('.ps-detail [data-note="group"]');
    assert.match(await page.locator('.ps-detail [data-note="group"]').textContent(), /3 LONG signals fired on the same 4h candle \(22 Dec 05:30 Colombo\): BTC, ETH, SOL\./);
    const lists = requests.filter((r) => r.method === "GET" && r.path === "/api/research/practice-signals");
    assert.ok(lists.some((r) => /coin=SOLUSDT/.test(r.query)) && lists.some((r) => !/coin=/.test(r.query)), "the filtered list and one unfiltered read");
    // The unfiltered read fails: nothing is marked from the filtered list alone; the reason is shown.
    await page.selectOption('#practice-signals [data-filter="coin"]', "");
    await page.waitForFunction(() => [...document.querySelectorAll(".ps-card")].some((c) => !/SOLUSDT/.test(c.textContent)));
    control.failAll = true;
    await page.selectOption('#practice-signals [data-filter="coin"]', "SOLUSDT");
    await page.waitForFunction(() => [...document.querySelectorAll(".ps-card")].every((c) => /SOLUSDT/.test(c.textContent)));
    await page.waitForSelector('[data-state="groups-unchecked"]');
    assert.match(await page.locator('[data-state="groups-unchecked"]').textContent(), /could not be checked across all signals .*none are marked/);
    assert.deepEqual(await page.$$eval(".ps-card-group", (n) => [...new Set(n.map((x) => x.textContent))]), ["Group / conflict: —"]);
    assert.deepEqual(requests.filter((r) => r.method !== "GET"), [], "display only: nothing written");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("track record: a v1 / v2 switch (default v2, served by default); v2 empty says so; v1 asks for rules_version=practice-signals-v1", async () => {
  // SYNTHETIC: v2 has no closed signal yet (zeros), v1 has RECORD.
  const zero = (setup, setup_name) => ({ setup, setup_name, label: "Practice — not validated", n: 0, needed: 30, judgement: "too few to judge", win_percent: null, win_percent_range: null, average_r_after_costs: null, signals: 0, cancelled: 0, open: 0 });
  const recordV2 = { ...RECORD, rules_version: "practice-signals-v2", by_setup: [{ ...zero("S1", "Failed selling/buying at a level"), signals: 3, open: 2, cancelled: 1 }, zero("S2", "Sweep and reclaim"),
    { ...zero("S4", "SYNTHETIC research signal"), n: 4, signals: 5, open: 1 }] };
  const { page, errors, requests } = await openDesk({ recordV2 });
  try {
    await page.click("#of-tab-practice");
    await page.waitForSelector('[data-control="practice-record-empty"]');
    assert.equal(await page.textContent('[data-control="practice-record-v2"]'), "v2 (experimental, since 23 Dec)");
    assert.equal(await page.textContent('[data-control="practice-record-v1"]'), "v1 (original targets)");
    assert.equal(await page.getAttribute('[data-control="practice-record-v2"]', "aria-pressed"), "true");
    assert.equal(await page.textContent('[data-control="practice-record-empty"]'), "No v2 signals closed yet");
    // The message sits above the tables, which stay: S4 and v2's open and cancelled counts.
    assert.equal(await page.locator(".ps-record-grid").count(), 1, "tables kept");
    assert.ok(await page.$eval('[data-control="practice-record-empty"]', (node) => Boolean(node.compareDocumentPosition(document.querySelector(".ps-record-grid")) & Node.DOCUMENT_POSITION_FOLLOWING)), "message above the tables");
    const rows = await page.$$eval(".ps-record-setups tbody tr", (trs) => trs.map((tr) => [...tr.cells].slice(0, 5).map((td) => td.textContent)));
    assert.deepEqual(rows.map((r) => [r[0], r[2], r[3], r[4]]), [["S1 Failed selling/buying at a level", "3", "2", "1"], ["S2 Sweep and reclaim", "0", "0", "0"], ["S4 SYNTHETIC research signal", "5", "1", "0"]]);
    const reads = () => requests.filter((r) => r.path.endsWith("/track-record")).map((r) => r.query);
    await page.waitForSelector('[data-control="practice-record-only"]');
    assert.deepEqual(reads(), ["", "?rules_version=practice-signals-v1"], "v2 is the server's default; v1 is read too, once");
    await page.click('[data-control="practice-record-v1"]');
    await page.waitForSelector(".ps-record-grid td");
    assert.equal(await page.getAttribute('[data-control="practice-record-v1"]', "aria-pressed"), "true");
    assert.equal(await page.locator('[data-control="practice-record-empty"]').count(), 0);
    assert.match(await page.textContent(".ps-record-grid"), /S2 Sweep and reclaim/);
    assert.deepEqual(reads(), ["", "?rules_version=practice-signals-v1"], "the switch reads nothing again");
    assert.equal(requests.filter((r) => r.method !== "GET").length, 0);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("track record: switching v1 → v2 fast, a late v1 reply is dropped and never shown under v2 (SYNTHETIC delays)", async () => {
  const zero = (setup, setup_name) => ({ setup, setup_name, label: "Practice — not validated", n: 0, needed: 30, judgement: "too few to judge", win_percent: null, win_percent_range: null, average_r_after_costs: null, signals: 0, cancelled: 0, open: 0 });
  const recordV2 = { ...RECORD, rules_version: "practice-signals-v2", by_setup: [zero("S1", "Failed selling/buying at a level"), zero("S2", "Sweep and reclaim")] };
  const { page, errors, requests } = await openDesk({ recordV2, recordDelay: { v1: 1500 } });
  try {
    await page.click("#of-tab-practice");
    await page.waitForSelector('[data-control="practice-record-empty"]');
    await page.click('[data-control="practice-record-v1"]');
    await page.click('[data-control="practice-record-v2"]');
    await page.waitForSelector('[data-control="practice-record-empty"]');
    // Let the slow v1 reply land, then redraw the panel (opening a signal) so anything stored would show.
    await new Promise((done) => setTimeout(done, 2200));
    await page.click(`.ps-card[data-signal-id="${S1}"]`);
    await page.waitForSelector(".ps-detail .ps-title");
    assert.equal(requests.filter((r) => r.query === "?rules_version=practice-signals-v1").length, 1, "v1 was asked for");
    assert.equal(await page.getAttribute('[data-control="practice-record-v2"]', "aria-pressed"), "true");
    assert.equal(await page.locator('[data-control="practice-record-empty"]').count(), 1, "still v2");
    const signals = await page.$$eval(".ps-record-setups tbody tr", (trs) => trs.map((tr) => tr.cells[2].textContent));
    assert.deepEqual(signals, ["0", "0"], "v2 figures, not v1's 9 and 33");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("results by group follow the chosen track-record version: v2 with nothing closed says so; v2 counts only v2 signals; v1 only v1 (SYNTHETIC)", async () => {
  const closed = (r) => ({ status: "CLOSED", outcome: { result: "CLOSED", r_after_costs: r } });
  const base = { coin: "BTCUSDT", timeframe: "1h", side: "LONG", setup: "S1", setup_name: "Failed selling/buying at a level", stars: 3, plan: { entry: "110", stop: "108", target: "113" } };
  const v1 = [item("00000000-0000-4000-8000-0000000000a1", { ...base, ...closed("1.50"), candle_close_time: iso(START + 10 * H), created_at: iso(START + 10 * H) }),
    item("00000000-0000-4000-8000-0000000000a2", { ...base, ...closed("-1.00"), coin: "ETHUSDT", candle_close_time: iso(START + 30 * H), created_at: iso(START + 30 * H) })];
  const v2open = item("00000000-0000-4000-8000-0000000000b1", { ...base, rules_version: "practice-signals-v2", status: "ACTIVE", coin: "SOLUSDT", candle_close_time: iso(START + 50 * H), created_at: iso(START + 50 * H) });
  const v2closed = item("00000000-0000-4000-8000-0000000000b2", { ...base, ...closed("0.40"), rules_version: "practice-signals-v2", coin: "XRPUSDT", candle_close_time: iso(START + 70 * H), created_at: iso(START + 70 * H) });
  const line = (page, version) => page.waitForSelector(`.ps-record-groups[data-version="${version}"]`).then(() => page.locator(".ps-record-groups").textContent());
  // 1: v1 closed signals and an open v2 one.
  {
    const { page, errors, requests } = await openDesk({ items: [...v1, v2open] });
    try {
      await page.click("#of-tab-practice");
      assert.equal(await line(page, "practice-signals-v2"), "Results by group: No v2 signals closed yet");
      await page.click('[data-control="practice-record-v1"]');
      assert.equal(await line(page, "practice-signals-v1"), "Results by group (closed signals loaded, all coins, after costs; information only): single 2 (too few to judge) · grouped 0 (too few to judge)");
      assert.deepEqual(requests.filter((r) => r.method !== "GET"), []);
      assert.deepEqual(errors, []);
    } finally {
      await page.close();
    }
  }
  // 2: one closed v2 signal: v2 counts it alone.
  {
    const { page, errors } = await openDesk({ items: [...v1, v2closed] });
    try {
      await page.click("#of-tab-practice");
      assert.equal(await line(page, "practice-signals-v2"), "Results by group (closed signals loaded, all coins, after costs; information only): single 1 (too few to judge) · grouped 0 (too few to judge)");
      assert.deepEqual(errors, []);
    } finally {
      await page.close();
    }
  }
});

test("why a signal ended: every reason on its card (after the R result; cancels in words, code in the tooltip) and on the detail's first line; colours (SYNTHETIC)", async () => {
  const base = { setup: "S2", setup_name: "Sweep and reclaim", side: "SHORT", level: { name: "prior_day_high", price: "106.5" }, plan: { entry: "106.2", stop: "106.9", target: "104.8", reward_to_risk: "2.00", cancel_price: "106.6" }, stars: 3, points: 5, max_points: 7, decision_allowed: false };
  const cases = [
    ["CLOSED", "TARGET", "+1.95R after costs · target hit ✓", "ps-end-target"],
    ["CLOSED", "STOP", "-1.09R after costs · stop hit", "ps-end-stop"],
    ["CLOSED", "STOP_GAP", "-1.40R after costs · stop hit (gap)", "ps-end-stop"],
    ["CLOSED", "TIME_EXIT", "+0.30R after costs · time limit reached", "ps-end-time"],
    ["CLOSED", "LIQUIDATION", "-5.00R after costs · liquidated", "ps-end-stop"],
    ["CLOSED", "SOME_NEW_CODE", "+0.10R after costs · SOME_NEW_CODE", null],
    ["CANCELLED", "STOP_TOUCHED_FIRST", "cancelled · price hit the stop before reaching the entry", null],
    ["CANCELLED", "NOT_ENTERED_IN_TIME", "cancelled · entry price not reached in time", null],
    ["CANCELLED", "OPENED_BEYOND_TARGET", "cancelled · price opened beyond the target before entry", null],
    ["CANCELLED", "SOME_CANCEL_CODE", "cancelled · SOME_CANCEL_CODE", null],
  ];
  const items = cases.map(([status, reason, text], i) => {
    const r = status === "CLOSED" ? text.split("R after")[0] : null;
    const at = START + (20 + i * 8) * H;
    return item(`00000000-0000-4000-8000-0000000001${String(i).padStart(2, "0")}`, { ...base, coin: ["BTCUSDT", "ETHUSDT"][i % 2], candle_close_time: iso(at), created_at: iso(at), status,
      outcome: { result: status, reason, at: iso(at + 3 * H), price: "105", r_after_costs: r === null ? null : r.replace("+", ""), r_before_costs: null, missing_minutes: 0 } });
  });
  const { page, errors, requests } = await openDesk({ items, storage: { filter: { show: "ALL" } } });
  try {
    await page.click("#of-tab-practice");
    await page.waitForSelector(`.ps-card[data-signal-id="${items.at(-1).signal_id}"]`);
    for (const [index, [, reason, text, tone]] of cases.entries()) {
      const id = items[index].signal_id;
      const shown = await page.$eval(`.ps-card[data-signal-id="${id}"] [data-control="practice-end-reason"]`, (node) => ({ line: node.parentElement.textContent, title: node.title, code: node.dataset.reason, classes: node.className }));
      assert.equal(shown.line, text, reason);
      assert.equal(shown.title, `Reason code: ${reason}`);
      assert.equal(shown.code, reason);
      if (tone) assert.ok(shown.classes.includes(tone), `${reason}: ${shown.classes}`);
      else assert.ok(!/ps-end-(target|stop|time)/.test(shown.classes), `${reason}: no colour`);
    }
    const colour = (reason) => page.$eval(`.ps-card [data-reason="${reason}"]`, (node) => getComputedStyle(node).color);
    assert.equal(await colour("TARGET"), "rgb(63, 185, 80)", "green");
    assert.equal(await colour("STOP"), "rgb(248, 81, 73)", "red");
    assert.equal(await colour("TIME_EXIT"), "rgb(210, 153, 34)", "amber");
    // The detail's first line: a closed and a cancelled one.
    for (const index of [0, 7]) {
      const id = items[index].signal_id;
      await page.click(`.ps-card[data-signal-id="${id}"]`);
      await page.waitForFunction((want) => document.querySelector(".ps-detail .ps-title") && document.querySelector(".ps-card.is-selected")?.dataset.signalId === want, id);
      await page.waitForSelector('.ps-detail [data-control="practice-end-reason"]');
      const first = await page.$eval('.ps-detail [data-control="practice-end-reason"]', (node) => node.parentElement.textContent);
      assert.match(first, index === 0 ? /^SHORT · closed · \+1\.95R after costs · target hit ✓ · signal candle closed .+ \(Colombo\)$/ : /^SHORT · cancelled · entry price not reached in time · signal candle closed .+ \(Colombo\)$/, first);
    }
    assert.deepEqual(requests.filter((r) => r.method !== "GET"), [], "display only");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});
