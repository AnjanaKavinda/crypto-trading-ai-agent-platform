// #652 UI Bundle 9 in the browser: Futures Single chart on the OF2 API (F1),
// header data chip per market (H1), liquidation map (L1–L5) and live book
// depth (D1). Every API response, Binance message and trade below is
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

async function openDesk({ preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single", served = null, verdicts = { items: [] }, market = "spot", futures = null, fresh = false } = {}) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  const sockets = [];
  const binance = [];
  await page.addInitScript(([value, frame, mode, chosen]) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-market.v1", chosen);
    if (value) localStorage.setItem("spot-research.desk-preferences.v1", value);
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: frame }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    sessionStorage.setItem("seeded", "1");
  }, [preferences ? JSON.stringify(preferences) : null, timeframe, layout, market]);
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
      // fresh: SYNTHETIC candles up to now (the chip re-judges freshness against the clock, U1).
      return json(createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count, endTime: fresh ? Date.now() : null }));
    }
    if (url.pathname.endsWith("/strategy-markers") && markers) return json(markers(url));
    if (url.pathname === "/api/research/readiness" && served) return json({ served_intervals: { spot: served, futures: ["1h"] } });
    if (url.pathname.endsWith("/forward/verdicts")) return json(verdicts);
    if (url.pathname.startsWith("/api/research/futures/") && futures) return futures(url, json);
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

// SYNTHETIC OF2 body shaped like GET /api/research/futures/{symbol} (not market data).
const H = 3_600_000;
function futuresBody(symbol = "BTCUSDT", interval = "4h", count = 30) {
  const step = interval === "1h" ? H : 4 * H;
  const start = Date.UTC(2026, 11, 1);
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

test("F1 + H1: Futures Single chart draws the OF2 perpetual candles, labelled 'RESEARCH DATA, as of <latest fetched_at>, not current market data'; the chip never shows the Spot status", async () => {
  const reads = [];
  const futures = (url, json) => { reads.push(url.pathname + url.search); return json(futuresBody(url.pathname.split("/").at(-1), url.searchParams.get("interval"))); };
  const { page, requests } = await openDesk({ market: "futures", futures, fresh: true });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length === 30);
    assert.ok(reads.some((path) => /^\/api\/research\/futures\/BTCUSDT\?interval=4h&limit=500$/.test(path)), reads.join(", "));
    const note = await page.locator("#chart-futures-research").innerText();
    assert.match(note, /^RESEARCH DATA, as of 2026-12-07 10:00 UTC, not current market data/, "the latest fetched_at");
    // #660 A3: plain words; the exact served values on hover.
    const facts = await page.locator("#chart-futures-facts").innerText();
    assert.equal(facts, "Funding every 8h · last −0.0025% at 2026-12-01 16:00 UTC · Basis (premium index) 0.0120% at 2026-12-05 20:00 UTC");
    const exact = await page.locator("#chart-futures-facts").getAttribute("title");
    assert.match(exact, /funding_rate -0\.00002500[\s\S]*premium_index close 0\.00012[\s\S]*funding_interval_ms 28800000[\s\S]*Mark price not served: MARK_FILE_NOT_FETCHED/);
    const chip = await page.locator("#desk-freshness").innerText();
    assert.match(chip, /^Data: RESEARCH · BTC PERP 4h · as of .+$/);
    assert.doesNotMatch(chip, /VALID|fresh/, "never the Spot status");
    assert.equal(await page.locator("#of-pending").isVisible(), false);
    assert.doesNotMatch(await page.locator("body").innerText(), /pending \(OF2\)/, "no stale 'pending (OF2)' text");
    assert.match(await page.locator('#of-status [data-key="data"]').innerText(), /RESEARCH · as of 2026-12-07 10:00/);
    assert.match(await page.locator('#of-status [data-key="funding"]').innerText(), /-0\.00002500/);
    // Review on #657: the evidence Data field and the readiness row follow the read at once.
    await page.waitForFunction(() => /RESEARCH DATA as of 2026-12-07T10:00:00Z/.test(document.querySelector("#of-evidence")?.textContent ?? ""));
    assert.match(await page.locator("#of-readiness-rows").textContent(), /Served: RESEARCH DATA as of 2026-12-07T10:00:00Z/);
    assert.equal(await page.locator("#plain-reading").isVisible(), false, "no Spot plain reading under a Futures chart");
    // Review on #657: the heading names the perpetual, and Record my decision offers no recording control on Futures.
    assert.equal(await page.locator("#chart-heading").innerText(), "BTCUSDT PERP");
    await page.locator("#of-tab-decision").click();
    // #673: this SYNTHETIC body serves no file digests, so the panel fails closed (no recording control).
    await page.waitForFunction(() => /does not serve everything a decision records/.test(document.querySelector("#decision-note")?.textContent ?? ""));
    assert.equal(await page.locator("#decision-note").innerText(), "Record my decision — the Futures research data on screen does not serve everything a decision records (each file's digest and the window), so no decision can be recorded on it.");
    assert.equal(await page.locator("#decision-body").locator("input, select, textarea, button").count(), 0, "no recording control on Futures");
    // Back to Spot: the chip shows the Spot snapshot again, and the panel records against the snapshot on screen.
    await page.locator('#of-market [data-market="spot"]').click();
    await page.waitForFunction(() => /VALID · fresh · BTC 4h/.test(document.querySelector("#desk-freshness").textContent));
    assert.equal(await page.locator("#chart-heading").innerText(), "BTC/USDT");
    await page.waitForFunction(() => /^For BTCUSDT · 4h · snapshot /.test(document.querySelector("#decision-note")?.textContent ?? ""));
    const onScreen = (await page.locator("#snapshot-status").getAttribute("title")).match(/^Snapshot (\S+)\./)[1];
    assert.match(await page.locator("#decision-note").innerText(), new RegExp(`snapshot ${onScreen} \\(quality VALID\\)`), "the snapshot on screen");
    assert.ok(await page.locator("#decision-body").locator("input, select, textarea, button").count() > 0, "recording controls on Spot");
    assert.ok(requests.every((request) => request.method === "GET"), "read only");
  } finally {
    await page.close();
  }
});

for (const [status, code] of [[503, "FUTURES_DATA_NOT_CONFIGURED"], [404, "FUTURES_DATA_NOT_FOUND"], [422, "FUTURES_DATA_INVALID"], [404, "FUTURES_SYMBOL_NOT_RESEARCH"]]) {
  test(`F1 fail closed: ${code} (${status}) draws nothing, keeps no old candles, shows the API's code and reason`, async () => {
    let fail = false;
    const futures = (url, json) => (fail ? problem(status, code, `SYNTHETIC reason for ${code}.`)(url, json) : json(futuresBody("BTCUSDT", url.searchParams.get("interval"))));
    const { page } = await openDesk({ market: "futures", futures });
    try {
      await page.waitForFunction(() => document.querySelector("#chart-container")?.chartModel?.bars?.length === 30);
      // A new interval read fails: the old candles go, the code and reason show.
      fail = true;
      await page.locator('#timeframe-pills [data-timeframe="1h"]').click();
      await page.waitForFunction(() => document.querySelector("#chart-container")?.dataset.futures === "blocked");
      const text = await page.locator("#chart-container .futures-blocked").innerText();
      // #660 A3: plain words, the API's own code kept small (its reason on hover).
      const plain = {
        FUTURES_DATA_NOT_CONFIGURED: "The Futures research data folder is not configured on this machine. Nothing is drawn.",
        FUTURES_DATA_NOT_FOUND: /^No Futures research data for BTCUSDT 1h yet\.( Available here: [^.]+\.)? Nothing is drawn\.$/,
        FUTURES_DATA_INVALID: "The Futures research file for BTCUSDT 1h failed validation. Nothing is drawn.",
        FUTURES_SYMBOL_NOT_RESEARCH: "BTCUSDT is not a Futures research symbol. Nothing is drawn.",
      }[code];
      const shown = text.replace(new RegExp(`\\s*${code}$`), "");
      if (plain instanceof RegExp) assert.match(shown, plain); else assert.equal(shown, plain);
      assert.equal(await page.locator("#chart-container .futures-blocked .futures-code").innerText(), code);
      assert.equal(await page.locator("#chart-container .futures-blocked .futures-code").getAttribute("title"), `SYNTHETIC reason for ${code}.`);
      assert.equal(await page.locator("#chart-container .lw-root").count(), 0, "no chart, no old candles");
      assert.match(await page.locator("#desk-freshness").innerText(), new RegExp(`Futures unavailable · ${code}`));
      assert.doesNotMatch(await page.locator("#desk-freshness").innerText(), /\bVALID\b|fresh/);
      assert.match(await page.locator('#of-status [data-key="data"]').innerText(), new RegExp(code));
      await page.waitForFunction((wanted) => new RegExp(`Futures research data unavailable · ${wanted}`).test(document.querySelector("#of-evidence")?.textContent ?? ""), code);
      assert.match(await page.locator("#of-readiness-rows").textContent(), new RegExp(`${code}: SYNTHETIC reason`));
    } finally {
      await page.close();
    }
  });
}

test("L1/L2/L3/L5: Futures liquidation panel: bands clipped to the plot under the candles (≤ 0.35), an accurate footer, no indicator chips on live panels", async () => {
  const futures = (url, json) => json(futuresBody(url.pathname.split("/").at(-1), url.searchParams.get("interval")));
  const { page, sockets } = await openDesk({ market: "futures", layout: "panels", futures, preferences: { mode: "pro", visible: ["ema-20", "ema-50", "rsi-14"], signals: false } });
  try {
    const external = [];
    page.on("request", (request) => { if (!/^(http:\/\/127\.0\.0\.1|data:|blob:)/.test(request.url()) && !/binance\.com/.test(request.url())) external.push(request.url()); });
    await page.locator('#of-panels [data-panel="liquidation"]').waitFor();
    await page.locator("#live-chip").click();
    await page.waitForFunction(() => ["SYNCING", "LIVE"].includes(document.querySelector("#live-chip").dataset.state));
    // The SYNTHETIC REST history (20 live candles) draws the model.
    await page.waitForFunction(() => document.querySelector("#panel-chart-liquidation .chart-under .liquidation-model rect"));
    const check = await page.evaluate(() => {
      const panel = document.querySelector("#panel-chart-liquidation");
      const group = panel.querySelector(".chart-under .liquidation-model");
      const clip = panel.querySelector(`.chart-under clipPath#${group.getAttribute("clip-path").slice(5, -1)} rect`);
      const opacities = [...group.querySelectorAll("rect")].map((rect) => Number(rect.getAttribute("opacity")));
      return {
        clip: ["x", "y", "width", "height"].map((key) => Number(clip.getAttribute(key))), plot: group.dataset.plot.split(",").map(Number),
        max: Math.max(...opacities), overBands: panel.querySelectorAll(".chart-overlay .liq-band").length,
        legend: panel.querySelector(".overlay-legend")?.textContent ?? "",
        chips: panel.querySelectorAll(".overlay-legend .legend-study").length,
      };
    });
    assert.deepEqual(check.clip, check.plot, "clipped to the price plot");
    assert.ok(check.max <= 0.35 + 1e-9, `opacity ${check.max}`);
    assert.equal(check.overBands, 0, "no band in the overlay above the candles");
    assert.equal(check.chips, 0, "no indicator chips on a live panel");
    // Bundle 13: the note names them and says where the full set is.
    assert.match(check.legend, /Not drawn on live panels: Moving average, RSI, Volume\. The full set is in Single view\./);
    const footer = await page.locator("#panel-chart-liquidation").locator("xpath=ancestor::*[contains(@class,'panel-chart-host')]").locator(".live-block, [data-kind='liquidations']").first().innerText().catch(() => "");
    const text = footer || (await page.locator('#of-panels [data-panel="liquidation"]').innerText());
    assert.match(text, /model estimate drawn from live candles since connect; forced-order dots are observed since connect; no history before connect \(needs a recorder\)/);
    assert.doesNotMatch(text, /not built/);
    assert.ok(await page.evaluate(() => Number(document.querySelector("#panel-chart-liquidation")?.dataset.lastPrice) < 1000), "SYNTHETIC REST candles (about 100), not a real market");
    assert.deepEqual(external, [], "no other network");
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("D1 (#651): live book depth at the Single chart price axis: only with a synced book, rows inside the price range, 'live, not evidence', Order flow toggle, gone with a reason when the live view is off", async () => {
  const { page, sockets, requests } = await openDesk({ count: 60 });
  try {
    await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
    await page.locator("#live-chip").click();
    await page.waitForFunction(() => /order book is syncing|live view/.test(document.querySelector("#chart-depth-status")?.textContent ?? ""));
    assert.equal(await page.locator("#chart-depth-status").getAttribute("data-shown"), "false", "not drawn before the book syncs");
    const main = () => sockets.find((item) => /@depth@100ms/.test(item.url)).ws;
    // SYNTHETIC book around the fixture's prices (about 100), deep enough to be readable (R0.2), plus one level far outside the range.
    main().send(JSON.stringify({ stream: "synthetic", data: { e: "depthUpdate", E: Date.now(), U: 101, u: 102, b: [["99.98", "2"], ["99.97", "1"], ["98.2", "1"], ["10.0", "50"]], a: [["100.02", "4"], ["101.8", "1"]] } }));
    await page.waitForFunction(() => document.querySelector("#chart-depth-status")?.dataset.shown === "true");
    assert.equal(await page.locator("#chart-depth-status").innerText(), "Live book depth — live, not evidence");
    await page.waitForFunction(() => (document.querySelector("#chart-container .dom-ladder-strip")?.ladder?.rows?.length ?? 0) >= 3);
    const check = await page.evaluate(() => {
      const target = document.querySelector("#chart-container");
      const canvas = target.querySelector(".dom-ladder-strip");
      const { rows } = canvas.ladder;
      return { rows: rows.map((row) => ({ side: row.side, low: row.low, y: row.y, h: row.height })), height: canvas.height,
        bidY: target.priceToY(99.99), sides: [...new Set(rows.map((row) => row.side))] };
    });
    assert.ok(check.rows.every((row) => row.y + row.h >= 0 && row.y <= check.height), "only rows inside the visible price range");
    assert.ok(!check.rows.some((row) => row.low < 50), "the far level (10.0) is outside the range and not drawn");
    assert.deepEqual(check.sides.sort(), ["ask", "bid"]);
    // Order flow menu toggle (shared with the tool rail).
    await page.locator("#order-flow-menu summary").click();
    const toggle = page.locator('[data-control="toggle-book-depth"]');
    assert.equal(await toggle.getAttribute("aria-pressed"), "true", "on by default");
    await toggle.click();
    await page.waitForFunction(() => !document.querySelector("#chart-container .dom-ladder-strip"));
    await page.waitForFunction(() => /off \(Order flow menu\)/.test(document.querySelector("#chart-depth-status")?.textContent ?? ""));
    assert.equal(await page.locator('[data-control="toggle-dom-ladder"]').getAttribute("aria-pressed"), "false", "the tool rail follows");
    await toggle.click();
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.querySelector("#chart-depth-status")?.dataset.shown === "true");
    // Live view off: nothing drawn, the reason shown.
    await page.locator("#live-chip").click();
    await page.waitForFunction(() => /live view is off/.test(document.querySelector("#chart-depth-status")?.textContent ?? ""));
    assert.equal(await page.locator("#chart-container .dom-ladder-strip:visible").count(), 0);
    assert.ok(requests.every((request) => request.method === "GET"), "nothing is sent to the backend");
  } finally {
    await page.close();
  }
});
