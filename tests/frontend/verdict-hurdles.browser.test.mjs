// #648 Research results in the browser: structured verdict hurdles and the
// code commit. Every API response below is SYNTHETIC (labelled; not real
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

// SYNTHETIC verdicts shaped like GET /api/research/forward/verdicts (C-109 schema 3).
const r = (candidate_id, hurdle, comparator, threshold, value, met, data_set) => ({ candidate_id, hurdle, comparator, threshold, value, met, data_set });
const VERDICTS = {
  items: [{
    verdict_id: "synthetic-old", protocol_id: "spot-walk-forward-prospective", protocol_version: "2", strategy_id: "synthetic-old", strategy_version: "1",
    profile: "PERSONAL_SPOT_RESEARCH", datasets: [{ symbol: "BTCUSDT", timeframe: "1d" }], verdict_status: "FAIL", verdict_reasons: ["SYNTHETIC_REASON_CODE"],
    report_sha256: "a".repeat(64), recorded_at: "2026-11-27T08:59:54Z", hurdles: null, hurdles_unavailable: "SYNTHETIC: imported before C-109v3",
  }],
  protocol_verdicts: [{
    verdict_id: "synthetic-holdout", protocol_id: "spot-trend-holdout", protocol_version: "1", report_kind: "SPOT_TREND_HOLDOUT", profile: "PERSONAL_SPOT_RESEARCH",
    files: [{ symbol: "BTCUSDT", dataset: "spot_4h", data_set: "holdout" }], timeframe: "4h", instruments: ["BTCUSDT"], instruments_by_set: { holdout: ["BTCUSDT"] },
    report_sha256: "b".repeat(64), recorded_at: "2026-12-10T17:53:00Z", code_commit: null, code_commit_note: "not recorded in report", hurdles_unavailable: null,
    hurdles: [
      r("synthetic-a", "MIN_TRADES", ">=", "30", "51", true, "holdout"),
      r("synthetic-a", "PROFIT_FACTOR", ">=", "1.20", "0.5486678828713626997192466362", null, "holdout"),
      r("synthetic-a", "EXPECTANCY_AFTER_COSTS", ">", "0", "-0.001798954364022309485666869697", false, "holdout"),
      r("synthetic-a", "BEATS_CASH", ">", "0", "0.01", true, "holdout"),
      r("synthetic-a", "BEATS_BUY_AND_HOLD", ">", "0", "-0.2", false, "holdout"),
      r("synthetic-a", "PORTFOLIO_MAX_DRAWDOWN", "<=", "0.30", "0.25", true, "holdout"),
      r("synthetic-a", "SYMBOL_MAX_DRAWDOWN", "<=", "0.40", "0.52", false, "holdout"),
    ],
    candidates: [{ candidate_id: "synthetic-a", strategy_id: "synthetic-a", strategy_version: "1", status: "FAIL", reasons: ["NON_POSITIVE_EXPECTANCY_AFTER_COSTS"] }],
  }],
};

test("H1–H3: served hurdle rows (failed first, ✓/✗/not evaluated, 5 then 'Show all'), the fallback for an older import, and the code commit", async () => {
  const { page, requests } = await openDesk({ hash: "#research-results", verdicts: VERDICTS });
  try {
    const rows = page.locator("#research-verdicts tbody tr");
    await rows.first().waitFor();
    const holdout = rows.filter({ hasText: "spot-trend-holdout" });
    const cell = holdout.locator(".hurdle-cell");
    assert.equal(await cell.getAttribute("data-hurdles"), "7");
    const visible = cell.locator(":scope > ul > li");
    assert.equal(await visible.count(), 5, "five shown");
    assert.deepEqual(await visible.evaluateAll((list) => list.map((li) => li.dataset.state)), ["failed", "failed", "failed", "not evaluated", "met"], "failed first");
    assert.equal((await visible.first().innerText()).replace(/\s+/g, " ").trim(), "✗ EXPECTANCY_AFTER_COSTS (holdout) · > 0 · -0.001798954364022309485666869697 · failed", "exactly as served");
    const more = cell.locator("details.hurdle-more");
    assert.equal(await more.locator("summary").innerText(), "Show all 7 hurdles");
    assert.equal(await more.locator("li").first().isVisible(), false);
    await more.locator("summary").click();
    assert.equal(await more.locator("li").count(), 2);
    assert.equal(await more.locator("li").first().isVisible(), true);
    assert.match(await cell.getAttribute("title"), /PROFIT_FACTOR \(holdout\) · >= 1\.20 · 0\.5486678828713626997192466362 · not evaluated/);
    assert.equal(await holdout.locator(".code-commit").innerText(), "code commit: not recorded in report");
    // An older import (no structured hurdles): its reason codes plus the note, never blank.
    const old = rows.filter({ hasText: "synthetic-old" });
    assert.match(await old.locator(".hurdle-cell").innerText(), /SYNTHETIC_REASON_CODE[\s\S]*Hurdles not recorded in this report/);
    assert.equal(await old.locator(".code-commit").innerText(), "Unavailable: needs code_commit in GET /api/research/forward/verdicts");
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "no sideways scroll");
    assert.ok(requests.every((request) => request.method === "GET"), "read only");
  } finally {
    await page.close();
  }
});
