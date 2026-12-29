// #644 UI Bundle 8 in the browser: Bookmap zoom, scale and bubbles (K1–K4)
// and the #642 tournament statuses (K5). Every API response,
// Binance message and trade below is SYNTHETIC (labelled; not market data
// or real results). No network is used.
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

async function openDesk({ preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single", served = null, verdicts = { items: [] } } = {}) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  const sockets = [];
  const binance = [];
  await page.addInitScript(([value, frame, mode]) => {
    if (sessionStorage.getItem("seeded")) return;
    if (value) localStorage.setItem("spot-research.desk-preferences.v1", value);
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: frame }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    sessionStorage.setItem("seeded", "1");
  }, [preferences ? JSON.stringify(preferences) : null, timeframe, layout]);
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
      return json(createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count }));
    }
    if (url.pathname.endsWith("/strategy-markers") && markers) return json(markers(url));
    if (url.pathname === "/api/research/readiness" && served) return json({ served_intervals: { spot: served, futures: ["1h"] } });
    if (url.pathname.endsWith("/forward/verdicts")) return json(verdicts);
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  // SYNTHETIC Binance public streams and REST.
  await page.routeWebSocket(/stream\.binance\.com/, (ws) => { sockets.push({ ws, url: ws.url() }); });
  await page.route("https://api.binance.com/**", (route) => {
    const url = new URL(route.request().url());
    binance.push(url.pathname + url.search);
    const json = (body) => route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname.endsWith("/klines")) {
      const interval = url.searchParams.get("interval");
      const ms = { "1m": M, "3m": 3 * M, "5m": 5 * M }[interval] ?? 4 * 3_600_000;
      const last = Math.floor(Date.now() / ms) * ms;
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

// Live on, then a SYNTHETIC book and a few trades around 100 (no network).
async function liveBookmap(page, sockets, { trades = 12, quantity = (k) => 0.01 + (k % 4) / 100 } = {}) {
  await page.locator('#of-panels [data-panel="heatmap"]').waitFor();
  await page.locator("#live-chip").click();
  await page.waitForFunction(() => ["SYNCING", "LIVE"].includes(document.querySelector("#live-chip").dataset.state));
  const main = () => sockets.find((item) => /@depth@100ms/.test(item.url)).ws;
  const send = (data) => main().send(JSON.stringify({ stream: "synthetic", data }));
  const levels = (side) => Array.from({ length: 30 }, (_, i) => [(side === "b" ? 99.98 - i * 0.01 : 100.02 + i * 0.01).toFixed(2), String(1 + (i % 5))]);
  send({ e: "depthUpdate", E: Date.now(), U: 101, u: 102, b: levels("b"), a: levels("a") });
  for (let k = 0; k < trades; k += 1) {
    send({ e: "aggTrade", p: (100 + Math.sin(k) * 0.03).toFixed(2), q: String(quantity(k)), T: Date.now(), m: k % 2 === 0 });
    await new Promise((resolve) => setTimeout(resolve, 60));
  }
  await page.waitForFunction((selector) => Number(document.querySelector(selector)?.dataset.columns ?? 0) > 0 && Number(document.querySelector(selector).dataset.bubbles) > 0, BM);
  return { send };
}
const data = (page, key) => page.locator(BM).evaluate((node, name) => node.dataset[name], key);
const until = (page, fn, arg) => page.waitForFunction(fn, arg);

test("K1: Bookmap toolbar has +, −, ◀ ▶, Reset, Auto, Log and %; + / − zoom time, Log and % switch the scale, Reset restores", async () => {
  const { page, sockets, requests } = await openDesk({ layout: "panels" });
  try {
    await liveBookmap(page, sockets);
    for (const control of ["zoom-in", "zoom-out", "pan-left", "pan-right", "reset", "auto", "scale-log", "scale-percent"]) {
      const button = page.locator(`[data-control="bookmap-${control}"]`);
      assert.equal(await button.count(), 1, control);
      assert.ok(await button.getAttribute("aria-label"), `${control} is labelled`);
    }
    const before = Number(await data(page, "windowMs"));
    await page.locator('[data-control="bookmap-zoom-out"]').click();
    await until(page, ([selector, value]) => Number(document.querySelector(selector).dataset.windowMs) > value, [BM, before]);
    // Keyboard: + zooms back in, ← pans (stops following live).
    await page.locator(`${BM} .bm-canvas`).focus();
    const wide = Number(await data(page, "windowMs"));
    await page.keyboard.press("+");
    await until(page, ([selector, value]) => Number(document.querySelector(selector).dataset.windowMs) < value, [BM, wide]);
    await page.keyboard.press("ArrowLeft");
    await until(page, (selector) => document.querySelector(selector).dataset.follow === "false", BM);
    await page.locator('[data-control="bookmap-scale-log"]').click();
    assert.equal(await data(page, "scale"), "log");
    assert.equal(await page.locator('[data-control="bookmap-scale-log"]').getAttribute("aria-pressed"), "true");
    await page.locator('[data-control="bookmap-scale-percent"]').click();
    assert.equal(await data(page, "scale"), "percent");
    await page.locator('[data-control="bookmap-reset"]').click();
    assert.deepEqual([await data(page, "follow"), await data(page, "auto"), await data(page, "scale")], ["true", "true", "linear"]);
    assert.ok(requests.every((request) => request.method === "GET"), "nothing is sent to the backend");
  } finally {
    await page.close();
  }
});

test("K2: wheel zooms time; Shift+wheel zooms price; dragging the price axis scales price (centre kept, not a pan); double-click resets", async () => {
  const { page, sockets } = await openDesk({ layout: "panels" });
  try {
    await liveBookmap(page, sockets);
    const canvas = page.locator(`${BM} .bm-canvas`);
    const box = await canvas.boundingBox();
    const windowBefore = Number(await data(page, "windowMs"));
    await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.4);
    await page.mouse.wheel(0, 300);
    await until(page, ([selector, value]) => Number(document.querySelector(selector).dataset.windowMs) > value, [BM, windowBefore]);
    assert.equal(await data(page, "auto"), "true", "time zoom keeps the Auto price scale");
    const spanBefore = Number(await data(page, "priceSpan"));
    await page.keyboard.down("Shift");
    await page.mouse.wheel(0, -300);
    await page.keyboard.up("Shift");
    await until(page, ([selector, value]) => Number(document.querySelector(selector).dataset.priceSpan) < value, [BM, spanBefore]);
    assert.equal(await data(page, "auto"), "false", "price zoom turns Auto off");
    // Drag down on the price axis: the range widens about the same centre.
    const top = Number(await data(page, "priceTop"));
    const bottom = Number(await data(page, "priceBottom"));
    const axisX = box.x + box.width - 20;
    await page.mouse.move(axisX, box.y + 120);
    await page.mouse.down();
    await page.mouse.move(axisX, box.y + 160, { steps: 4 });
    await page.mouse.move(axisX, box.y + 200, { steps: 4 });
    await page.mouse.up();
    await until(page, ([selector, value]) => Number(document.querySelector(selector).dataset.priceSpan) > value * 1.2, [BM, top - bottom]);
    const centre = (Number(await data(page, "priceTop")) + Number(await data(page, "priceBottom"))) / 2;
    assert.ok(Math.abs(centre - (top + bottom) / 2) < 1e-6, `scaled about the centre (${centre} vs ${(top + bottom) / 2}), not panned`);
    assert.equal(await data(page, "follow"), "true", "an axis drag does not pan time");
    await page.mouse.dblclick(box.x + box.width * 0.4, box.y + box.height * 0.4);
    await until(page, (selector) => document.querySelector(selector).dataset.auto === "true", BM);
    assert.equal(await data(page, "follow"), "true");
  } finally {
    await page.close();
  }
});

test("K3: by default the price axis fits the visible trades and book with a margin; scaling turns Auto off; Reset turns it back on", async () => {
  const { page, sockets } = await openDesk({ layout: "panels" });
  try {
    await liveBookmap(page, sockets);
    const fit = async () => ({ top: Number(await data(page, "priceTop")), bottom: Number(await data(page, "priceBottom")), step: Number(await data(page, "step")), auto: await data(page, "auto") });
    const first = await fit();
    assert.equal(first.auto, "true");
    // SYNTHETIC trades lie within 99.97–100.03 and the best bid / ask at 99.98 / 100.02.
    assert.ok(first.bottom < 99.97 && first.top > 100.03, JSON.stringify(first));
    const margin = Math.max(100 * 0.0015, 10 * first.step);
    assert.ok(first.top - first.bottom <= 0.06 + 2 * margin + 4 * first.step + 1e-9, `fitted, not the old ${90 * first.step} wide default: ${JSON.stringify(first)}`);
    const box = await page.locator(`${BM} .bm-canvas`).boundingBox();
    await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.4);
    await page.keyboard.down("Control");
    await page.mouse.wheel(0, 400);
    await page.keyboard.up("Control");
    // Auto changes at once, the price range only when the panel is drawn again: wait for the range.
    await until(page, ([selector, span]) => document.querySelector(selector).dataset.auto === "false" && Number(document.querySelector(selector).dataset.priceSpan) > span + 1e-6, [BM, first.top - first.bottom]);
    assert.equal(await page.locator('[data-control="bookmap-auto"]').getAttribute("aria-pressed"), "false");
    assert.ok((await fit()).top - (await fit()).bottom > first.top - first.bottom, "Ctrl+wheel widened the price range");
    await page.locator('[data-control="bookmap-reset"]').click();
    await until(page, ([selector, span]) => document.querySelector(selector).dataset.auto === "true" && Number(document.querySelector(selector).dataset.priceSpan) <= span, [BM, 0.06 + 2 * margin + 4 * first.step + 1e-9]);
    const again = await fit();
    assert.ok(again.bottom < 99.97 && again.top > 100.03, `refitted to the trades: ${JSON.stringify(again)}`);
  } finally {
    await page.close();
  }
});

test("Bubbles (SYNTHETIC trades): area follows volume at every slider setting, Min size hides, a pointed ball is named, sharp at 1.5× scaling, the old saved size starts at 1 once", async () => {
  const { page, sockets } = await openDesk({ layout: "panels" });
  try {
    // Zoom time in to the 10 s minimum so the burst spreads.
    for (let k = 0; k < 24; k += 1) await page.locator('[data-control="bookmap-zoom-in"]').click();
    const { send } = await liveBookmap(page, sockets, { trades: 12, quantity: (k) => 0.001 + (k % 4) / 1000 });
    for (let k = 0; k < 4; k += 1) {
      send({ e: "aggTrade", p: "100.01", q: k === 3 ? "40" : "10", T: Date.now(), m: false });
      await new Promise((resolve) => setTimeout(resolve, 400));
    }
    // Stop following 2 s back, with every print still on screen: the bubbles stand still.
    await page.waitForTimeout(2200);
    await page.locator('[data-control="bookmap-pan-left"]').click();
    if (!(await page.locator('[data-control="bookmap-bubble-min"]').isVisible())) await page.locator('[data-control="bookmap-display"]').click();
    const settled = () => until(page, (selector) => { const d = document.querySelector(selector).dataset; return Math.abs(Number(d.bubbleReference) - 40) < 0.5; }, BM);
    // Count once the pan is drawn. The reference is 40 before the choice too, so only a lower count shows that the panel was drawn again.
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    const all = Number(await data(page, "bubbles"));
    await page.locator('[data-control="bookmap-bubble-min"]').selectOption("1000"); // the four large prints are 1,000 USDT and more
    await until(page, ([selector, count]) => Number(document.querySelector(selector).dataset.bubbles) < count, [BM, all]);
    await settled();
    const hidden = Number(await data(page, "bubbles"));
    assert.ok(hidden >= 2 && hidden <= 4, `only the large prints show: ${hidden}`);
    for (const scale of ["0.5", "1", "2"]) {
      await page.locator('[data-control="bookmap-bubble-scale"]').fill(scale);
      const top = await page.waitForFunction(([selector, k]) => {
        const node = document.querySelector(selector);
        const plot = node.querySelector("canvas").height - 72;
        const limit = Math.min(56, plot * 0.09) * k;
        return Math.abs(Number(node.dataset.bubbleLimitPx) - limit) < 0.06 && Math.abs(Number(node.dataset.bubbleMaxPx) - limit) < 0.6 ? limit : null;
      }, [BM, Number(scale)]).then((handle) => handle.jsonValue());
      const smallest = Number(await data(page, "bubbleMinPx"));
      assert.ok(Math.abs(smallest - top / 2) < 0.6, `a quarter of the volume is half as wide at ${scale}×: ${smallest} of ${top.toFixed(1)} px`);
    }
    assert.equal(await page.locator('.bm-slider:has([data-control="bookmap-bubble-scale"]) output').innerText(), "2×");
    await page.locator('[data-control="bookmap-bubble-min"]').selectOption("0");
    await until(page, ([selector, count]) => Number(document.querySelector(selector).dataset.bubbles) > count, [BM, hidden]);
    // Point along the row of the large prints until one is named (one light row of the crosshair text; no new panel).
    const y = await page.locator(BM).evaluate((node) => { const d = node.dataset; return ((Number(d.priceTop) - 100.01) / Number(d.priceSpan)) * (node.querySelector("canvas").height - 72); });
    const box = await page.locator(`${BM} .bm-canvas`).boundingBox();
    const seen = new Set();
    for (let x = 4; x < box.width * 0.75; x += 8) {
      await page.mouse.move(box.x + x, box.y + y);
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      const text = await data(page, "pointed");
      if (text) seen.add(text);
    }
    assert.ok([...seen].some((text) => /^BUY 40 BTC · 4\.0K USDT · 100\.01\d* · \d\d:\d\d:\d\d UTC$/.test(text)), [...seen].join(" | "));
    const saved = await page.evaluate(() => JSON.parse(localStorage.getItem("spot-research.bookmap.v2")));
    assert.equal(saved.bubbleScale, 2, "remembered");
    // Sharp: the bubble layer has the screen's real pixels, over exactly the heatmap's box, and lets the pointer through.
    const cdp = await page.context().newCDPSession(page);
    const size = page.viewportSize();
    await cdp.send("Emulation.setDeviceMetricsOverride", { ...size, deviceScaleFactor: 1.5, mobile: false });
    const layer = () => page.locator(BM).evaluate((node) => {
      const [heat, over] = node.querySelectorAll("canvas");
      const [a, b] = [heat.getBoundingClientRect(), over.getBoundingClientRect()];
      return { same: Math.abs(a.x - b.x) + Math.abs(a.y - b.y) + Math.abs(a.width - b.width) + Math.abs(a.height - b.height), ratio: over.width / over.clientWidth, events: getComputedStyle(over).pointerEvents };
    });
    await page.locator('[data-control="bookmap-live"]').click();
    await until(page, (selector) => { const over = document.querySelector(selector).querySelectorAll("canvas")[1]; return Math.abs(over.width / over.clientWidth - 1.5) < 0.01; }, BM);
    const at = await layer();
    assert.ok(at.same < 0.1, `the two layers line up (${at.same})`);
    assert.equal(at.events, "none");
    // A size saved for the old sizing starts at 1; the other settings stay, and a new choice is kept.
    const reopen = () => page.evaluate(async () => {
      const { createBookmapView } = await import("/src/bookmap-panel.mjs");
      const { bubbleScale, contrast, ramp } = createBookmapView({ document, getState: () => null }).settings;
      return { bubbleScale, contrast, ramp };
    });
    assert.equal((await reopen()).bubbleScale, 2, "the new choice is kept");
    await page.evaluate(() => localStorage.setItem("spot-research.bookmap.v2", JSON.stringify({ bubbleScale: 1.8, contrast: 2, ramp: "heat" })));
    assert.deepEqual(await reopen(), { bubbleScale: 1, contrast: 2, ramp: "heat" });
  } finally {
    await page.close();
  }
});

test("K5 (#642): Research results shows tournament badges (PROVISIONAL PASS explained) and the served per-set symbols on hover", async () => {
  // SYNTHETIC tournament verdict shaped like GET /api/research/forward/verdicts (#640).
  const verdicts = { items: [], protocol_verdicts: [{
    verdict_id: "synthetic-t", protocol_id: "tournament", protocol_version: "1", report_kind: "TOURNAMENT", profile: "PERSONAL_SPOT_RESEARCH",
    files: [{ symbol: "ALL", dataset: "spot_1d", data_set: "S1" }], timeframe: "1d", instruments: ["BTCUSDT", "ETHUSDT", "PAXGUSDT"],
    instruments_by_set: { S1: ["BTCUSDT", "ETHUSDT"], S5: ["PAXGUSDT"] }, report_sha256: "c".repeat(64), recorded_at: "2026-12-10T05:00:00Z",
    candidates: [
      { candidate_id: "C1", strategy_id: "synthetic-a", strategy_version: "1", status: "TOURNAMENT_PASS", reasons: ["H1_H2_H3_MET"] },
      { candidate_id: "C2", strategy_id: "synthetic-b", strategy_version: "1", status: "PROVISIONAL_PASS", reasons: ["H1_H2_MET_S3_UNAVAILABLE"] },
      { candidate_id: "C2-S5", strategy_id: "synthetic-b", strategy_version: "1", status: "GOLD_FAIL", reasons: ["SYNTHETIC"] },
    ],
  }] };
  const { page } = await openDesk({ hash: "#research-results", verdicts });
  try {
    const rows = page.locator("#research-verdicts tbody tr");
    await rows.first().waitFor();
    assert.deepEqual(await rows.evaluateAll((list) => list.map((row) => row.dataset.verdict)), ["PASS", "PROVISIONAL PASS", "GOLD FAIL"]);
    assert.equal(await page.locator("#research-verdicts .verdict-chip.verdict-unavailable").count(), 0, "never Unavailable");
    assert.match(await rows.nth(1).innerText(), /PROVISIONAL PASS[\s\S]*passed development and holdout, not yet forward-tested/);
    const cell = rows.first().locator("td").nth(2);
    assert.match(await cell.innerText(), /Spot · BTCUSDT, ETHUSDT, PAXGUSDT/);
    assert.equal(await cell.getAttribute("title"), "S1: BTCUSDT, ETHUSDT\nS5: PAXGUSDT");
    assert.equal(await rows.first().locator("td").nth(3).innerText(), "1d");
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "no sideways scroll");
  } finally {
    await page.close();
  }
});

test("K6: the volume profile has its own strip clear of the DOM ladder, follows a price-axis drag, and re-profiles the visible range on zoom", async () => {
  const { page, sockets } = await openDesk({ count: 120, preferences: { mode: "pro", visible: ["volume-profile"], signals: false } });
  try {
    await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
    // SYNTHETIC live book deep enough for the main chart to show its ladder (#631 R0.2).
    await page.locator("#live-chip").click();
    await page.waitForFunction(() => ["SYNCING", "LIVE"].includes(document.querySelector("#live-chip").dataset.state));
    const main = () => sockets.find((item) => /@depth@100ms/.test(item.url)).ws;
    main().send(JSON.stringify({ stream: "synthetic", data: { e: "depthUpdate", E: Date.now(), U: 101, u: 102, b: [["99.98", "2"], ["99.97", "1"], ["95.2", "1"]], a: [["100.02", "4"], ["104.8", "1"]] } }));
    await page.locator("#chart-container .volume-profile-overlay").waitFor();
    await page.waitForFunction(() => document.querySelector("#chart-container .dom-ladder-strip")?.style.left);
    const geometry = () => page.evaluate(() => {
      const target = document.querySelector("#chart-container");
      const group = target.querySelector(".volume-profile-overlay");
      const poc = group.querySelector(".vp-poc");
      const stage = group.ownerSVGElement.getBoundingClientRect();
      const ladder = target.querySelector(".dom-ladder-strip").getBoundingClientRect();
      const rects = [...group.querySelectorAll("rect")].map((rect) => ({ x: Number(rect.getAttribute("x")), width: Number(rect.getAttribute("width")) }));
      return {
        range: group.dataset.range, stripLeft: Number(group.dataset.stripLeft), stripRight: Number(group.dataset.stripRight),
        barsRight: Math.max(...rects.map((r) => r.x + r.width)), barsLeft: Math.min(...rects.map((r) => r.x)),
        ladderLeft: ladder.left - stage.left, pocY: Number(poc.getAttribute("y")), pocAxisY: target.priceToY(Number(group.dataset.pocHigh)),
        pocLow: group.dataset.pocLow, plot: target.querySelector(".lw-root").getBoundingClientRect().width - 70,
      };
    });
    const before = await geometry();
    assert.equal(before.range, "Visible range", "the default mode");
    assert.ok(before.barsRight <= before.ladderLeft + 0.5, `the profile never shares the ladder's strip: ${JSON.stringify(before)}`);
    assert.ok(before.barsRight <= before.ladderLeft - 50, "a gap keeps the axis name tags (POC, VAL, EMA20…) readable");
    assert.ok(before.barsLeft >= before.stripLeft - 0.5 && before.stripRight - before.stripLeft >= 0.12 * before.plot - 10, `its own strip of about 15%: ${JSON.stringify(before)}`);
    assert.ok(Math.abs(before.pocY - before.pocAxisY) < 1.5, "the POC bar sits at its price on the axis");
    // Drag the price axis: the bars follow the new price scale.
    const root = await page.locator("#chart-container .lw-root").boundingBox();
    const axisX = root.x + root.width - 30;
    await page.mouse.move(axisX, root.y + 120);
    await page.mouse.down();
    await page.mouse.move(axisX, root.y + 220, { steps: 8 });
    await page.mouse.up();
    await page.waitForFunction((y) => Math.abs(Number(document.querySelector("#chart-container .volume-profile-overlay .vp-poc")?.getAttribute("y")) - y) > 2, before.pocY);
    const dragged = await geometry();
    assert.ok(Math.abs(dragged.pocY - dragged.pocAxisY) < 1.5, `after the axis drag the POC bar is still at its price: ${JSON.stringify(dragged)}`);
    // Zoom in (time): the visible-range profile is recomputed (legend says which range).
    await page.locator("#chart-container .lw-stage").focus();
    for (let i = 0; i < 4; i += 1) await page.locator('[data-chart-action="zoom-in"]').first().click();
    await page.waitForFunction((low) => document.querySelector("#chart-container .volume-profile-overlay")?.dataset.pocLow !== low, before.pocLow);
    assert.match(await page.locator("#chart-container .overlay-legend").textContent(), /candle proxy, 60 rows, visible range/);
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});
