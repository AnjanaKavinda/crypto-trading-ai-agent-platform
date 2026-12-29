// #631 UI Bundle 6 in the browser: the 5b fixes (R0) and the Research
// results view (R1–R4). Every API response, Binance message and record below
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
import { syntheticPage, syntheticSignal } from "./signals-fixture.mjs";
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

async function openDesk({ preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single", served = null, mutate = null, refresh = null, hold = null, research = null, autoRefresh = "off", fresh = false } = {}) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  page.setDefaultTimeout(15_000);
  const requests = [];
  const sockets = [];
  const binance = [];
  await page.addInitScript(([value, frame, mode, auto]) => {
    if (sessionStorage.getItem("seeded")) return;
    if (value) localStorage.setItem("spot-research.desk-preferences.v1", value);
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: frame }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    localStorage.setItem("spot-research.auto-refresh.v1", auto);
    sessionStorage.setItem("seeded", "1");
  }, [preferences ? JSON.stringify(preferences) : null, timeframe, layout, autoRefresh]);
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
      const fixture = createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count, endTime: fresh ? Date.now() : null });
      mutate?.(fixture, url);
      if (hold?.(url)) return hold.wait.then(() => json(fixture));
      return json(fixture);
    }
    if (url.pathname.endsWith("/strategy-markers") && markers) return json(markers(url));
    if (url.pathname === "/api/research/readiness" && served) return json({ served_intervals: { spot: served, futures: ["1h"] } });
    if (url.pathname.endsWith("/refresh") && refresh) return refresh(url, json, request);
    const answer = research?.(url, json);
    if (answer) return answer;
    if (url.pathname.endsWith("/forward/verdicts")) return json({ items: [] });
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
const rangeText = (page) => page.locator("#chart-view-range").innerText();

const intersects = (a, b) => a && b && a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
async function liveBook(page, sockets, { bids, asks }) {
  await page.locator("#live-chip").click();
  await page.waitForFunction(() => ["SYNCING", "LIVE"].includes(document.querySelector("#live-chip").dataset.state));
  const ws = sockets.find((item) => /@depth@100ms/.test(item.url)).ws;
  const send = (data) => ws.send(JSON.stringify({ stream: "synthetic", data }));
  send({ e: "depthUpdate", E: Date.now(), U: 101, u: 102, b: bids, a: asks });
  send({ e: "aggTrade", p: "100.01", q: "3", T: Date.now(), m: false });
  return send;
}

test("R0.1: the DOM power strip never covers a chart (single chart and Bookmap)", async () => {
  const { page, sockets } = await openDesk();
  try {
    await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
    // SYNTHETIC book deep enough for the main chart to keep its ladder.
    await liveBook(page, sockets, { bids: [["99.98", "2"], ["98.2", "1"]], asks: [["100.02", "4"], ["101.8", "1"]] });
    await page.locator("#chart-container .dom-power:not([hidden])").waitFor();
    const [power, plot] = await Promise.all([page.locator("#chart-container .dom-power").boundingBox(), page.locator("#chart-container .lw-root").boundingBox()]);
    assert.equal(intersects(power, plot), false, "the power strip sits outside the plot");
    await page.locator("#chart-container .dom-power [data-control='power-more']").click();
    const opened = await page.locator("#chart-container .dom-power").boundingBox();
    assert.equal(intersects(opened, await page.locator("#chart-container .lw-root").boundingBox()), false, "still outside when expanded");
    await page.locator('#layout-switch [data-layout="panels"]').click();
    await page.locator("#panel-chart-heatmap .bm-toolbar .dom-power").waitFor({ state: "attached" });
    const [bmPower, canvas] = await Promise.all([page.locator("#panel-chart-heatmap .dom-power").boundingBox(), page.locator("#panel-chart-heatmap canvas.bm-canvas").boundingBox()]);
    assert.equal(intersects(bmPower, canvas), false, "the Bookmap's strip is in its toolbar");
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("R0.2: on a wide price range the main chart hides the ladder strip and says 'book ladder: zoom in'", async () => {
  const { page, sockets } = await openDesk();
  try {
    await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
    // SYNTHETIC book of 0.05 USDT on a chart of several USDT: under 10% of the range.
    // (The diff also removes the REST snapshot's 99.5 / 100.5 levels.)
    const send = await liveBook(page, sockets, { bids: [["99.98", "2"], ["99.97", "1"], ["99.5", "0"]], asks: [["100.02", "4"], ["100.5", "0"]] });
    // #660 A5: said once, in the legend's live book depth line (not also above the chart).
    await page.waitForFunction(() => /zoom in/.test(document.querySelector("#chart-depth-status")?.textContent ?? ""));
    assert.match(await page.locator("#chart-depth-status").innerText(), /^Live book depth: zoom in \(the live book spans under 10% of this price range\)$/);
    assert.equal(await page.locator("#chart-ladder-note").count(), 0);
    assert.equal((await page.locator("#chart-container").innerText()).match(/zoom in \(the live book/g).length, 1, "once");
    assert.equal(await page.locator("#chart-container .dom-ladder-strip").count(), 0, "no unreadable hairline strip");
    // A deeper book fits the range again: the ladder comes back.
    send({ e: "depthUpdate", E: Date.now(), U: 103, u: 104, b: [["98.2", "1"]], a: [["101.8", "1"]] });
    await page.locator("#chart-container .dom-ladder-strip").waitFor({ state: "attached" });
    await page.waitForFunction(() => document.querySelector("#chart-depth-status")?.dataset.shown === "true");
    await page.locator("#live-chip").click();
  } finally {
    await page.close();
  }
});

test("R0.3: opening a STALE timeframe with auto-refresh on runs exactly one validated refresh", async () => {
  const refreshes = [];
  const { page } = await openDesk({
    autoRefresh: "on",
    fresh: true,
    // SYNTHETIC: the stored snapshots are STALE; the refresh returns a VALID one.
    mutate: (fixture) => { fixture.data_quality.status = "STALE"; },
    refresh: (url, json, request) => {
      refreshes.push(`${request.method()} ${url.pathname} ${JSON.parse(request.postData()).timeframe}`);
      return json(createSnapshot({ instrumentId: "BTC-USDT-SPOT", symbol: "BTCUSDT", timeframe: JSON.parse(request.postData()).timeframe, count: 60, snapshotId: "00000000-0000-4000-8000-00000000063a", endTime: Date.now() }));
    },
  });
  try {
    await page.waitForFunction(() => /^Data: VALID · fresh · BTC 4h · as of .+$/.test(document.querySelector("#desk-freshness").textContent), null, { timeout: 15000 });
    await page.waitForTimeout(1500);
    assert.deepEqual(refreshes, ["POST /api/research/spot/BTC-USDT-SPOT/refresh 4h"], "one refresh on open, none repeated");
    // Opening another stale timeframe: one refresh for it as well.
    await page.locator('#timeframe-pills [data-timeframe="1h"]').click();
    await page.waitForFunction(() => /^Data: VALID · fresh · BTC 1h · as of .+$/.test(document.querySelector("#desk-freshness").textContent), null, { timeout: 15000 });
    await page.waitForTimeout(1500);
    assert.deepEqual(refreshes.slice(1), ["POST /api/research/spot/BTC-USDT-SPOT/refresh 1h"]);
  } finally {
    await page.close();
  }
});

test("R0.5: the data chip shows 'loading <tf>…' while a timeframe switch loads, not the old state", async () => {
  let release;
  const hold = (url) => url.searchParams.get("timeframe") === "1h";
  hold.wait = new Promise((resolve) => { release = resolve; });
  const { page } = await openDesk({ hold, fresh: true });
  try {
    await page.waitForFunction(() => /^Data: VALID · fresh · BTC 4h · as of .+$/.test(document.querySelector("#desk-freshness").textContent));
    await page.locator('#timeframe-pills [data-timeframe="1h"]').click();
    await page.waitForFunction(() => document.querySelector("#desk-freshness").textContent === "Data: loading 1h…");
    assert.equal(await page.locator("#desk-freshness").getAttribute("data-state"), "loading");
    release();
    await page.waitForFunction(() => /^Data: VALID · fresh · BTC 1h · as of .+$/.test(document.querySelector("#desk-freshness").textContent));
  } finally {
    await page.close();
  }
});

// ---- R1–R4 Research results (SYNTHETIC records shaped like the read APIs) ----
const SHA = (digit) => digit.repeat(64);
const VERDICT_PAGE = {
  items: [{
    verdict_id: "v1", protocol_id: "spot-walk-forward-prospective", protocol_version: "2", strategy_id: "trend-daily-regime", strategy_version: "1",
    profile: "PERSONAL_SPOT_RESEARCH", datasets: [{ symbol: "BTCUSDT", timeframe: "1d", content_sha256: SHA("1") }], verdict_status: "FAIL",
    verdict_reasons: ["SYMBOL_DRAWDOWN_LIMIT_EXCEEDED: SYNTHETIC 41.26%"], development_max_drawdown: "0.25", report_sha256: SHA("a"), recorded_at: "2026-11-27T08:59:54Z",
  }],
  protocol_verdicts: [{
    verdict_id: "g1", protocol_id: "gold-study", protocol_version: "1", profile: "PERSONAL_SPOT_RESEARCH", files: [{ symbol: "PAXGUSDT", dataset: "spot_4h" }],
    timeframe: "4h", instruments: ["PAXGUSDT"], instruments_by_set: { "GU+GD": ["PAXGUSDT"] },
    report_sha256: SHA("b"), recorded_at: "2026-12-10T05:01:51Z",
    candidates: [{ candidate_id: "G2", strategy_id: "donchian-4h-120-60", strategy_version: "1", status: "INCONCLUSIVE", reasons: ["INSUFFICIENT_SAMPLE: SYNTHETIC 5 < 20"] }],
  }],
};
const FORWARD_RECORD = {
  label: "SIMULATED RESEARCH EVIDENCE - NOT AN ORDER", strategy: { strategy_id: "trend-daily-regime", version: 1 }, stage: "FAIL", reason: "HISTORICAL_FAIL",
  signals: { BTCUSDT: [], ETHUSDT: [] }, protocol: { prospective_start: "2026-11-25T00:00:00Z" },
  forward: { closed_trades: 3, expectancy: "-0.0123", max_drawdown: "0.084", review_point: { trades: 20, date: "2027-05-25T00:00:00Z", reached: false } },
  authority: { qualification_authorized: false, approval_authorized: false, execution_authorized: false },
};
const researchApi = ({ verdicts = true, signals = true } = {}) => (url, json) => {
  if (url.pathname === "/api/research/forward/verdicts") return verdicts ? json(VERDICT_PAGE) : json({ code: "FORWARD_STORAGE_UNAVAILABLE" }, 503);
  if (url.pathname === "/api/research/forward/trend-daily-regime") return json(FORWARD_RECORD);
  if (url.pathname === "/api/research/forward/range-reversion-4h") return json({ code: "FORWARD_SNAPSHOT_NOT_VALID" }, 422);
  if (url.pathname === "/api/signals") {
    return signals ? json(syntheticPage([
      syntheticSignal({ strategy_id: "range-reversion-4h", validation_stage: "FAIL", symbol: "BNBUSDT", reason_codes: ["STRATEGY_FAILED_VALIDATION"] }),
      syntheticSignal({ strategy_id: "synthetic-pass", validation_stage: "FORWARD_PASS", side: "BUY", symbol: "ETHUSDT" }),
    ])) : json({ code: "SIGNALS_UNAVAILABLE" }, 503);
  }
  return null;
};

test("R4 + R1: 'Research results' in the main nav; study verdicts newest first, FAIL/INCONCLUSIVE plain, filters, copyable sha", async () => {
  const { page, requests } = await openDesk({ hash: "#research-results", research: researchApi() });
  try {
    assert.deepEqual(await page.locator("#desk-tabs [role=tab]").allTextContents(), ["Today", "Charts", "Strategy lab", "Research results", "My results", "Paper record"]);
    assert.equal(await page.locator("#tab-research-results").getAttribute("aria-selected"), "true");
    const rows = page.locator("#research-verdicts tbody tr");
    await rows.first().waitFor();
    assert.deepEqual(await rows.evaluateAll((list) => list.map((row) => row.dataset.verdict)), ["INCONCLUSIVE", "FAIL"], "newest first, shown as reported");
    assert.match(await rows.nth(0).innerText(), /gold-study v1[\s\S]*G2 · donchian-4h-120-60 v1[\s\S]*Spot · PAXGUSDT[\s\S]*4h[\s\S]*INCONCLUSIVE[\s\S]*INSUFFICIENT_SAMPLE/);
    assert.match(await rows.nth(1).innerText(), /Development max drawdown 25\.00%[\s\S]*aaaaaaaaaaaa…[\s\S]*2026-11-27 08:59 UTC/);
    assert.equal(await rows.nth(1).locator(".sha-copy").getAttribute("title"), SHA("a"), "the full sha on hover and copy");
    await page.locator('[data-control="research-filter-verdict"]').selectOption("FAIL");
    assert.equal(await rows.count(), 1);
    await page.locator('[data-control="research-filter-market"]').selectOption("Futures");
    assert.match(await page.locator("#research-verdicts").innerText(), /No verdict matches these filters/);
    assert.match(await page.locator("#panel-research-results .research-intro").innerText(), /separate track under My results/);
    assert.ok(requests.every((request) => request.method === "GET"), "read-only");
  } finally {
    await page.close();
  }
});

test("R2: one forward card per strategy; served figures, 'Unavailable: needs <API>' for the rest, failures plainly, C2 not served", async () => {
  const { page } = await openDesk({ hash: "#research-results", research: researchApi() });
  try {
    const card = page.locator('#research-forward .forward-card[data-strategy="trend-daily-regime"]');
    await card.waitFor({ timeout: 20000 });
    // #673: the building placeholder ("building… 0 s") has the same data-strategy;
    // read only once every forward card has finished loading.
    await page.waitForFunction(() => document.querySelectorAll("#research-forward .forward-card").length > 0 && !document.querySelector("#research-forward .forward-building"), null, { timeout: 20000 });
    const text = await card.innerText();
    assert.match(text, /SIMULATED research evidence — not an order/);
    assert.match(text, /Stage\s+FAIL — failed its historical study/);
    assert.match(text, /Trades\s+3 of 20 required/);
    assert.match(text, /Expectancy\s+-1\.23% per closed trade, after modelled costs/);
    assert.match(text, /Max drawdown\s+8\.40%/);
    for (const label of ["Months", "Net result after costs", "Last evaluated close", "Time to review \\(estimate\\)"]) {
      assert.match(text, new RegExp(`${label}\\s+Unavailable: needs .+ in GET /api/research/forward/trend-daily-regime`), label);
    }
    assert.match(await page.locator('#research-forward .forward-card[data-strategy="range-reversion-4h"]').innerText(), /FORWARD_SNAPSHOT_NOT_VALID/);
    assert.match(await page.locator('#research-forward .forward-card[data-strategy="ema-cross-1d"]').innerText(), /Unavailable: needs GET \/api\/research\/forward\/ema-cross-1d/);
  } finally {
    await page.close();
  }
});

test("R3: research signals labelled 'research — not proven'; actionable ones shown apart", async () => {
  const { page } = await openDesk({ hash: "#research-results", research: researchApi() });
  try {
    await page.locator("#research-signals .signal-row").first().waitFor();
    const research = page.locator("#research-signals .signal-row.research");
    assert.equal(await research.count(), 1);
    assert.match(await research.first().innerText(), /range-reversion-4h v1[\s\S]*BNBUSDT · 4h[\s\S]*FAIL[\s\S]*STRATEGY_FAILED_VALIDATION[\s\S]*research — not proven/);
    const actionable = page.locator("#research-signals .signal-actionable .signal-row.actionable");
    assert.equal(await actionable.count(), 1, "a distinct actionable table");
    assert.match(await actionable.innerText(), /synthetic-pass v1[\s\S]*BUY[\s\S]*ACTIONABLE — simulated, not an order/);
  } finally {
    await page.close();
  }
});

test("R1/R3 Unavailable state: a failed read says what it needs, nothing is computed in its place", async () => {
  const { page } = await openDesk({ hash: "#research-results", research: researchApi({ verdicts: false, signals: false }) });
  try {
    await page.locator("#research-verdicts .unavailable-note").waitFor();
    assert.match(await page.locator("#research-verdicts").innerText(), /Unavailable: needs GET \/api\/research\/forward\/verdicts — .*FORWARD_STORAGE_UNAVAILABLE/);
    assert.equal(await page.locator("#research-verdicts table").count(), 0);
    await page.locator("#research-signals .unavailable-note").waitFor();
    assert.match(await page.locator("#research-signals").innerText(), /Unavailable: needs GET \/api\/signals/);
  } finally {
    await page.close();
  }
});
