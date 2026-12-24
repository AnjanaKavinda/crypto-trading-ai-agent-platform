// #516 chart views in the browser (owner-answer:chart-views-close-reasons-design): Clean / Standard / Full / Custom,
// presets set the existing toggles, a hand change switches to Custom (remembered), short key-level tags, axis tags per view,
// the overlap rule and event ticks. Every API response and candle below is SYNTHETIC (not market data, not real levels). No network.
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

async function openDesk({ width = 1570, layout = "single", practice = null, show = null, mark = false, market = "futures", due = false, candles = N, display = null, preferences = null, slope = 0.1, levels = "current" } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  let futuresReads = 0;
  const levelReads = [];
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
    if (url.pathname === "/api/research/practice-signals/levels") {
      levelReads.push(url.search);
      if (levels === "not-served") return json({ code: "LOCAL_HOST_REQUIRED", detail: "SYNTHETIC: unknown route" }, 421);
      return json(keyBody(levels));
    }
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
  return { page, errors, writes, reads: () => futuresReads, levelReads };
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


// SYNTHETIC #790 body: levels around the candles on screen (≈120–130); the prior-week low (105) far below.
const DAY = 24 * H;
// "Today" is the UTC day of the last SYNTHETIC candle (the fixture runs past the real clock).
const TODAY = Math.floor((START + (N - 1) * H) / DAY) * DAY;
const both = ["LONG", "SHORT"];
const all = ["S1", "S2", "S3"].map((setup) => ({ setup, sides: both }));
const usedBy = (name) => ({ trigger: name.startsWith("prior_day") ? [{ setup: "S1", sides: both }, { setup: "S3", sides: both }] : name.startsWith("hours48") ? [{ setup: "S2", sides: [name.endsWith("high") ? "SHORT" : "LONG"] }] : [],
  second_level: name.startsWith("prior_week") ? all : [], target: all });
const PRICES = { prior_day_high: "128.5", prior_day_low: "121.2", prior_day_poc: "125.05", prior_day_vah: "127", prior_day_val: "122.4", hours48_high: "129.3", hours48_low: "120.6",
  prior_week_high: "131.75", prior_week_low: "105", prior_week_poc: "118.2", prior_week_vah: "124" };
function keyBody(mode) {
  const level = (name, price) => ({ name, group: name.replace(/_(high|low|poc|vah|val)$/, ""), label: `SYNTHETIC ${name}`, calculation: `SYNTHETIC calculation of ${name}.`,
    period: { start: iso(TODAY - DAY), end: iso(TODAY) }, price, used_by: usedBy(name), inputs_sha256: "0".repeat(64) });
  const current = mode === "current" || mode === "close";
  // SYNTHETIC "close": the prior-week high just under the prior-day high.
  const prices = mode === "close" ? { ...PRICES, prior_week_high: "128.3" } : PRICES;
  return { notice: NOTICE, authority: AUTHORITY, label: "Key levels (signal engine)", note: "SYNTHETIC note.", rules_version: "practice-signals-v1", as_of: iso(TODAY + 3 * H),
    items: [{ coin: "BTCUSDT", status: current ? "CURRENT" : "UNAVAILABLE", reason: current ? null : "STALE: SYNTHETIC computed before the current UTC day",
      levels: current ? Object.entries(prices).map(([name, price]) => level(name, price)) : [],
      left_out: current ? [{ ...level("prior_week_val"), reason: "MISSING_DATA: SYNTHETIC week gap" }] : [],
      today_forming: current ? { label: "still forming", used_by_signals: false, status: "FORMING", reason: null, as_of: iso(TODAY + 3 * H),
        levels: [["today_high", "126.9"], ["today_low", "123.3"], ["today_poc", "124.4"]].map(([name, price]) => ({ name, group: "today_forming", label: `SYNTHETIC ${name}`, calculation: "SYNTHETIC today.", period: { start: iso(TODAY), end: iso(TODAY + 3 * H) }, price })) }
        : { status: "UNAVAILABLE", reason: "STALE: SYNTHETIC", levels: [] } }] };
}
const PRO = (visible) => ({ mode: "pro", visible, volume: false, signals: false });
const drawnLevels = (page) => page.evaluate(() => {
  const svg = document.querySelector("#chart-container .chart-overlay");
  const plot = Number(svg.querySelector('clipPath[id^="price-pane-clip"] rect').getAttribute("width"));
  const right = (n) => { const b = n.getBBox(); return b.x + b.width; };
  return {
    plot,
    lines: [...svg.querySelectorAll(".smc-overlay line.hint-line.key-level")].map((n) => [n.getAttribute("class").replace("hint-line key-level ", ""), Number(n.getAttribute("x1"))]),
    labels: [...svg.querySelectorAll(".smc-overlay text.hint-label.key-level")].map((n) => n.textContent),
    maxRight: Math.max(0, ...[...svg.querySelectorAll(".smc-overlay text.hint-label.key-level")].map(right)),
    titles: [...svg.querySelectorAll(".smc-overlay .hint-hit.key-level")].map((n) => n.dataset.tip),
    legend: [...document.querySelectorAll("#chart-container .legend-study")].map((n) => n.textContent).find((t) => /Key levels/.test(t)) ?? null,
    menu: document.querySelector("#key-levels-menu")?.hidden === false ? document.querySelector("#key-levels-menu > summary").textContent : null,
  };
});

const viewState = (page) => page.evaluate(() => ({
  pressed: [...document.querySelectorAll("#chart-view-switch button")].filter((b) => b.getAttribute("aria-pressed") === "true").map((b) => b.textContent),
  customEnabled: !document.querySelector('[data-control="chart-view-custom"]')?.disabled,
  stored: JSON.parse(localStorage.getItem("spot-research.chart-view.v1") ?? "null"),
  preferences: JSON.parse(localStorage.getItem("spot-research.desk-preferences.v1") ?? "null"),
  keyLevels: JSON.parse(localStorage.getItem("spot-research.key-levels.v1") ?? "null"),
  practice: JSON.parse(localStorage.getItem("spot-research.practice-signals.v1") ?? "null"),
  markers: localStorage.getItem("spot-research.event-markers.v1"),
}));
const keyLabels = (page) => page.evaluate(() => [...document.querySelectorAll("#chart-container .smc-overlay text.hint-label.key-level")]
  .map((n) => ({ text: n.childNodes[0]?.textContent ?? n.textContent, short: n.classList.contains("is-short-tag"), full: n.dataset.full ?? null, tip: n.dataset.tip ?? null })));
const waitView = (page, view) => page.waitForFunction((want) => document.querySelector(`[data-control="chart-view-${want.toLowerCase()}"]`)?.getAttribute("aria-pressed") === "true", view);
// SYNTHETIC "today": EMA 20 and key levels on (Pro), boxes off.
const TODAY_PREFS = PRO(["ema-20", "key-levels"]);

test("chart view: default Full changes nothing (today's chart: long key-level labels, axis tags as today); its set is remembered", async () => {
  const { page, errors, writes } = await openDesk({ preferences: TODAY_PREFS });
  try {
    await page.waitForSelector("#chart-view-switch");
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .smc-overlay text.hint-label.key-level").length > 0);
    const state = await viewState(page);
    assert.deepEqual(state.pressed, ["Full"]);
    assert.equal(state.customEnabled, false, "no Custom set yet");
    assert.deepEqual(await page.$$eval("#chart-view-switch button", (b) => b.map((n) => n.textContent)), ["Clean", "Standard", "Full", "Custom"]);
    assert.deepEqual(state.preferences.visible, ["ema-20", "key-levels"], "toggles untouched");
    assert.equal(state.keyLevels, null, "key-level settings untouched");
    assert.deepEqual(state.stored.full.visible, ["ema-20", "key-levels"]);
    assert.equal(state.stored.view, "Full");
    const labels = await keyLabels(page);
    assert.ok(labels.length > 3);
    assert.ok(labels.every((l) => !l.short && l.full === null && /^(PD|PW|48H|T) ?\S* (prior-day|prior-week|48-hour|today) /.test(l.text)), JSON.stringify(labels));
    const model = await page.evaluate(() => document.querySelector("#chart-container").chartModel.overlays.map((o) => [o.className, o.axisTitle]));
    assert.ok(model.some(([, title]) => title), "the EMA keeps its axis tag");
    assert.equal(await page.locator("#chart-container .event-markers.is-ticks").count(), 0);
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});

test("chart view: Clean and Standard set the existing toggles; short key-level tags with the full text on hover; right-axis tags per view", async () => {
  const { page, errors, writes } = await openDesk({ preferences: TODAY_PREFS, mark: true });
  try {
    await page.waitForSelector("#chart-view-switch");
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .smc-overlay text.hint-label.key-level").length > 0);
    await page.click('[data-control="chart-view-clean"]');
    await waitView(page, "Clean");
    await page.waitForFunction(() => [...document.querySelectorAll("#chart-container .smc-overlay text.hint-label.key-level")].length === 4);
    let state = await viewState(page);
    assert.deepEqual([state.preferences.visible, state.preferences.beginnerVisible, state.preferences.volume], [["key-levels"], [], false]);
    assert.deepEqual(state.keyLevels, { preset: "Custom", custom: ["prior_day_high", "prior_day_low", "prior_week_high", "prior_week_low"] });
    assert.deepEqual([state.practice.boxes, state.practice.levels, state.practice.profile], [true, true, false]);
    assert.notEqual(state.markers, "off");
    let labels = await keyLabels(page);
    assert.deepEqual(labels.map((l) => l.text.split(" ")[0]).sort(), ["PDH", "PDL", "PWH", "PWL"]);
    const pdh = labels.find((l) => l.text.startsWith("PDH"));
    assert.ok(pdh.short);
    assert.match(pdh.text, /^PDH 128\.50?$/);
    assert.match(pdh.full, /^PDH prior-day high 128\.50? · trigger · target$/);
    assert.match(pdh.tip, /^PDH — SYNTHETIC prior_day_high 128\.5 \(trigger · target\)\nSYNTHETIC calculation of prior_day_high\.\nUTC period: /, "the line's full text on hover");
    // Clean: price only on the right axis (the Mark line keeps no tag).
    let model = await page.evaluate(() => { const m = document.querySelector("#chart-container").chartModel; return { overlays: m.overlays.map((o) => [o.className, o.axisTitle]), lines: m.priceLines.map((l) => l.axisLabel) }; });
    assert.ok(model.overlays.length > 0 && model.overlays.every(([, title]) => title === null), JSON.stringify(model));

    await page.click('[data-control="chart-view-standard"]');
    await waitView(page, "Standard");
    await page.waitForFunction(() => document.querySelector("#chart-container").chartModel.overlays.some((o) => o.className.includes("vwap")));
    state = await viewState(page);
    assert.deepEqual([...state.preferences.visible].sort(), ["key-levels", "volume-profile", "vwap"]);
    assert.equal(state.keyLevels.preset, "All");
    await page.waitForFunction(() => [...document.querySelectorAll("#chart-container .smc-overlay text.hint-label.key-level")].length > 4);
    labels = await keyLabels(page);
    assert.ok(labels.every((l) => l.short && l.tip && l.full), JSON.stringify(labels));
    model = await page.evaluate(() => { const m = document.querySelector("#chart-container").chartModel; return { overlays: m.overlays.map((o) => [o.className, o.axisTitle]), lines: m.priceLines.map((l) => [l.title, l.axisLabel]) }; });
    // Standard: price and VWAP on the right axis; the profile's POC / VAH / VAL lines keep no axis label.
    for (const [className, title] of model.overlays) assert.equal(Boolean(title), className.includes("vwap"), `${className}: ${title}`);
    assert.ok(model.lines.length > 0 && model.lines.every(([, axis]) => axis === false), JSON.stringify(model.lines));
    // The volume profile sits in its own strip in the right margin: the newest candle ends left of it.
    await page.waitForFunction(() => {
      const c = document.querySelector("#chart-container");
      const strip = Number(c.querySelector(".volume-profile-overlay")?.dataset.stripLeft);
      const x = c.indexToX?.(c.chartModel.bars.length - 1);
      return Number.isFinite(strip) && Number.isFinite(x) && x < strip;
    });
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});

test("chart view: a toggle changed by hand switches to Custom; Custom and the chosen view are remembered after a reload; Full restores today's chart exactly", async () => {
  const { page, errors, writes } = await openDesk({ preferences: TODAY_PREFS });
  try {
    await page.waitForSelector("#chart-view-switch");
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .smc-overlay text.hint-label.key-level").length > 0);
    await page.click('[data-control="chart-view-clean"]');
    await waitView(page, "Clean");
    // By hand: Key levels → All.
    await page.click("#key-levels-menu > summary");
    await page.check('[data-control="key-levels-all"]');
    await waitView(page, "Custom");
    let state = await viewState(page);
    assert.equal(state.customEnabled, true);
    assert.equal(state.stored.view, "Custom");
    assert.equal(state.stored.custom.keyPreset, "All");
    assert.deepEqual(state.stored.custom.visible, ["key-levels"]);
    // By hand: the Event markers button, from Custom: still Custom, the set follows.
    await page.click("#event-markers-toggle");
    await page.waitForFunction(() => JSON.parse(localStorage.getItem("spot-research.chart-view.v1")).custom.markers === false);
    await page.reload();
    await waitView(page, "Custom");
    state = await viewState(page);
    assert.deepEqual([state.stored.custom.keyPreset, state.stored.custom.markers], ["All", false]);
    // Full: today's toggles back, drawn as today.
    await page.click('[data-control="chart-view-full"]');
    await waitView(page, "Full");
    state = await viewState(page);
    assert.deepEqual(state.preferences.visible, ["ema-20", "key-levels"]);
    assert.equal(state.keyLevels.preset, "All");
    assert.equal(state.practice.boxes, false);
    assert.equal(state.markers, "on");
    await page.waitForFunction(() => document.querySelector("#chart-container").chartModel.overlays.some((o) => o.className.includes("ema-20") && o.axisTitle));
    assert.ok((await keyLabels(page)).every((l) => !l.short));
    // Custom is still there to go back to.
    await page.click('[data-control="chart-view-custom"]');
    await waitView(page, "Custom");
    assert.equal((await viewState(page)).markers, "off");
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});

test("overlap rule: a colliding lower-priority label hides until hover; signal ENTRY/STOP/TARGET never hide; shown labels of different priority never overlap", async () => {
  const { page, errors, writes } = await openDesk({ preferences: PRO(["key-levels", "auto-fib", "wyckoff"]), practice: { boxes: true, levels: true, profile: true } });
  try {
    await page.waitForSelector("#chart-container .signal-level-label");
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .smc-overlay text.hint-label.key-level").length > 0);
    await page.waitForTimeout(500);
    const out = await page.evaluate(() => {
      const svg = document.querySelector("#chart-container .chart-overlay");
      const groups = [[0, "text.signal-level-label"], [1, ".smc-overlay text.hint-label.key-level"], [2, ".signal-profile-labels text"],
        [3, ".smc-overlay text.hint-label.auto-fib-level, .smc-overlay text.hint-label.auto-fib-zone"], [4, ".smc-overlay g.wyckoff-tag, .smc-overlay text.smc-label, .smc-overlay text.hint-label.wyckoff-range, .smc-overlay text.hint-label.wyckoff-phase"]];
      const all = groups.flatMap(([priority, selector]) => [...svg.querySelectorAll(selector)].map((node) => ({ priority, node, box: node.getBBox() })));
      const hit = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
      const shown = all.filter((item) => !item.node.classList.contains("label-yielded") && item.box.width > 0);
      let overlaps = 0;
      for (const a of shown) for (const b of shown) if (a.priority < b.priority && hit(a.box, b.box)) overlaps += 1;
      const yielded = all.filter((item) => item.node.classList.contains("label-yielded"));
      return { count: svg.dataset.labelsYielded, yielded: yielded.map((item) => item.priority), signalYielded: all.filter((item) => item.priority === 0 && item.node.classList.contains("label-yielded")).length,
        signalLabels: all.filter((item) => item.priority === 0).length, overlaps,
        coveredBy: yielded.map((y) => all.filter((o) => o.priority < y.priority && !o.node.classList.contains("label-yielded") && hit(o.box, y.box)).length) };
    });
    assert.ok(out.signalLabels >= 3, JSON.stringify(out));
    assert.equal(out.signalYielded, 0, "ENTRY/STOP/TARGET never hide");
    assert.equal(out.overlaps, 0, "shown labels of different priority never overlap");
    assert.equal(out.yielded.length, Number(out.count), JSON.stringify(out));
    assert.ok(out.coveredBy.every((n) => n > 0), "each hidden label collides with a higher-priority one");
    // The rule itself on SYNTHETIC colliding labels (on the chart overlay, so the chart's styles apply).
    const made = await page.evaluate(async () => {
      const { yieldOverlappingLabels } = await import("/src/chart-views.mjs");
      const NS = "http://www.w3.org/2000/svg";
      const svg = document.createElementNS(NS, "svg");
      svg.setAttribute("class", "chart-overlay");
      svg.setAttribute("id", "test-overlap");
      svg.setAttribute("width", "600");
      svg.setAttribute("height", "300");
      svg.setAttribute("style", "position: fixed; left: 0; top: 0; z-index: 9999");
      document.querySelector("#chart-container").append(svg);
      const text = (parent, cls, x, y, words) => { const n = document.createElementNS(NS, "text"); n.setAttribute("class", cls); n.setAttribute("x", x); n.setAttribute("y", y); n.textContent = words; parent.append(n); return n; };
      const smc = document.createElementNS(NS, "g"); smc.setAttribute("class", "smc-overlay"); svg.append(smc);
      const prof = document.createElementNS(NS, "g"); prof.setAttribute("class", "signal-profile-labels"); svg.append(prof);
      const entry = text(svg, "signal-level-label", 100, 100, "ENTRY 129.4");
      const key = text(smc, "hint-label key-level", 105, 102, "PDH 128.50");
      const profile = text(prof, "signal-profile-label", 300, 50, "POC (signal profile) 125.0");
      const fib = text(smc, "hint-label auto-fib-level", 305, 52, "61.8% 124.9");
      const apart = text(smc, "hint-label auto-fib-level", 450, 250, "38.2% 121.0");
      const count = yieldOverlappingLabels(svg);
      return { count, yielded: [entry, key, profile, fib, apart].map((n) => n.classList.contains("label-yielded")), opacity: getComputedStyle(key).opacity };
    });
    assert.deepEqual(made, { count: 2, yielded: [false, true, false, true, false], opacity: "0" }, "key level under ENTRY and Fib under the profile hide; the rest stay");
    await page.hover("#test-overlap .key-level", { force: true });
    await page.waitForFunction(() => getComputedStyle(document.querySelector("#test-overlap .key-level")).opacity === "1");
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});

test("event markers in Clean / Standard: a small tick at the bottom, the full-height line on hover (SYNTHETIC markers)", async () => {
  const { page, errors } = await openDesk({ preferences: TODAY_PREFS });
  try {
    await page.waitForSelector("#chart-view-switch");
    const out = await page.evaluate(async () => {
      const { drawEventMarkers } = await import("/src/events-panel.mjs");
      const NS = "http://www.w3.org/2000/svg";
      const svgNode = (name, attrs) => { const n = document.createElementNS(NS, name); for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v)); return n; };
      const result = {};
      for (const ticks of [false, true]) {
        const svg = svgNode("svg", { class: "chart-overlay", width: 600, height: 300, id: `test-markers-${ticks}` });
        document.querySelector("#chart-container").append(svg);
        const markers = [{ id: "e1", kind: "calendar", time: "2026-12-01T00:00:00Z", tag: "CPI", lines: ["SYNTHETIC CPI", "SYNTHETIC line"] }];
        drawEventMarkers(svg, markers, { svgNode, clipUrl: "none", xOfTime: () => 200, width: 600, height: 300, tipHost: document.querySelector("#chart-container"), ticks });
        result[ticks ? "ticks" : "today"] = { tagText: svg.querySelector(".event-tag text")?.textContent ?? null, tick: svg.querySelectorAll(".event-tick").length,
          lineOpacity: getComputedStyle(svg.querySelector(".event-line")).opacity, note: svg.querySelectorAll(".event-markers-note").length };
      }
      return result;
    });
    assert.deepEqual(out.today, { tagText: "CPI", tick: 0, lineOpacity: "1", note: 1 }, "Full: as today");
    assert.deepEqual(out.ticks, { tagText: null, tick: 1, lineOpacity: "0", note: 0 });
    await page.hover("#test-markers-true .event-tag", { force: true });
    await page.waitForFunction(() => getComputedStyle(document.querySelector("#test-markers-true .event-line")).opacity === "1");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("footprint style: a first load saves the full toggle set as Full (not the footprint's trimmed list); Clean stays Clean", async () => {
  // SYNTHETIC: Key levels are not drawn on a footprint, but they are still one of the toggles.
  const { page, errors, writes } = await openDesk({ preferences: { ...TODAY_PREFS, chartStyle: "footprint" } });
  try {
    await page.waitForSelector("#chart-view-switch");
    await page.waitForFunction(() => JSON.parse(localStorage.getItem("spot-research.chart-view.v1") ?? "null")?.full);
    let state = await viewState(page);
    assert.deepEqual(state.stored.full.visible, ["ema-20", "key-levels"], "the full set, not the trimmed one");
    assert.deepEqual(state.pressed, ["Full"]);
    await page.click('[data-control="chart-view-clean"]');
    await waitView(page, "Clean");
    // Redraws in footprint style (a new click on the same view, the Event markers redraw) keep Clean.
    await page.evaluate(() => window.dispatchEvent(new Event("resize")));
    await page.waitForTimeout(1500);
    state = await viewState(page);
    assert.deepEqual(state.pressed, ["Clean"]);
    assert.equal(state.stored.view, "Clean");
    assert.deepEqual(state.preferences.visible, ["key-levels"]);
    assert.equal(state.preferences.chartStyle, "footprint", "the chart style is not a view toggle");
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});

// ---- #516 chart hover text: one tip box ----
const tipState = (page) => page.evaluate(() => {
  const tip = document.querySelector("#chart-container .event-tip");
  if (!tip || tip.hidden) return null;
  const c = document.querySelector("#chart-container .chart-stage").getBoundingClientRect();
  const b = tip.getBoundingClientRect();
  return { text: tip.innerText, lines: tip.children.length, inside: b.left >= c.left && b.right <= c.right && b.top >= c.top && b.bottom <= c.bottom, wraps: tip.scrollWidth <= tip.clientWidth, pointer: getComputedStyle(tip).pointerEvents };
});
const waitTip = (page, shown = true) => page.waitForFunction((want) => { const tip = document.querySelector("#chart-container .event-tip"); return Boolean(tip && !tip.hidden) === want; }, shown);
const LEVEL = (name) => `#chart-container .key-level-${name}`;
// The middle (or the right end) of an overlay item, in page pixels.
const pointOf = (page, selector, end = false) => page.locator(selector).first().evaluate((n, e) => { const b = n.getBoundingClientRect(); return [n.localName === "line" ? b.right - 200 : e ? b.right - 3 : b.left + b.width / 4, b.top + b.height / 2]; }, end);

test("chart hover: a level's line and tag open the same full text in our box, inside the chart; it hides on leave, works on focus, and no browser tooltip is left", async () => {
  const { page, errors, writes } = await openDesk({ preferences: TODAY_PREFS });
  try {
    await page.waitForFunction(() => document.querySelectorAll("#chart-container text.key-level").length > 0);
    for (const view of ["clean", "standard", "full"]) {
      await page.click(`[data-control="chart-view-${view}"]`);
      await waitView(page, view);
      await page.waitForSelector(LEVEL("prior_day.key-level-high"), { state: "attached" });
      await page.mouse.move(...await pointOf(page, `${LEVEL("prior_day.key-level-high")}.hint-hit`));
      await waitTip(page);
      const line = await tipState(page);
      assert.match(line.text, /^PDH — SYNTHETIC prior_day_high 128\.5 \(trigger · target\)\nSYNTHETIC calculation/, view);
      assert.ok(line.lines >= 4 && line.inside && line.wraps && line.pointer === "none", `${view} ${JSON.stringify(line)}`);
      await page.mouse.move(5, 5);
      await waitTip(page, false);
      await page.mouse.move(...await pointOf(page, `#chart-container text.key-level-prior_day.key-level-high`, true));
      await waitTip(page);
      const tag = await tipState(page);
      assert.equal(tag.text, line.text, `${view}: the same text`);
      assert.ok(tag.inside, `${view}: near the right edge`);
      await page.mouse.move(5, 5);
      await waitTip(page, false);
    }
    assert.equal(await page.locator("#chart-container .hint-hit title, #chart-container text.key-level title").count(), 0, "no second tooltip");
    const line = page.locator(`${LEVEL("prior_day.key-level-low")}.hint-hit`);
    assert.match(await line.getAttribute("aria-label"), /^PDL — /);
    // Keyboard: focus opens it, blur closes it.
    await page.keyboard.press("Tab");
    await line.focus();
    await waitTip(page);
    assert.match((await tipState(page)).text, /^PDL — /);
    await line.blur();
    await waitTip(page, false);
    // The box never takes the mouse: a drag starts under it and hides it.
    await page.mouse.move(...await pointOf(page, `${LEVEL("prior_day.key-level-high")}.hint-hit`));
    await waitTip(page);
    await page.mouse.down();
    await waitTip(page, false);
    await page.mouse.up();
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});

test("chart hover: two very close levels keep both names, one above and one below its line", async () => {
  const { page, errors } = await openDesk({ preferences: TODAY_PREFS, levels: "close" });
  try {
    await page.waitForFunction(() => document.querySelectorAll("#chart-container text.key-level").length > 0);
    await page.click('[data-control="chart-view-clean"]');
    await waitView(page, "Clean");
    await page.waitForFunction(() => document.querySelectorAll("#chart-container text.key-level.is-short-tag").length >= 3);
    const at = await page.evaluate(() => Object.fromEntries(["day", "week"].map((g) => {
      const get = (s) => document.querySelector(`#chart-container ${s}.key-level-prior_${g}.key-level-high`);
      return [g, { name: get("text")?.childNodes[0].textContent, y: Number(get("text")?.getAttribute("y")), line: Number(get(".hint-hit").getAttribute("y1")) }];
    })));
    assert.match(at.day.name, /^PDH 128\.5/);
    assert.match(at.week.name, /^PWH 128\.3/);
    assert.ok(at.week.line - at.day.line < 11, "SYNTHETIC levels closer than one label");
    assert.ok(at.day.y < at.day.line && at.week.y > at.week.line && at.week.y - at.day.y >= 11, JSON.stringify(at));
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("chart hover: the status text never covers a practice badge near the top; badge and ENTRY / STOP / TARGET tips; the badge still opens its signal", async () => {
  const { page, errors, writes } = await openDesk({ width: 1480, practice: { boxes: true, levels: true, profile: false }, preferences: PRO(["ema-20", "ema-50", "bollinger-bands-20", "vwap", "key-levels", "volume-profile"]) });
  try {
    await page.waitForSelector("#chart-container .practice-badge");
    const layout = () => page.evaluate(() => {
      const c = document.querySelector("#chart-container");
      const badge = c.querySelector(".practice-badge rect").getBoundingClientRect();
      const texts = [...c.querySelectorAll(".html-legend > :not(.legend-body), .legend-body > *")].map((n) => n.getBoundingClientRect()).filter((r) => r.width);
      const zone = c.querySelector(".practice-box-target-zone").getBoundingClientRect();
      const covers = (b) => texts.some((t) => t.left < b.right && b.left < t.right && t.top < b.bottom && b.top < t.bottom);
      const old = Math.max(c.querySelector(".chart-overlay").getBoundingClientRect().top + 2, zone.top - 22);
      return { covered: covers(badge), wouldBe: covers({ left: badge.left, right: badge.right, top: old, bottom: old + 18 }) };
    });
    await page.waitForFunction(() => document.querySelector("#chart-container .legend-body > *"));
    await page.waitForTimeout(300);
    assert.deepEqual(await layout(), { covered: false, wouldBe: true });
    await page.mouse.move(...await pointOf(page, "#chart-container .practice-badge"));
    await waitTip(page);
    assert.match((await tipState(page)).text, /entry 129\.4 · stop 126\.4 · target 140/);
    for (const role of ["target", "entry", "stop"]) {
      await page.mouse.move(5, 5);
      await waitTip(page, false);
      await page.mouse.move(...await pointOf(page, `#chart-container text.signal-level-label.signal-level-${role}`));
      await waitTip(page);
      const tip = await tipState(page);
      assert.ok(tip.text.startsWith(role.toUpperCase()) && /not a forecast$/.test(tip.text) && tip.inside && tip.wraps, JSON.stringify(tip));
    }
    await page.mouse.move(5, 5);
    await page.click("#chart-container .practice-badge");
    await page.waitForSelector(".ps-detail .ps-title");
    assert.deepEqual(errors, []);
    assert.deepEqual(writes, []);
  } finally {
    await page.close();
  }
});
