// #516 Key levels (signal engine) overlay in the browser (owner-answer:key-levels-design):
// lines and labels from the #790 endpoint only, the "Key levels: All" control in the title row,
// presets and Custom (remembered), hover details, fail-closed states, the price-axis rule.
// Every API response and candle below is SYNTHETIC (not market data, not real levels). No network.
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
  const current = mode === "current";
  return { notice: NOTICE, authority: AUTHORITY, label: "Key levels (signal engine)", note: "SYNTHETIC note.", rules_version: "practice-signals-v1", as_of: iso(TODAY + 3 * H),
    items: [{ coin: "BTCUSDT", status: current ? "CURRENT" : "UNAVAILABLE", reason: current ? null : "STALE: SYNTHETIC computed before the current UTC day",
      levels: current ? Object.entries(PRICES).map(([name, price]) => level(name, price)) : [],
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
    titles: [...svg.querySelectorAll(".smc-overlay .hint-hit.key-level title")].map((n) => n.textContent),
    legend: [...document.querySelectorAll("#chart-container .legend-study")].map((n) => n.textContent).find((t) => /Key levels/.test(t)) ?? null,
    menu: document.querySelector("#key-levels-menu")?.hidden === false ? document.querySelector("#key-levels-menu > summary").textContent : null,
  };
});

test("off until turned on; on: All, every served level drawn as served with prior-day / prior-week labels and roles, today forming from today's start, labels left of the axis tags", async () => {
  const { page, errors, writes, levelReads } = await openDesk({ preferences: PRO([]) });
  try {
    await waitShowing(page, "Showing candles 201–300 of 300");
    assert.equal(await page.locator("#key-levels-menu").isHidden(), true, "no control while the row is off");
    assert.deepEqual(levelReads, [], "nothing read while off");
    await page.locator("#indicators-button").click();
    await page.locator('[data-control="toggle-study-key-levels"]').click();
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .smc-overlay line.hint-line.key-level").length === 14);
    const drawn = await drawnLevels(page);
    assert.equal(drawn.menu, "Key levels: All");
    assert.ok(levelReads.every((query) => query === "?coin=BTCUSDT"), levelReads.join(","));
    assert.ok(drawn.labels.some((text) => text === "PDH prior-day high 128.50 · trigger · target"), drawn.labels.join(" | "));
    assert.ok(drawn.labels.every((text) => /prior-day|prior-week|48-hour|today forming/.test(text)));
    assert.ok(drawn.lines.some(([cls]) => cls === "key-level-prior_week key-level-low"), "the far prior-week low line is drawn (it runs off the pane by default)");
    const today = drawn.lines.filter(([cls]) => cls.includes("key-level-today"));
    const others = drawn.lines.filter(([cls]) => !cls.includes("key-level-today"));
    assert.equal(today.length, 3);
    assert.ok(today.every(([, x]) => x > 0 && x > Math.min(...others.map(([, ox]) => ox))), `today's levels start at today's UTC start, inside the plot (${JSON.stringify(today)})`);
    assert.ok(drawn.maxRight <= drawn.plot - 58 + 1, `labels left of the price-axis tags (${drawn.maxRight} of ${drawn.plot})`);
    assert.match(drawn.legend, /Key levels \(signal engine\)All · signal engine, as of .* UTC · left out — PW VAL: MISSING_DATA: SYNTHETIC week gap/);
    assert.match(drawn.titles.find((t) => t.startsWith("PDL")), /SYNTHETIC calculation of prior_day_low\.\nUTC period: .* UTC to .* UTC\nTrigger for S1, S3; target for S1, S2, S3\./);
    // The price axis: the far level counts only with "+ indicators".
    assert.equal(await paneY(page, 105), null);
    await page.click('[data-control="chart-scale-indicators"]');
    await page.waitForFunction(() => { const c = document.querySelector("#chart-container"); const y = c.priceToY?.(105); const h = Number(c.querySelector('.chart-overlay clipPath[id^="price-pane-clip"] rect')?.getAttribute("height")); return Number.isFinite(y) && y >= 0 && y <= h; });
    assert.deepEqual(writes, []);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("Key levels control: Prior week only, Trigger levels only, Custom (each level on its own); remembered after a reload", async () => {
  const { page, errors } = await openDesk({ preferences: PRO(["key-levels"]) });
  try {
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .smc-overlay line.hint-line.key-level").length === 14);
    const groups = async () => [...new Set((await drawnLevels(page)).lines.map(([cls]) => cls.split(" ")[0]))];
    await page.click("#key-levels-menu > summary");
    await page.click('[data-control="key-levels-prior-week"]');
    await page.waitForFunction(() => document.querySelector("#key-levels-menu > summary").textContent === "Key levels: Prior week");
    await page.waitForFunction(() => { const lines = [...document.querySelectorAll("#chart-container .smc-overlay line.hint-line.key-level")]; return lines.length > 0 && lines.every((n) => n.classList.contains("key-level-prior_week")); });
    assert.deepEqual(await groups(), ["key-level-prior_week"]);
    await page.click('[data-control="key-levels-triggers"]');
    await page.waitForTimeout(300);
    assert.deepEqual(await groups(), ["key-level-prior_day", "key-level-hours48"]);
    await page.click('[data-control="key-levels-custom"]');
    for (const name of KEY_NAMES) if (!["hours48_low", "today_poc"].includes(name)) await page.uncheck(`[data-control="key-level-${name}"]`);
    await page.waitForTimeout(300);
    assert.deepEqual((await drawnLevels(page)).lines.map(([cls]) => cls), ["key-level-hours48 key-level-low", "key-level-today key-level-poc"]);
    await page.reload();
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .smc-overlay line.hint-line.key-level").length === 2);
    assert.equal((await drawnLevels(page)).menu, "Key levels: Custom");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});
const KEY_NAMES = ["prior_day_high", "prior_day_low", "prior_day_poc", "prior_day_vah", "prior_day_val", "hours48_high", "hours48_low", "prior_week_high", "prior_week_low", "prior_week_poc", "prior_week_vah", "prior_week_val", "today_high", "today_low", "today_poc"];

test("fail closed: a stale response or an API without the route draws nothing and the legend says why", async () => {
  for (const [levels, reason] of [["stale", /not drawn: STALE: SYNTHETIC computed before the current UTC day/], ["not-served", /not drawn: the running API does not serve key levels yet/]]) {
    const { page, errors } = await openDesk({ preferences: PRO(["key-levels"]), levels });
    try {
      await page.waitForFunction(() => [...document.querySelectorAll("#chart-container .legend-study")].some((n) => /Key levels.*not drawn/.test(n.textContent)));
      const drawn = await drawnLevels(page);
      assert.equal(drawn.lines.length, 0);
      assert.match(drawn.legend, reason);
      assert.deepEqual(errors, []);
    } finally {
      await page.close();
    }
  }
});

test("polish: key-level labels end before the signal's box and badge (or are skipped); their lines still cross the box", async () => {
  const { page, errors, writes } = await openDesk({ preferences: PRO(["key-levels"]), practice: { boxes: true } });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container .practice-badge") && document.querySelectorAll("#chart-container .smc-overlay line.hint-line.key-level").length === 14);
    await page.waitForTimeout(500);
    const check = await page.evaluate((id) => {
      const c = document.querySelector("#chart-container");
      const svg = c.querySelector(".chart-overlay");
      const rects = [...c.querySelectorAll(`.chart-under .practice-box[data-signal-id="${id}"] rect`), ...svg.querySelectorAll(`.practice-badge[data-signal-id="${id}"] rect`)]
        .map((n) => ({ x: Number(n.getAttribute("x")), y: Number(n.getAttribute("y")), width: Number(n.getAttribute("width")), height: Number(n.getAttribute("height")) }));
      const hit = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
      const labels = [...svg.querySelectorAll(".smc-overlay text.hint-label.key-level")];
      const boxLeft = Math.min(...rects.map((r) => r.x));
      const lines = [...svg.querySelectorAll(".smc-overlay line.hint-line.key-level")].map((n) => ({ x1: Number(n.getAttribute("x1")), x2: Number(n.getAttribute("x2")), y: Number(n.getAttribute("y1")) }));
      const boxTop = Math.min(...rects.slice(0, -1).map((r) => r.y));
      const boxBottom = Math.max(...rects.slice(0, -1).map((r) => r.y + r.height));
      return {
        rects: rects.length,
        overlapping: labels.filter((n) => rects.some((r) => hit(n.getBBox(), r))).map((n) => n.textContent),
        moved: labels.filter((n) => n.classList.contains("key-level-moved")).map((n) => [n.textContent, n.getBBox().x + n.getBBox().width <= boxLeft]),
        crossing: lines.filter((l) => l.y > boxTop && l.y < boxBottom && l.x1 < boxLeft && l.x2 > boxLeft).length,
        skipped: Number(svg.querySelector(".smc-overlay").dataset.keyLabelsSkipped ?? 0),
        total: labels.length,
      };
    }, S1);
    assert.ok(check.rects >= 2, JSON.stringify(check));
    assert.deepEqual(check.overlapping, [], `no key-level label on the box or badge (${JSON.stringify(check)})`);
    assert.ok(check.moved.length > 0, `labels inside the box's price range moved left of it (${JSON.stringify(check)})`);
    assert.ok(check.moved.every(([, before]) => before), JSON.stringify(check.moved));
    assert.ok(check.crossing > 0, "the lines still cross the box");
    assert.deepEqual(writes, []);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("Large labels apply to key levels; Spot draws them too; the 3-panel layout draws none", async () => {
  const { page, errors } = await openDesk({ preferences: PRO(["key-levels"]), display: { scaleIndicators: false, labels: "Large" } });
  try {
    await page.waitForSelector("#chart-container .smc-overlay text.hint-label.key-level");
    assert.equal(await page.evaluate(() => getComputedStyle(document.querySelector("#chart-container .smc-overlay text.hint-label.key-level")).fontSize), "13px");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
  const spot = await openDesk({ market: "spot", preferences: PRO(["key-levels"]) });
  try {
    await spot.page.waitForFunction(() => document.querySelectorAll("#chart-container .smc-overlay line.hint-line.key-level").length > 0);
    assert.ok(spot.levelReads.length > 0);
    assert.deepEqual(spot.errors, []);
  } finally {
    await spot.page.close();
  }
  const panels = await openDesk({ layout: "panels", preferences: PRO(["key-levels"]) });
  try {
    await panels.page.waitForTimeout(1500);
    assert.equal(await panels.page.locator(".hint-line.key-level").count(), 0);
    assert.deepEqual(panels.errors, []);
  } finally {
    await panels.page.close();
  }
});
