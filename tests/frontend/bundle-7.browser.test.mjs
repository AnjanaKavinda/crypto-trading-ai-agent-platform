// #635 UI Bundle 7 in the browser: chart readability (C1–C4, C8, C9) and the
// Research results fixes (C5, C6). Every API response, Binance message and
// record below is SYNTHETIC (labelled; not market data or real results).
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

async function openDesk({ preferences, timeframe = "4h", count = 60, hash = "#charts", markers = null, layout = "single", served = null, mutate = null, refresh = null, hold = null, research = null, autoRefresh = "off", width = 1440 } = {}) {
  const page = await browser.newPage({ viewport: { width, height: 900 } });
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
      const fixture = createSnapshot({ instrumentId, symbol: COINS.find(([id]) => id === instrumentId)[1], timeframe: url.searchParams.get("timeframe"), count });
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

test("C1: the legend opens expanded and shows each series' latest value without hovering, the hovered candle's while hovering", async () => {
  const { page } = await openDesk({ preferences: { mode: "pro", visible: ["ema-20", "bollinger-bands-20"], signals: false }, count: 120 });
  try {
    await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
    const body = page.locator("#chart-container .legend-body");
    assert.equal(await body.isVisible(), true, "expanded by default");
    assert.equal(await page.locator("#chart-container").getAttribute("data-legend-mode"), "latest");
    const model = await chartModel(page);
    const latest = (className) => model.overlays.find((item) => item.className === className).data.filter((point) => "value" in point).at(-1).value;
    const ema = page.locator('#chart-container .legend-value[data-series="ema-20"]');
    assert.notEqual(await ema.innerText(), "—", "a value without hovering");
    assert.equal(Number((await ema.innerText()).replace(/,/g, "")).toFixed(2), latest("ema-20").toFixed(2));
    assert.notEqual(await page.locator('#chart-container .legend-value[data-series="bollinger-upper"]').innerText(), "—");
    // Hovering an earlier candle shows that candle's value.
    const stage = page.locator("#chart-container .lw-stage");
    const box = await stage.boundingBox();
    await page.mouse.move(box.x + box.width * 0.4, box.y + box.height * 0.3);
    await page.waitForFunction(() => document.querySelector("#chart-container").dataset.legendMode === "hover");
    const index = Number(await page.locator("#chart-container").getAttribute("data-inspected-index"));
    const time = model.bars[index].time;
    const hovered = model.overlays.find((item) => item.className === "ema-20").data.find((point) => point.time === time);
    assert.equal(Number((await ema.innerText()).replace(/,/g, "")).toFixed(2), hovered.value.toFixed(2));
    // Leaving the chart returns to the latest values.
    await page.mouse.move(2, 2);
    await page.waitForFunction(() => document.querySelector("#chart-container").dataset.legendMode === "latest");
    assert.equal(Number((await ema.innerText()).replace(/,/g, "")).toFixed(2), latest("ema-20").toFixed(2));
  } finally {
    await page.close();
  }
});

test("C2: every price-pane overlay carries its short name for the axis label", async () => {
  const { page } = await openDesk({ preferences: { mode: "pro", visible: ["ema-20", "bollinger-bands-20", "vwap"], signals: false }, timeframe: "1h", count: 120 });
  try {
    await page.locator("#chart-container[data-engine] .lw-root canvas").first().waitFor();
    await page.waitForFunction(() => document.querySelector("#chart-container").chartModel?.overlays.length >= 5);
    const model = await chartModel(page);
    const titles = Object.fromEntries(model.overlays.map((item) => [item.className, item.axisTitle]));
    assert.deepEqual(titles, { "ema-20": "EMA20", "bollinger-upper": "BB↑", "bollinger-middle": "BB mid", "bollinger-lower": "BB↓", "spot-vwap-line": "VWAP" });
  } finally {
    await page.close();
  }
});

test("C3: the drawn Bollinger Bands share one hue (dashed bands, dotted mid); a saved width still applies", async () => {
  const { page } = await openDesk({ preferences: { mode: "pro", visible: ["bollinger-bands-20"], signals: false, studyWidths: { "bollinger-bands-20": 3 } }, count: 120 });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container").chartModel?.overlays.length === 3);
    const model = await chartModel(page);
    const style = Object.fromEntries(model.overlays.map((item) => [item.className, [item.color, item.lineStyle, item.width]]));
    assert.deepEqual(style, { "bollinger-upper": ["#a5b4fc", "dashed", 3], "bollinger-middle": ["#a5b4fc", "dotted", 3], "bollinger-lower": ["#a5b4fc", "dashed", 3] });
  } finally {
    await page.close();
  }
});

test("C4 + C9: a fresh desk (Beginner defaults) draws two overlays plus Volume and never EMA 500", async () => {
  const { page } = await openDesk({ timeframe: "1h", count: 501 });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container").chartModel?.overlays.length > 0);
    const model = await chartModel(page);
    assert.deepEqual(model.overlays.map((item) => item.className), ["ema-20", "ema-50"]);
    assert.deepEqual(model.panes.map((pane) => pane.id), ["volume"]);
    assert.equal(model.overlays.some((item) => item.className === "ema-500"), false, "EMA 500 is not drawn by default");
  } finally {
    await page.close();
  }
});

// ---- C5–C6 Research results (SYNTHETIC records shaped like the read APIs) ----
const SHA = (digit) => digit.repeat(64);
const LONG_HURDLES = [
  "GU: BONFERRONI_BOOTSTRAP_LOWER_BOUND_NOT_ABOVE_ZERO_SYNTHETIC",
  "SYMBOL_DRAWDOWN_LIMIT_EXCEEDED: SYNTHETIC_BNBUSDT 41.26%",
  "DOES_NOT_BEAT_BUY_AND_HOLD_RISK_ADJUSTED_SYNTHETIC",
];
const LONG_VERDICTS = {
  items: [{
    verdict_id: "v1", protocol_id: "spot-walk-forward-prospective", protocol_version: "2", strategy_id: "trend-daily-regime", strategy_version: "1",
    profile: "PERSONAL_SPOT_RESEARCH", datasets: ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT"].map((symbol) => ({ symbol, timeframe: "1d", content_sha256: SHA("1") })),
    verdict_status: "FAIL", verdict_reasons: LONG_HURDLES, development_max_drawdown: "0.2969", report_sha256: SHA("a"), recorded_at: "2026-11-27T08:59:54Z",
    // An import from before C-109 schema 3 (#648): no hurdle rows, reasons only.
    hurdles: null, hurdles_unavailable: "SYNTHETIC: imported before C-109v3",
  }],
  protocol_verdicts: [],
};

test("C5: long 'Key hurdles' wrap inside their cell: no truncation, no sideways scroll, full text on hover", async () => {
  const research = (url, json) => (url.pathname === "/api/research/forward/verdicts" ? json(LONG_VERDICTS) : null);
  for (const width of [1280, 900]) {
    const { page } = await openDesk({ hash: "#research-results", research, width });
    try {
      const cell = page.locator("#research-verdicts tbody tr .hurdle-cell").first();
      await cell.waitFor();
      assert.deepEqual(await cell.locator("li").allTextContents(), [...LONG_HURDLES, "Development max drawdown 29.69%"], "the full text, unchanged");
      assert.equal(await cell.getAttribute("title"), [...LONG_HURDLES, "Development max drawdown 29.69%", "Hurdles not recorded in this report"].join("\n"), "full text on hover");
      const sizes = await page.evaluate(() => {
        const wrap = document.querySelector("#research-verdicts .research-table-wrap");
        const cellNode = document.querySelector("#research-verdicts .hurdle-cell");
        return { page: [document.documentElement.scrollWidth, document.documentElement.clientWidth], wrap: [wrap.scrollWidth, wrap.clientWidth], cell: [cellNode.scrollWidth, cellNode.clientWidth] };
      });
      assert.ok(sizes.page[0] <= sizes.page[1], `${width}px: no sideways page scroll ${sizes.page}`);
      assert.ok(sizes.wrap[0] <= sizes.wrap[1], `${width}px: the table fits its card ${sizes.wrap}`);
      assert.ok(sizes.cell[0] <= sizes.cell[1], `${width}px: hurdles wrap inside the cell ${sizes.cell}`);
    } finally {
      await page.close();
    }
  }
});

const FORWARD_RECORD = {
  label: "SIMULATED RESEARCH EVIDENCE - NOT AN ORDER", strategy: { strategy_id: "trend-daily-regime", version: 1 }, stage: "FAIL", reason: "HISTORICAL_FAIL",
  signals: { BTCUSDT: [] }, protocol: { prospective_start: "2026-11-25T00:00:00Z" },
  forward: { closed_trades: 3, expectancy: "-0.0123", max_drawdown: "0.084", review_point: { trades: 20, date: "2027-05-25T00:00:00Z", reached: false } },
  authority: { qualification_authorized: false, approval_authorized: false, execution_authorized: false },
};

test("C6: each forward card shows its own progress ('building… N s') until its record arrives (synthetic, held response)", async () => {
  let release;
  const held = new Promise((resolve) => { release = resolve; });
  const research = (url, json) => {
    if (url.pathname === "/api/research/forward/trend-daily-regime") return held.then(() => json(FORWARD_RECORD));
    if (url.pathname === "/api/research/forward/range-reversion-4h") return json({ code: "FORWARD_SNAPSHOT_NOT_VALID" }, 422);
    return null;
  };
  const { page } = await openDesk({ hash: "#research-results", research });
  try {
    // The fast strategy's card is final while the other one is still building.
    const failed = page.locator('#research-forward .forward-card[data-strategy="range-reversion-4h"]');
    await page.waitForFunction(() => document.querySelector('#research-forward .forward-card[data-strategy="range-reversion-4h"]')?.dataset.state === "failed");
    assert.match(await failed.innerText(), /FORWARD_SNAPSHOT_NOT_VALID/);
    const building = page.locator('#research-forward .forward-card[data-strategy="trend-daily-regime"]');
    assert.equal(await building.getAttribute("data-state"), "building");
    assert.equal(await building.getAttribute("aria-busy"), "true");
    await page.waitForFunction(() => /building… [2-9] s/.test(document.querySelector('[data-control="research-forward-progress-trend-daily-regime"]')?.textContent ?? ""));
    assert.equal(await page.locator('[data-control="research-forward-reload"]').isDisabled(), true, "no second read while building");
    release();
    await page.waitForFunction(() => document.querySelector('#research-forward .forward-card[data-strategy="trend-daily-regime"]')?.dataset.stage === "FAIL");
    assert.match(await building.innerText(), /Trades\s+3 of 20 required/);
    assert.equal(await page.locator("#research-forward .forward-building").count(), 0);
    assert.equal(await page.locator('[data-control="research-forward-reload"]').isDisabled(), false);
  } finally {
    release();
    await page.close();
  }
});

test("C9: EMA 500 chosen on a 501-candle snapshot is labelled 'warming up — limited history' and not drawn as a normal line", async () => {
  const { page } = await openDesk({ preferences: { mode: "pro", visible: ["ema-20", "ema-500"], signals: false }, timeframe: "1h", count: 501 });
  try {
    await page.waitForFunction(() => document.querySelector("#chart-container").chartModel?.overlays.length === 2);
    const model = await chartModel(page);
    const values = (className) => model.overlays.find((item) => item.className === className).data.filter((point) => "value" in point).length;
    assert.equal(values("ema-500"), 0, "no EMA 500 points before 3 × 500 candles");
    assert.ok(values("ema-20") > 400, "EMA 20 is drawn as usual");
    assert.equal(model.overlays.find((item) => item.className === "ema-500").note, "warming up — limited history");
    const note = page.locator('#chart-container .legend-warmup[data-series="ema-500"]');
    assert.equal(await note.innerText(), "warming up — limited history");
    assert.equal(await page.locator('#chart-container .legend-warmup[data-series="ema-20"]').count(), 0);
  } finally {
    await page.close();
  }
});
