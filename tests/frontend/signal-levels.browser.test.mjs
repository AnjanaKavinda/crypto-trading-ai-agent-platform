// #516 Signal levels on the chart (owner-answer:signal-levels-design) in the browser:
// the selected signal's stored levels as lines and left labels, R ticks on the box
// edge, the "Show signal levels" checkbox, and the "Levels in this signal" table with
// live sizing. Every API response and candle below is SYNTHETIC (labelled; not
// market data, not real signals or results). No network is used.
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

// SYNTHETIC practice signals: S1 active LONG (candle 110, one level in the way), S2 closed SHORT (candle 60 to 75).
const S1 = "00000000-0000-4000-8000-000000000001";
const S2 = "00000000-0000-4000-8000-000000000002";
const item = (id, extra) => ({ signal_id: id, label: "Practice — not validated", rules_version: "practice-signals-v1", market: "usdm", coin: "BTCUSDT", timeframe: "1h", expires_at: null, levels_not_available: [], decision: null, decision_allowed: true, outcome: null, costs: { round_trip_percent: "0.16", share_of_risk_percent: "4.4" }, ...extra });
const ITEMS = [
  item(S1, { setup: "S1", setup_name: "Failed selling/buying at a level", side: "LONG", candle_close_time: iso(START + 111 * H), created_at: iso(START + 111 * H), level: { name: "prior_day_poc", price: "110.5" },
    plan: { entry: "111.4", stop: "110.6", target: "113", target_level: "prior_week_high", levels_in_the_way: [{ name: "hours48_high", price: "112.2" }], reward_to_risk: "2.00", cancel_price: "110.7" }, stars: 4, points: 6, max_points: 7, status: "TRIGGERED" }),
  item(S2, { setup: "S2", setup_name: "Sweep and reclaim", side: "SHORT", candle_close_time: iso(START + 61 * H), created_at: iso(START + 61 * H), level: { name: "prior_day_high", price: "106.5" },
    plan: { entry: "106.2", stop: "106.9", target: "104.8", target_level: "prior_day_low", levels_in_the_way: [], reward_to_risk: "2.00", cancel_price: "106.6" }, stars: 3, points: 5, max_points: 7, status: "CLOSED", decision_allowed: false,
    outcome: { result: "CLOSED", reason: "TARGET", at: iso(START + 75 * H), price: "104.8", r_after_costs: "1.95" } }),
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

// What the levels layer drew, against the box, the badge and the price-axis tag gap.
const levels = (page) => page.evaluate(() => {
  const c = document.querySelector("#chart-container");
  const overlay = c.querySelector(".chart-overlay");
  const plot = Number(overlay.querySelector('clipPath[id^="price-pane-clip"] rect')?.getAttribute("width"));
  const group = overlay.querySelector(".signal-levels");
  const box = group && c.querySelector(`.chart-under .practice-box[data-signal-id="${group.dataset.signalId}"] rect`);
  const badge = group && overlay.querySelector(`.practice-badge[data-signal-id="${group.dataset.signalId}"] rect`);
  const right = (node) => { const b = node.getBBox(); return b.x + b.width; };
  return {
    signal: group?.dataset.signalId ?? null,
    groups: overlay.querySelectorAll(".signal-levels").length,
    lines: [...c.querySelectorAll(".chart-under .signal-levels-lines line")].map((n) => n.getAttribute("class").replace("signal-level-line signal-level-", "")),
    labels: [...(group?.querySelectorAll("text.signal-level-label") ?? [])].map((n) => n.firstChild.textContent),
    titles: [...(group?.querySelectorAll("text.signal-level-label title") ?? [])].map((n) => n.textContent),
    anchors: [...(group?.querySelectorAll("text.signal-level-label") ?? [])].map((n) => n.getAttribute("text-anchor")),
    labelRight: Math.max(0, ...[...(group?.querySelectorAll("text.signal-level-label") ?? [])].map(right)),
    ticks: [...(group?.querySelectorAll("text.signal-level-tick-label") ?? [])].map((n) => n.textContent),
    tickRight: Math.max(0, ...[...(group?.querySelectorAll(".signal-level-tick, text.signal-level-tick-label") ?? [])].map(right)),
    boxLeft: box ? Number(box.getAttribute("x")) : null,
    badgeLeft: badge ? Number(badge.getAttribute("x")) : null,
    badges: overlay.querySelectorAll(".practice-badge").length,
    plot,
  };
});
const menu = async (page, control, on) => {
  await page.locator("#practice-menu > summary").click();
  const box = page.locator(`[data-control="${control}"]`);
  if ((await box.isChecked()) !== on) await box.click();
  await page.locator("#practice-menu > summary").click();
};

test("chart: the newest active signal's stored levels — target, in the way, entry, stop — labelled at the left, before its box and badge; 1R/2R ticks left of the axis tags", async () => {
  const { page, errors, writes } = await openDesk();
  try {
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .practice-badge").length === 2 && document.querySelector("#chart-container .signal-levels"));
    const drawn = await levels(page);
    assert.equal(drawn.signal, S1, "the active signal (one signal's levels at a time)");
    assert.equal(drawn.groups, 1);
    assert.deepEqual(drawn.lines, ["target", "stop", "entry", "way"]);
    assert.deepEqual(drawn.labels, [
      "TARGET · last week's high 113 (at signal time) · +2.0R · +1.4% · +12.8 USDT",
      "STOP · beyond the setup's low 110.6 · −1.0R · −0.7% · −8.8 USDT",
      "ENTRY · setup level: prior-day POC 111.4 (at signal time)",
      "in the way · 48h high 112.2 · +1.0R · +0.7% · +5.6 USDT",
    ]);
    assert.ok(drawn.titles.every((title) => /not a forecast$/.test(title)));
    assert.ok(drawn.anchors.every((anchor) => anchor === "start"), "labels left-aligned");
    assert.ok(drawn.labelRight <= Math.min(drawn.boxLeft, drawn.badgeLeft), `labels end before the box and its badge (${JSON.stringify(drawn)})`);
    assert.deepEqual(drawn.ticks, ["1R", "2R"], "only the R ticks up to the target (2.0R)");
    assert.ok(drawn.tickRight <= drawn.plot - 58 + 1, `ticks stay left of the price-axis tags (${drawn.tickRight} of ${drawn.plot})`);
    assert.equal(drawn.badges, 2, "the existing boxes and badges are all still drawn");
    // The closed signal's badge selects it: its levels replace the active one's.
    await page.locator(`#chart-container .practice-badge[data-signal-id="${S2}"]`).click({ force: true });
    await page.waitForFunction((id) => document.querySelector("#chart-container .signal-levels")?.dataset.signalId === id, S2);
    assert.deepEqual((await levels(page)).labels.map((text) => text.split(" · ")[0]), ["TARGET", "STOP", "ENTRY"]);
    // "Show signal levels" off: no levels; the boxes stay exactly as they are.
    await menu(page, "practice-levels", false);
    await page.waitForFunction(() => !document.querySelector("#chart-container .signal-levels, #chart-container .signal-levels-lines"));
    assert.equal((await levels(page)).badges, 2);
    assert.equal(JSON.parse(await page.evaluate(() => localStorage.getItem("spot-research.practice-signals.v1"))).levels, false);
    assert.deepEqual(writes, [], "display only: nothing is written");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

// SYNTHETIC: an active LONG at candle 65, so its box starts about 45% of the way across and leaves
// little room on the left; a prior-week target and a prior-week level in the way (long names with "(at signal time)").
const S3 = "00000000-0000-4000-8000-000000000003";
const NARROW = [item(S3, { setup: "S2", setup_name: "Sweep and reclaim", side: "LONG", candle_close_time: iso(START + 66 * H), created_at: iso(START + 66 * H), level: { name: "prior_day_low", price: "106.4" },
  plan: { entry: "106.5", stop: "105.7", target: "108.1", target_level: "prior_week_high", levels_in_the_way: [{ name: "prior_week_vah", price: "107.3" }], reward_to_risk: "2.00", cancel_price: "105.8" }, stars: 3, points: 5, max_points: 7, status: "TRIGGERED" })];

test("label priority at 1479 px with A+ labels: TARGET, STOP and ENTRY always draw (shortened to fit before the box); the full text stays in the tooltip", async () => {
  const { page, errors, writes } = await openDesk({ width: 1479, items: NARROW, display: { scaleIndicators: false, labels: "Large" } });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container .signal-levels") && document.querySelector("#chart-container").dataset.labelSize === "large");
    const drawn = await levels(page);
    const byRole = (role) => drawn.labels.find((text) => text.startsWith(role));
    assert.equal(drawn.signal, S3);
    for (const role of ["TARGET", "STOP", "ENTRY"]) assert.ok(byRole(role), `${role} label drawn (${JSON.stringify(drawn.labels)})`);
    assert.match(byRole("TARGET"), /^TARGET .*108\.1.*\+2\.0R/, "shortened, but still the price and R");
    const full = drawn.titles.find((title) => title.startsWith("TARGET · last week's high 108.1 (at signal time) · +2.0R · +1.5%"));
    assert.ok(full, `full text in the tooltip (${JSON.stringify(drawn.titles)})`);
    assert.notEqual(byRole("TARGET"), full.split(" — ")[0], "the full label does not fit here: it is shortened, not skipped");
    assert.ok(drawn.labelRight <= Math.min(drawn.boxLeft, drawn.badgeLeft), `labels end before the box and its badge (${JSON.stringify(drawn)})`);
    assert.deepEqual(drawn.lines, ["target", "stop", "entry", "way"], "every line still draws");
    assert.deepEqual(writes, []);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("menu: one new checkbox 'Show signal levels', on by default, after the existing items; nothing drawn while the boxes are off", async () => {
  const { page, errors } = await openDesk({ storage: null });
  try {
    await page.locator("#practice-menu > summary").click();
    const rows = await page.$$eval("#practice-menu-panel .ps-menu-row", (nodes) => nodes.map((n) => n.textContent.trim().replace(/\s+/g, " ")));
    assert.deepEqual(rows.slice(0, 4), ["Show practice signals on the chart", "Show active signals", "Show closed signals (faded)", "Show signal levels"]);
    assert.equal(await page.locator('[data-control="practice-levels"]').isChecked(), true);
    await page.locator("#practice-menu > summary").click();
    await page.waitForTimeout(500);
    assert.equal(await page.locator("#chart-container .signal-levels, #chart-container .practice-badge").count(), 0, "boxes OFF by default: no levels either");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("card: 'Levels in this signal' table, footnote and why-this-target; leverage and maintenance update margin and liquidation live; red warning when liquidation comes before the stop", async () => {
  const { page, errors, writes } = await openDesk();
  try {
    await page.click("#of-tab-practice");
    await page.click(`.ps-card[data-signal-id="${S1}"]`);
    await page.waitForSelector(".ps-levels table");
    const rows = await page.$$eval(".ps-levels tbody tr", (trs) => trs.map((tr) => [...tr.children].map((td) => td.textContent)));
    assert.deepEqual(rows, [
      ["Target", "last week's high", "113", "+2.0R", "+1.4%", "+12.8"],
      ["In the way", "48h high", "112.2", "+1.0R", "+0.7%", "+5.6"],
      ["Entry", "setup level: prior-day POC", "111.4", "0", "—", "—"],
      ["Stop", "beyond the setup's low", "110.6", "−1.0R", "−0.7%", "−8.8"],
    ]);
    assert.deepEqual(await page.$$eval(".ps-levels thead th", (n) => n.map((th) => th.textContent)), ["Level", "Source", "Price", "R", "Move", "USDT*"]);
    const text = await page.textContent(".ps-levels");
    assert.match(text, /\* profit if price reaches the level, after costs \(0\.16% round trip; 0\.20% altcoins, per v1\); funding not included\. Leverage changes the margin, not the profit\./);
    assert.match(text, /Why this target: the nearest level giving at least 1\.5R; nearer levels are 'in the way'\. Profit if reached is not a forecast\./);
    const sizing = () => page.textContent(".ps-levels-sizing");
    assert.match(await sizing(), /risk 10\.00 USDT · position 1000\.00 USDT · margin 1000\.00 USDT \(1× isolated\) · capped at account × leverage · liquidation: enter the maintenance-margin rate/);
    await page.selectOption('[data-control="practice-leverage"]', "3");
    await page.waitForFunction(() => /position 1392\.50 USDT · margin 464\.16 USDT \(3× isolated\)/.test(document.querySelector(".ps-levels-sizing")?.textContent ?? ""));
    await page.fill('[data-control="practice-maintenance"]', "0.4");
    await page.press('[data-control="practice-maintenance"]', "Tab");
    await page.waitForFunction(() => /liquidation ≈ 74\.71\d+ ✓ beyond the stop/.test(document.querySelector(".ps-levels-sizing")?.textContent ?? ""));
    assert.deepEqual(await page.$$eval(".ps-levels tbody tr td:last-child", (n) => n.map((td) => td.textContent)), ["+17.8", "+7.8", "—", "−12.2"], "uncapped at 3×: the profit follows the risk");
    // SYNTHETIC extreme rate: liquidation now comes before the stop.
    await page.fill('[data-control="practice-maintenance"]', "33");
    await page.press('[data-control="practice-maintenance"]', "Tab");
    await page.waitForSelector('.ps-levels-sizing[data-state="liquidation-before-stop"].ps-error');
    assert.match(await sizing(), /comes BEFORE the stop: lower the leverage/);
    const saved = JSON.parse(await page.evaluate(() => localStorage.getItem("spot-research.practice-signals.v1")));
    assert.deepEqual([saved.leverage, saved.maintenance], ["3", "33"]);
    // The existing sizing box is unchanged (the API's numbers, as served).
    assert.match(await page.textContent(".ps-sizing"), /1222\.49 USDT/);
    assert.deepEqual(writes, []);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("3 panels at 1570 px: no levels (no price chart), the panels unchanged", async () => {
  const { page, errors } = await openDesk({ layout: "panels" });
  try {
    await page.waitForTimeout(1500);
    assert.equal(await page.locator(".signal-levels, .signal-levels-lines, .practice-badge").count(), 0);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});
