// #516 Item 2 in the browser: stacked imbalance zones and the CVD pane on the
// Single footprint. Every API response, recorder bar and Binance message below
// is SYNTHETIC (labelled; not market data or real results). No network is used.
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
const H = 3_600_000;
const DAY_MS = 86_400_000;
// SYNTHETIC fixed clock (12:00 UTC on a fixed day, then real speed), as in recorder-history.browser.test.mjs.
const CLOCK_START = Date.UTC(2026, 11, 10, 12, 0, 0);
let clockOffset = 0;
const now = () => Date.now() + clockOffset;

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

// SYNTHETIC OF2 body shaped like GET /api/research/futures/{symbol} (not market data).
function futuresBody(symbol, interval, count = 120) {
  const step = interval === "1h" ? H : 4 * H;
  const start = Math.floor(now() / step) * step - count * step;
  const iso = (ms) => new Date(ms).toISOString().replace(".000Z", "Z");
  const candle = (i, base = 100) => ({ open_time: iso(start + i * step), close_time: iso(start + (i + 1) * step), open: String(base + i * 0.1), high: String(base + i * 0.1 + 0.6), low: String(base + i * 0.1 - 0.4), close: String(base + i * 0.1 + 0.2), volume: "12.5" });
  return {
    label: "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER", symbol, market: "usdm", research_only: true, temporal_context: "RESEARCH_SNAPSHOT", interval,
    window: { start: iso(start), end: iso(start + count * step), limit: 500 },
    perp_candles: Array.from({ length: count }, (_, i) => candle(i)),
    premium_index: Array.from({ length: count }, (_, i) => ({ ...candle(i, 0), open: "0.0001", high: "0.0002", low: "0.00005", close: "0.00012", volume: "0" })),
    funding: [{ funding_time: iso(start + 8 * H), funding_rate: "0.00010000" }],
    funding_interval_ms: 8 * H, mark_candles: null, mark_unavailable_reason: "MARK_FILE_NOT_FETCHED (fetch with --include-mark)",
    provenance: ["klines", "premium", "funding"].map((dataset, i) => ({ dataset, interval, venue: "BINANCE-USDM", fetched_at: `2026-12-0${5 + i}T10:00:00Z` })),
    authority: { qualification_authorized: false, approval_authorized: false, execution_authorized: false },
  };
}
const futuresApi = (url, json) => (["1h", "4h"].includes(url.searchParams.get("interval"))
  ? json(futuresBody(url.pathname.split("/").at(-1), url.searchParams.get("interval")))
  : json({ code: "FUTURES_DATA_NOT_FOUND", title: "Futures research data unavailable", detail: "SYNTHETIC: no file" }, 404));

// SYNTHETIC recorder: today and yesterday verified. Each OK 1h bar has four
// 1-USDT rows: buy (ask) 1, 6, 6, 6 and sell (bid) 1 each, so rows 2-4 are
// diagonal buy imbalances (6 ≥ 3 × 1, the row below) — one 3-row buy zone —
// and the candle delta is 19 − 4 = 15. One bar four hours before the end is
// GAP (no trades recorded) and the last two hours are not recorded yet.
const LABEL = "recorded (OF5) — not evidence";
const dayOf = (ms) => new Date(ms).toISOString().slice(0, 10);
function syntheticRecorder() {
  const at = now();
  const today = Math.floor(at / DAY_MS) * DAY_MS;
  const start = Math.floor(at / H) * H - 120 * H;
  const recordedUntil = Math.floor(at / H) * H - 2 * H;
  const gapAt = recordedUntil - 4 * H;
  return (url, json) => {
    if (url.pathname.endsWith("/days")) return json({ label: LABEL, evidence: false, days: [{ day: dayOf(today - DAY_MS), verified: true, reason: null }, { day: dayOf(today), verified: true, reason: null }] });
    const from = Date.parse(url.searchParams.get("start"));
    const to = Date.parse(url.searchParams.get("end"));
    if (url.pathname.endsWith("/footprint")) {
      const bars = [];
      for (let t = from; t < to; t += H) {
        if (t >= recordedUntil || t === gapAt) { bars.push({ t, status: "GAP", gap_minutes: 60 }); continue; }
        const p = Math.floor(100 + ((t - start) / H) * 0.1);
        const rows = [[String(p), "1", "1", 1, 1], [String(p + 1), "6", "1", 2, 1], [String(p + 2), "6", "1", 2, 1], [String(p + 3), "6", "1", 2, 1]];
        bars.push({ t, status: "OK", rows, buy_volume: "19", sell_volume: "4" });
      }
      return json({ label: LABEL, evidence: false, market: "usdm", symbol: url.pathname.split("/")[5], timeframe: url.searchParams.get("timeframe"), row: "1",
        columns: ["price", "buy_volume", "sell_volume", "buy_trades", "sell_trades"], bars, provenance: [] });
    }
    return json({ label: LABEL, evidence: false, market: "usdm", symbol: "BTCUSDT", row: "5", every_seconds: 5, columns: ["price", "bid_size", "ask_size"], snapshots: [], provenance: [] });
  };
}

async function openDesk({ market = "futures", extras = null, layout = "single", width = 1479, preferences = { mode: "pro", visible: [], volume: false, signals: false, chartStyle: "footprint" } } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
  page.setDefaultTimeout(15_000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  const recorder = syntheticRecorder();
  await page.addInitScript(([chosen, mode, stored, prefs]) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-market.v1", chosen);
    localStorage.setItem("spot-research.desk-preferences.v1", prefs);
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: "1h" }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    if (stored) localStorage.setItem("spot-research.orderflow-extras.v1", stored);
    sessionStorage.setItem("seeded", "1");
  }, [market, layout, extras ? JSON.stringify(extras) : null, JSON.stringify(preferences)]);
  await page.route(`${API}/**`, (route) => {
    const url = new URL(route.request().url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname.endsWith("/symbols")) return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: [{ instrument_id: "BTC-USDT-SPOT", symbol: "BTCUSDT", venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" }] });
    if (url.pathname.endsWith("/candles")) return json(createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: url.searchParams.get("timeframe"), count: 60 }));
    if (url.pathname.startsWith("/api/research/futures/")) return futuresApi(url, json);
    if (url.pathname.startsWith("/api/research/recorder/") && market === "futures") return recorder(url, json);
    if (url.pathname.endsWith("/forward/verdicts")) return json({ items: [] });
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  await page.routeWebSocket(/stream\.binance\.com/, () => {});
  await page.route(/^https:\/\/f?api\.binance\.com\//, (route) => route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: "[]" }));
  await page.goto(`${origin}/#charts`);
  return { page, errors };
}
const shown = (page) => page.locator(".chart-toolbar").first().innerText().then((text) => text.match(/Showing candles \d+–\d+/)?.[0]);
const menuToggle = async (page, id) => {
  await page.locator("#order-flow-menu summary").click();
  await page.locator(`[data-control="toggle-${id}"]`).click();
  await page.locator("#order-flow-menu summary").click();
};
const cvdPane = async (page) => (await chartModel(page))?.panes.find((pane) => pane.id === "of-cvd") ?? null;

test("#516 Item 2: off by default; stacked zones (diagonal rule) with hover-only labels; legend on its own line; CVD pane with gaps never bridged; the zoom is kept on each toggle", async (t) => {
  clockOffset = CLOCK_START - Date.now();
  t.after(() => { clockOffset = 0; });
  const { page, errors } = await openDesk();
  try {
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .footprint-cell.recorded").length > 0, null, { timeout: 15000 });
    // Off by default: nothing new is drawn and the chart height is unchanged.
    await page.locator("#order-flow-menu summary").click();
    assert.equal(await page.locator('[data-control="toggle-stacked-imbalances"]').getAttribute("aria-pressed"), "false");
    assert.equal(await page.locator('[data-control="toggle-cvd-pane"]').getAttribute("aria-pressed"), "false");
    await page.locator("#order-flow-menu summary").click();
    assert.equal(await page.locator("#chart-container .stacked-zones").count(), 0);
    assert.equal(await cvdPane(page), null);
    assert.equal(await page.locator("#chart-orderflow-extras").count(), 0);
    const height = await page.locator("#chart-container").evaluate((node) => node.getBoundingClientRect().height);
    const range = await shown(page);

    // Stacked zones on: one 3-row buy zone per recorded candle, label hidden until hover.
    await menuToggle(page, "stacked-imbalances");
    await page.waitForFunction(() => Number(document.querySelector("#chart-container .stacked-zones")?.dataset.zones) > 0);
    const zones = await page.locator("#chart-container .stacked-zone").evaluateAll((nodes) => nodes.map((n) => ({ side: n.dataset.side, rows: Number(n.dataset.rows), span: Number(n.dataset.high) - Number(n.dataset.low) })));
    assert.ok(zones.length > 0 && zones.every((zone) => zone.side === "buy" && zone.rows === 3 && zone.span === 3), JSON.stringify(zones));
    const label = page.locator("#chart-container .stacked-zone .stacked-zone-label").last();
    assert.equal(await label.evaluate((node) => getComputedStyle(node).display), "none", "labels are hover-only");
    await page.locator("#chart-container .stacked-zone .stacked-zone-edge").last().hover({ force: true });
    assert.notEqual(await label.evaluate((node) => getComputedStyle(node).display), "none", "the label shows on hover");
    assert.match(await page.locator("#chart-container .stacked-zone .stacked-zone-edge").last().getAttribute("data-tip"), /^Stacked buy imbalance · 3 rows of 1 \(diagonal ≥ 3:1\)[\s\S]*reading aid, not evidence of an edge$/);
    assert.equal(await shown(page), range, "the zoom is kept when zones turn on");
    assert.equal(await page.locator("#chart-container").evaluate((node) => node.getBoundingClientRect().height), height, "zones never change the chart size");

    // The legend line: its own single line, never over the recorded line; it names the rule.
    const boxes = await page.evaluate(() => [document.querySelector("#chart-recorded-status"), document.querySelector("#chart-orderflow-extras")].map((node) => { const r = node.getBoundingClientRect(); return { top: r.top, bottom: r.bottom, height: r.height, text: node.textContent, title: node.title }; }));
    const [recordedLine, extrasLine] = boxes;
    assert.ok(extrasLine.top >= recordedLine.bottom - 0.5 || extrasLine.bottom <= recordedLine.top + 0.5, `no overlap: ${JSON.stringify(boxes)}`);
    assert.ok(extrasLine.height < 20, `one line: ${extrasLine.height}`);
    assert.match(extrasLine.text, /^Reading aids — not evidence · stacked: diagonal ≥ 3:1, ≥ 3 rows$/);
    assert.match(extrasLine.title, /diagonal rule[\s\S]*cell colours keep their same-row rule/);

    // CVD pane on: real deltas only (15 per recorded candle), a gap breaks the line, the zoom is kept.
    await menuToggle(page, "cvd-pane");
    await page.waitForFunction(() => document.querySelector("#chart-container").chartModel?.panes.some((pane) => pane.id === "of-cvd"));
    const pane = await cvdPane(page);
    assert.match(pane.title, /^CVD · real trades · reset Session 00:00 UTC$/);
    // Its header is the title and value only (no indicator-pane tools over the title).
    assert.equal(await page.locator('#chart-container .indicator-pane[data-pane="of-cvd"] .pane-tools').count(), 0);
    assert.match(await page.locator('#chart-container .indicator-pane[data-pane="of-cvd"]').innerText(), /^CVD · real trades · reset Session 00:00 UTC/);
    const data = pane.series[0].data;
    assert.ok(data.length > 10);
    let gaps = 0;
    data.forEach((point, index) => {
      if (!("value" in point)) return;
      const previous = data[index - 1];
      const next = data[index + 1];
      if (!previous || !("value" in previous)) assert.equal(point.value, 15, "the sum restarts after a gap");
      else if (previous.color === "rgba(0,0,0,0)") assert.equal(point.value, 15, "the session reset restarts the sum");
      else assert.equal(point.value - previous.value, 15, "one real delta per candle");
      if (next && !("value" in next)) { gaps += 1; assert.equal(point.color, "rgba(0,0,0,0)", "never bridged across a gap"); }
    });
    assert.ok(gaps >= 1, "the SYNTHETIC GAP bar is a gap in the line");
    assert.equal(await shown(page), range, "the zoom is kept when the CVD pane turns on");
    assert.match(await page.locator("#chart-orderflow-extras").textContent(), /· CVD: real trades, gaps not bridged$/);

    // Both off again: back to exactly what was drawn before.
    await menuToggle(page, "stacked-imbalances");
    await menuToggle(page, "cvd-pane");
    await page.waitForFunction(() => !document.querySelector("#chart-container").chartModel?.panes.some((pane) => pane.id === "of-cvd"));
    assert.equal(await page.locator("#chart-container .stacked-zones").count(), 0);
    assert.equal(await page.locator("#chart-orderflow-extras").count(), 0);
    assert.equal(await page.locator("#chart-container").evaluate((node) => node.getBoundingClientRect().height), height);
    assert.equal(await shown(page), range);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("#516 Item 2: no trades → the CVD pane says Needs data (nothing estimated); 3 panels never get the pane", async () => {
  const { page, errors } = await openDesk({ market: "spot", extras: { stacked: true, minRows: 3, ratio: 3, cvd: true, reset: "visible" } });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container").chartModel?.panes.some((pane) => pane.id === "of-cvd"));
    const pane = await cvdPane(page);
    assert.equal(pane.title, "CVD · real trades · reset Visible range · Needs data");
    assert.deepEqual(pane.series[0].data, []);
    assert.equal(await page.locator("#chart-container .stacked-zone").count(), 0, "no cells, no zones");
    await page.locator('[data-layout="panels"]').first().click();
    await page.locator('#of-panels [data-panel="footprint"]').waitFor();
    const panelPanes = await page.locator("#of-panels .chart-container").evaluateAll((nodes) => nodes.flatMap((node) => (node.chartModel?.panes ?? []).map((pane) => pane.id)));
    assert.ok(!panelPanes.includes("of-cvd"), JSON.stringify(panelPanes));
    await page.locator('[data-layout="single"]').first().click();
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("#516 Item 2 follow-up: the CVD pane sits directly under Volume, above the indicator panes (ATR, RSI keep their order); CVD off leaves the order as before", async (t) => {
  clockOffset = CLOCK_START - Date.now();
  t.after(() => { clockOffset = 0; });
  const { page, errors } = await openDesk({ preferences: { mode: "pro", visible: ["atr-14", "rsi-14"], volume: true, signals: false, chartStyle: "footprint" } });
  const order = async () => (await chartModel(page)).panes.map((pane) => pane.id);
  const headers = () => page.locator("#chart-container .indicator-pane").evaluateAll((nodes) => nodes.map((n) => [n.dataset.pane, Math.round(n.getBoundingClientRect().top)]).sort((a, b) => a[1] - b[1]).map(([id]) => id));
  try {
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .footprint-cell.recorded").length > 0, null, { timeout: 15000 });
    await page.waitForFunction(() => (document.querySelector("#chart-container").chartModel?.panes.length ?? 0) >= 3);
    const off = await order();
    assert.deepEqual(off, ["volume", "atr-14", "rsi-14"], "CVD off: the order as before");
    await menuToggle(page, "cvd-pane");
    await page.waitForFunction(() => document.querySelector("#chart-container").chartModel?.panes.some((pane) => pane.id === "of-cvd"));
    assert.deepEqual(await order(), ["volume", "of-cvd", "atr-14", "rsi-14"]);
    await page.waitForTimeout(300);
    assert.deepEqual(await headers(), ["volume", "of-cvd", "atr-14", "rsi-14"], "drawn top to bottom: price → Volume → CVD → ATR → RSI");
    await menuToggle(page, "cvd-pane");
    await page.waitForFunction(() => !document.querySelector("#chart-container").chartModel?.panes.some((pane) => pane.id === "of-cvd"));
    assert.deepEqual(await order(), off, "CVD off again: exactly as before");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});
