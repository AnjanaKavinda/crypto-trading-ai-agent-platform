// #516 Signal profile (auto FRVP around a signal, owner-answer:signal-profile-design) in the
// browser: the "Show signal profile (auto FRVP)" checkbox (off by default), the histogram
// inside its range, POC/VAH/VAL and zones with labels that never cover the price tags, the
// signal's box and badge or its level labels (also with A+ labels at 1479 px), and the card's
// "Volume around this signal". Every API response and candle below is SYNTHETIC (labelled;
// not market data, not real signals or results). No network is used.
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

// SYNTHETIC OF2 body: 120 1h candles on a 24-candle wave (peaks at i % 24 = 6, troughs at 18)
// with a varying volume, ending at the current hour.
function futuresBody(symbol) {
  const wave = (i) => 110 + 4 * Math.sin((2 * Math.PI * (i - 0)) / 24);
  const candle = (i, base = 0) => ({ open_time: iso(START + i * H), close_time: iso(START + (i + 1) * H), open: (base + wave(i)).toFixed(2), high: (base + wave(i) + 0.6).toFixed(2), low: (base + wave(i) - 0.4).toFixed(2), close: (base + wave(i) + 0.2).toFixed(2), volume: String(10 + ((i * 7) % 11)) });
  return {
    label: "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER", symbol, market: "usdm", research_only: true, temporal_context: "RESEARCH_SNAPSHOT", interval: "1h",
    window: { start: iso(START), end: iso(START + 120 * H), limit: 500 },
    perp_candles: Array.from({ length: 120 }, (_, i) => candle(i)),
    premium_index: Array.from({ length: 120 }, (_, i) => ({ ...candle(i, -110), open: "0.0001", high: "0.0002", low: "0.00005", close: "0.00012", volume: "0" })),
    funding: [{ funding_time: iso(START + 8 * H), funding_rate: "0.00010000" }],
    funding_interval_ms: 8 * H, mark_candles: null, mark_unavailable_reason: "MARK_FILE_NOT_FETCHED (fetch with --include-mark)",
    provenance: ["klines", "premium", "funding"].map((dataset, i) => ({ dataset, interval: "1h", venue: "BINANCE-USDM", fetched_at: `2026-12-0${5 + i}T10:00:00Z` })),
    authority: AUTHORITY,
  };
}

// SYNTHETIC practice signal: S1 active LONG on the trough candle 114 (setup level at its low), one level in the way.
// The latest swing high above the level, confirmed by candle 114, is the peak at candle 102.
const S1 = "00000000-0000-4000-8000-000000000001";
const item = (id, extra) => ({ signal_id: id, label: "Practice — not validated", rules_version: "practice-signals-v1", market: "usdm", coin: "BTCUSDT", timeframe: "1h", expires_at: null, levels_not_available: [], decision: null, decision_allowed: true, outcome: null, costs: { round_trip_percent: "0.16", share_of_risk_percent: "4.4" }, ...extra });
const ITEMS = [
  item(S1, { setup: "S1", setup_name: "Failed selling/buying at a level", side: "LONG", candle_close_time: iso(START + 115 * H), created_at: iso(START + 115 * H), level: { name: "prior_day_poc", price: "105.6" },
    plan: { entry: "106.0", stop: "105.2", target: "113.5", target_level: "prior_week_high", levels_in_the_way: [{ name: "hours48_high", price: "112.0" }], reward_to_risk: "9.00", cancel_price: "105.3" }, stars: 4, points: 6, max_points: 7, status: "TRIGGERED" }),
];
const PARTS = { level: { points: 2, max: 2, reason: "SYNTHETIC" }, order_flow: { points: 2, max: 2, reason: "SYNTHETIC" }, trend: { points: 0, max: 1, reason: "SYNTHETIC" }, costs: { points: 1, max: 1, reason: "SYNTHETIC" }, event_risk: { points: 1, max: 1, reason: "SYNTHETIC" } };
const detailBody = (id, items = ITEMS) => {
  const base = items.find((entry) => entry.signal_id === id);
  return { notice: NOTICE, authority: AUTHORITY, signal: { ...base, strength: { stars: base.stars, points: base.points, max_points: 7, parts: PARTS, meaning: "SYNTHETIC" },
    words: { what_is_happening: "SYNTHETIC words.", entry: "SYNTHETIC", stop: "SYNTHETIC", target: "SYNTHETIC", cancelled_if: "SYNTHETIC", time_exit: "SYNTHETIC", levels_not_available: [], not_full_marks: [] },
    sizing: { formula: "SYNTHETIC", stop_percent: "0.7181", round_trip_cost_percent: "0.16", target_percent: "1.4363", account_size: "1000", risk_percent: "1", risk_amount: "10.00", position_size_usdt: "1222.49", position_size_coin: "10.97389587", loss_if_stopped: "-10.00", win_if_target: "+16.33", position_to_account: "1.22", left_out: [], note: "SYNTHETIC" },
    history: [], decisions: [], inputs: { candles: [] } } };
};
const listBody = (items = ITEMS) => ({ notice: NOTICE, authority: AUTHORITY, rules_version: "practice-signals-v1", coins: ["BTCUSDT"], engine: { disabled_reason: null, status: "RUNNING", updated_at: iso(START + 119 * H) }, s4_status: "AVAILABLE", complete: true, items });
const EMPTY = { notice: NOTICE, authority: AUTHORITY, label: "SYNTHETIC", note: "SYNTHETIC", as_of: iso(START + 119 * H), stale: false, unavailable: {}, items: [], by_setup: [], by_stars: [], notes: [] };

async function openDesk({ width = 1570, layout = "single", storage = { boxes: true }, items = ITEMS, display = null } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  page.setDefaultTimeout(15_000);
  const errors = [];
  const writes = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(([mode, stored, shown]) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-market.v1", "futures");
    localStorage.setItem("spot-research.desk-preferences.v1", JSON.stringify({ mode: "pro", visible: [], volume: false, signals: false }));
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: "1h" }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    if (stored) localStorage.setItem("spot-research.practice-signals.v1", stored);
    if (shown) localStorage.setItem("spot-research.chart-display.v1", shown);
    sessionStorage.setItem("seeded", "1");
  }, [layout, storage ? JSON.stringify(storage) : null, display ? JSON.stringify(display) : null]);
  await page.route(`${API}/**`, (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (request.method() !== "GET") writes.push(url.pathname);
    if (url.pathname.startsWith("/api/research/practice-signals")) {
      if (url.pathname.endsWith("/track-record") || url.pathname.endsWith("/watching")) return json(EMPTY);
      const id = url.pathname.split("/").at(-1);
      return json(id.length === 36 ? detailBody(id, items) : listBody(items));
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
  if (layout === "single") await page.waitForSelector("#chart-container canvas");
  return { page, errors, writes };
}

const menu = async (page, control, on) => {
  await page.locator("#practice-menu > summary").click();
  const box = page.locator(`[data-control="${control}"]`);
  if ((await box.isChecked()) !== on) await box.click();
  await page.locator("#practice-menu > summary").click();
};

// What the profile layer drew, and every label's box against the protected areas.
const profile = (page) => page.evaluate(() => {
  const c = document.querySelector("#chart-container");
  const overlay = c.querySelector(".chart-overlay");
  const plot = Number(overlay.querySelector('clipPath[id^="price-pane-clip"] rect')?.getAttribute("width"));
  const shapes = c.querySelector(".signal-profile-shapes");
  const group = overlay.querySelector(".signal-profile-labels");
  const box = (n) => { const b = n.getBBox(); return { x: b.x, y: b.y, width: b.width, height: b.height }; };
  const attr = (n) => ({ x: +n.getAttribute("x"), y: +n.getAttribute("y"), width: +n.getAttribute("width"), height: +n.getAttribute("height") });
  const hit = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  const labels = [...(group?.querySelectorAll("text.signal-profile-label") ?? [])];
  const guarded = [...c.querySelectorAll(".chart-under .practice-box rect"), ...overlay.querySelectorAll(".practice-badge rect")].map(attr)
    .concat([...overlay.querySelectorAll("text.signal-level-label")].map(box));
  const rects = labels.map(box);
  return {
    from: shapes?.dataset.from ?? null, to: shapes?.dataset.to ?? null,
    bins: shapes?.querySelectorAll(".signal-profile-bin").length ?? 0,
    lines: [...(shapes?.querySelectorAll(".signal-profile-line") ?? [])].map((n) => n.getAttribute("class").split(" ").at(-1)),
    zones: [...(shapes?.querySelectorAll(".signal-profile-zone") ?? [])].map((n) => n.getAttribute("class").split(" ").at(-1)),
    texts: labels.map((n) => n.firstChild.textContent),
    tooltip: group?.querySelector("[data-tip]")?.dataset.tip ?? "",
    fontSize: labels[0] ? getComputedStyle(labels[0]).fontSize : null,
    covering: rects.filter((r) => guarded.some((g) => hit(r, g))).length,
    overlapping: rects.filter((r, i) => rects.some((o, j) => j !== i && hit(r, o))).length,
    labelRight: Math.max(0, ...rects.map((r) => r.x + r.width)),
    levelLabels: overlay.querySelectorAll("text.signal-level-label").length,
    badges: overlay.querySelectorAll(".practice-badge").length,
    plot,
  };
});

test("chart: 'Show signal profile (auto FRVP)' off by default; on, the profile from the swing high to the signal candle, POC/VAH/VAL and zones, labels clear of boxes, levels and price tags", async () => {
  const { page, errors, writes } = await openDesk();
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container .practice-badge") && document.querySelector("#chart-container .signal-levels"));
    await page.locator("#practice-menu > summary").click();
    const rows = await page.$$eval("#practice-menu-panel .ps-menu-row", (nodes) => nodes.map((n) => n.textContent.trim().replace(/\s+/g, " ")));
    assert.deepEqual(rows.slice(0, 5), ["Show practice signals on the chart", "Show active signals", "Show closed signals (faded)", "Show signal levels", "Show signal profile (auto FRVP)"]);
    assert.equal(await page.locator('[data-control="practice-profile"]').isChecked(), false, "off by default");
    await page.locator("#practice-menu > summary").click();
    assert.equal(await page.locator(".signal-profile-shapes, .signal-profile-labels").count(), 0);
    const before = await profile(page);

    await menu(page, "practice-profile", true);
    await page.waitForSelector("#chart-container .signal-profile-labels");
    const drawn = await profile(page);
    assert.deepEqual([drawn.from, drawn.to], ["67", "114"], "range: swing high (candle 102) to the signal candle (114) is 13 hours, extended back to 48 hours");
    assert.ok(drawn.bins > 0);
    assert.deepEqual(drawn.lines, ["signal-profile-poc", "signal-profile-vah", "signal-profile-val"]);
    assert.ok(drawn.zones.includes("signal-profile-zone-high"), JSON.stringify(drawn.zones));
    assert.ok(drawn.texts.some((t) => /^POC [\d.]+ \(signal profile\)$/.test(t)), JSON.stringify(drawn.texts));
    assert.ok(drawn.texts.every((t) => /\(signal profile\)$|^(high|low)-volume zone [\d.]+–[\d.]+$/.test(t)), JSON.stringify(drawn.texts));
    assert.match(drawn.tooltip, /top 20% by volume/);
    assert.match(drawn.tooltip, /bottom 20% lying between two high-volume areas/);
    assert.match(drawn.tooltip, /Value area 70%/);
    assert.equal(drawn.covering, 0, "no label covers a box, a badge or a level label");
    assert.equal(drawn.overlapping, 0, "labels never overlap each other");
    assert.ok(drawn.labelRight <= drawn.plot - 58, `labels end left of the price tags (${JSON.stringify(drawn)})`);
    assert.deepEqual([drawn.levelLabels, drawn.badges], [before.levelLabels, before.badges], "the existing levels and badges are unchanged");

    await menu(page, "practice-profile", false);
    await page.waitForFunction(() => !document.querySelector(".signal-profile-shapes, .signal-profile-labels"));
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, [], "display only: nothing is written");
  } finally {
    await page.close();
  }
});

test("A+ labels at 1479 px: profile labels at the larger size, still clear of boxes, level labels and price tags", async () => {
  const { page, errors, writes } = await openDesk({ width: 1479, storage: { boxes: true, profile: true }, display: { scaleIndicators: false, labels: "Large" } });
  try {
    await page.waitForSelector("#chart-container .signal-profile-labels");
    const drawn = await profile(page);
    assert.equal(drawn.fontSize, "13px");
    assert.ok(drawn.texts.length > 0);
    assert.equal(drawn.covering, 0, JSON.stringify(drawn));
    assert.equal(drawn.overlapping, 0, JSON.stringify(drawn));
    assert.ok(drawn.labelRight <= drawn.plot - 58, JSON.stringify(drawn));
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});

test("card: 'Volume around this signal' places entry, stop, target and the level in the way, with the legend and the information-only note", async () => {
  const { page, errors, writes } = await openDesk();
  try {
    await page.waitForSelector("#chart-container canvas");
    await page.click("#of-tab-practice");
    await page.click(`.ps-card[data-signal-id="${S1}"]`);
    await page.waitForSelector('[data-control="practice-signal-profile"][data-state="ok"]');
    const card = await page.evaluate(() => {
      const box = document.querySelector('[data-control="practice-signal-profile"]');
      return {
        head: box.querySelector("h4").textContent,
        range: box.querySelector(".ps-profile-range").textContent,
        rows: [...box.querySelectorAll("tbody tr")].map((tr) => [...tr.children].map((td) => td.textContent)),
        text: box.textContent,
      };
    });
    assert.equal(card.head, "Volume around this signal");
    assert.match(card.range, /^Range: swing high .+ → signal candle .+ \(Colombo\) · range extended to 48 hours · POC [\d.]+ · VAH [\d.]+ · VAL [\d.]+$/);
    assert.deepEqual(card.rows.map((r) => r.slice(0, 2)), [["Entry", "106.0"], ["Stop", "105.2"], ["Target", "113.5"], ["In the way · 48h high", "112.0"]]);
    assert.ok(card.rows.every((r) => /(inside the value area|outside the value area)/.test(r[2])), JSON.stringify(card.rows));
    assert.ok(card.text.includes("high volume = accepted price, stalls/targets · ■ low volume = rejected price, fast moves or sharp turns at the edge"));
    assert.ok(card.text.includes("Information only: not a signal rule, not used in stars"));
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});

// SYNTHETIC short range: an active LONG on candle 105, three candles after the peak at 102.
const SHORT_ITEMS = [item(S1, { ...ITEMS[0], candle_close_time: iso(START + 106 * H), created_at: iso(START + 106 * H), level: { name: "prior_day_poc", price: "112.0" },
  plan: { entry: "112.2", stop: "111.5", target: "116.0", target_level: "prior_week_high", levels_in_the_way: [], reward_to_risk: "5.43", cancel_price: "111.6" } })];

test("short range (4 candles): extended back to 48 hours, zones show, and the card says 'range extended to 48 hours'; the limits are menu settings, remembered", async () => {
  const { page, errors, writes } = await openDesk({ items: SHORT_ITEMS, storage: { boxes: true, profile: true } });
  try {
    await page.waitForSelector("#chart-container .signal-profile-labels");
    const drawn = await profile(page);
    assert.deepEqual([drawn.from, drawn.to], ["58", "105"]);
    assert.deepEqual(drawn.lines, ["signal-profile-poc", "signal-profile-vah", "signal-profile-val"]);
    assert.ok(drawn.zones.includes("signal-profile-zone-high"), JSON.stringify(drawn.zones));
    await page.click("#of-tab-practice");
    await page.click(`.ps-card[data-signal-id="${S1}"]`);
    await page.waitForSelector('[data-control="practice-signal-profile"][data-state="ok"]');
    const range = await page.textContent(".ps-profile-range");
    assert.match(range, /\(Colombo\) · range extended to 48 hours · POC /);
    assert.doesNotMatch(range, /range too short for zones/);
    const where = await page.$$eval('[data-control="practice-signal-profile"] tbody td:last-child', (cells) => cells.map((c) => c.textContent));
    assert.equal(where.length, 3, JSON.stringify(where));
    // The two limits in "Signals on chart": defaults 48 hours and 1 week; "at least 24 hours" redraws and is remembered.
    await page.locator("#practice-menu > summary").click();
    assert.equal(await page.locator('[data-control="practice-profile-min"]').inputValue(), "48");
    assert.equal(await page.locator('[data-control="practice-profile-max"]').inputValue(), "168");
    assert.deepEqual(await page.$$eval('[data-control="practice-profile-max"] option', (o) => o.map((n) => n.textContent)), ["3 days", "1 week", "2 weeks"]);
    await page.selectOption('[data-control="practice-profile-min"]', "24");
    await page.locator("#practice-menu > summary").click();
    await page.waitForFunction(() => document.querySelector("#chart-container .signal-profile-shapes")?.dataset.from === "82");
    await page.waitForFunction(() => / · range extended to 24 hours · /.test(document.querySelector(".ps-profile-range")?.textContent ?? ""));
    const saved = await page.evaluate(() => JSON.parse(localStorage.getItem("spot-research.practice-signals.v1")));
    assert.deepEqual([saved.profileMinHours, saved.profileMaxHours], [24, 168]);
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});

test("practice page: the honest line with the targets-study link; the v2 card line only on a signal marked practice-signals-v2", async () => {
  // SYNTHETIC: the same signal marked v2, and a second (v1) one.
  const V2 = "00000000-0000-4000-8000-000000000009";
  const items = [item(S1, { ...ITEMS[0] }), item(V2, { ...ITEMS[0], signal_id: V2, rules_version: "practice-signals-v2", candle_close_time: iso(START + 114 * H), created_at: iso(START + 114 * H) })];
  const { page, errors, writes } = await openDesk({ items });
  try {
    await page.click("#of-tab-practice");
    await page.waitForSelector(`.ps-card[data-signal-id="${V2}"]`);
    const line = await page.locator('[data-control="practice-honest-line"]');
    assert.equal(await line.count(), 1);
    assert.equal((await line.textContent()).trim(), "Practice signals only: In past data (2025–2026, 3,631 entered trades), these signals lost about 0.07R a trade after costs. The targets study result");
    assert.equal(await line.locator("a").getAttribute("href"), "https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform/issues/516#issuecomment-7977530954");
    const v2 = "Experimental: lost money on average in past data. Target rule chosen for comfort. Not shown to earn more than v1.";
    assert.equal(await page.textContent(`.ps-card[data-signal-id="${V2}"] [data-control="practice-v2-line"]`), v2);
    assert.equal(await page.locator(`.ps-card[data-signal-id="${S1}"] [data-control="practice-v2-line"]`).count(), 0, "v1: nothing");
    await page.click(`.ps-card[data-signal-id="${V2}"]`);
    await page.waitForSelector('.ps-detail .ps-v2-note [data-control="practice-v2-line"]');
    assert.equal(await page.textContent('.ps-detail .ps-v2-note'), v2);
    await page.click(`.ps-card[data-signal-id="${S1}"]`);
    await page.waitForFunction((id) => document.querySelector(".ps-detail .ps-title") && document.querySelector(`.ps-card[data-signal-id="${id}"]`)?.getAttribute("aria-pressed") === "true", S1);
    await page.waitForSelector(".ps-detail .ps-plan");
    assert.equal(await page.locator(".ps-detail .ps-v2-note").count(), 0, "v1 detail: nothing");
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});

test("practice page: v1 / v2 tag on each card; the API's break-even sentence under the comfort line on a v2 card and its detail", async () => {
  // SYNTHETIC: the same signal marked v2 with the API's two notes, and a second (v1) one.
  const V2 = "00000000-0000-4000-8000-000000000009";
  const breakEven = "A target about 0.4R away needs roughly three wins in four to break even after costs; rule C won 69.8% in the 2025–2026 test.";
  const items = [item(S1, { ...ITEMS[0] }), item(V2, { ...ITEMS[0], signal_id: V2, rules_version: "practice-signals-v2", target_note: "Target rule chosen for comfort. Not shown to earn more than v1.", break_even_note: breakEven, candle_close_time: iso(START + 114 * H), created_at: iso(START + 114 * H) })];
  const { page, errors, writes } = await openDesk({ items });
  try {
    await page.click("#of-tab-practice");
    await page.waitForSelector(`.ps-card[data-signal-id="${V2}"]`);
    assert.equal(await page.textContent(`.ps-card[data-signal-id="${V2}"] .ps-card-head [data-control="practice-version-tag"]`), "v2");
    assert.equal(await page.textContent(`.ps-card[data-signal-id="${S1}"] .ps-card-head [data-control="practice-version-tag"]`), "v1");
    const lines = await page.$$eval(`.ps-card[data-signal-id="${V2}"] .ps-v2-line`, (nodes) => nodes.map((node) => [node.dataset.control, node.textContent]));
    assert.deepEqual(lines, [["practice-v2-line", "Experimental: lost money on average in past data. Target rule chosen for comfort. Not shown to earn more than v1."], ["practice-break-even-line", breakEven]], "under the comfort line");
    assert.equal(await page.locator(`.ps-card[data-signal-id="${S1}"] [data-control="practice-break-even-line"]`).count(), 0, "v1: nothing");
    await page.click(`.ps-card[data-signal-id="${V2}"]`);
    await page.waitForSelector('.ps-detail [data-control="practice-break-even-line"]');
    assert.deepEqual(await page.$$eval(".ps-detail .ps-v2-note", (nodes) => nodes.map((node) => node.textContent)), ["Experimental: lost money on average in past data. Target rule chosen for comfort. Not shown to earn more than v1.", breakEven]);
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});

test("signal profile menu: shows the minimum actually used when the saved minimum is above the maximum (96 hours, at most 3 days → 72)", async () => {
  const { page, errors, writes } = await openDesk({ storage: { boxes: true, levels: true, profile: true, profileMinHours: 96, profileMaxHours: 72 } });
  try {
    await page.click("#practice-menu > summary");
    await page.waitForSelector('[data-control="practice-profile-min"]');
    assert.equal(await page.inputValue('[data-control="practice-profile-min"]'), "72");
    assert.equal(await page.inputValue('[data-control="practice-profile-max"]'), "72");
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});
