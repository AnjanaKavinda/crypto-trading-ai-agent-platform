// #516 Auto Fibonacci + Wyckoff hints on the desk chart (Single and 3 panels).
// Every API response and candle is SYNTHETIC (no network, not market data):
// the candles are the textbook accumulation shape of fib-wyckoff.test.mjs.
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

// SYNTHETIC closes (see fib-wyckoff.test.mjs): SC 25, AR 30, ST 36, Spring 47, SOS 52, LPS 57.
const CLOSES = [
  ...Array.from({ length: 25 }, (_, index) => 130 - index),
  102, 104, 107, 110, 112, 113, 111, 109, 107, 105, 103, 101.5,
  103, 105, 107, 109, 110, 108, 106, 104, 102, 100.5, 100,
  103, 106, 109, 112, 115, 117, 118, 116, 114, 112.5, 114, 116, 118, 119,
];
const OVERRIDES = { 25: { low: 99, volume: 180 }, 36: { volume: 150 }, 47: { low: 97.5, volume: 120 }, 52: { volume: 300 }, 57: { volume: 90 } };
// #516 fix: SYNTHETIC series for the right-edge swing and crowded phases (see the tests at the end).
const EDGE = {
  closes: [...Array.from({ length: 389 }, () => 100), 100, 95, 90, 85, 80, 90, 100, 110, 120, 115, 110],
  overrides: { 100: { low: 50 } },
};
const CROWDED = {
  closes: [...Array.from({ length: 340 }, () => 130), ...CLOSES],
  overrides: Object.fromEntries(Object.entries(OVERRIDES).map(([index, value]) => [Number(index) + 340, value])),
};
function syntheticSnapshot(instrumentId, symbol, series = { closes: CLOSES, overrides: OVERRIDES }) {
  const { closes: CLOSES, overrides: OVERRIDES } = series;
  const snapshot = createSnapshot({ instrumentId, symbol, timeframe: "1h", count: CLOSES.length });
  snapshot.candles.forEach((candle, index) => {
    const close = CLOSES[index];
    const open = index === 0 ? close : CLOSES[index - 1];
    const up = close >= open;
    const values = { open, close, high: Math.max(open, close) + (up ? 0.3 : 0.1), low: Math.min(open, close) - (up ? 0.1 : 0.3), volume: 100, ...OVERRIDES[index] };
    for (const key of Object.keys(values)) candle.metrics[key].value = String(Number(values[key].toFixed(4)));
  });
  return snapshot;
}

// SYNTHETIC OF2 research body for the Futures chart, from the same closes.
function futuresBody(symbol, mark = false) {
  const spot = syntheticSnapshot("BTC-USDT-SPOT", "BTCUSDT").candles;
  const perp = spot.map((candle) => ({ open_time: candle.open_time, close_time: candle.close_time,
    ...Object.fromEntries(["open", "high", "low", "close", "volume"].map((key) => [key, candle.metrics[key].value])) }));
  return {
    label: "RESEARCH DATA - NOT CURRENT MARKET DATA - NOT AN ORDER", symbol, market: "usdm", research_only: true, temporal_context: "RESEARCH_SNAPSHOT", interval: "1h",
    window: { start: perp[0].open_time, end: perp.at(-1).close_time, limit: 500 }, perp_candles: perp,
    premium_index: perp.map((candle) => ({ ...candle, open: "0.0001", high: "0.0002", low: "0.00005", close: "0.00012", volume: "0" })),
    funding: [], funding_interval_ms: 8 * 3_600_000, mark_candles: mark ? perp : null, mark_unavailable_reason: mark ? null : "MARK_FILE_NOT_FETCHED",
    provenance: ["klines", "premium", "funding"].map((dataset) => ({ dataset, interval: "1h", venue: "BINANCE-USDM", fetched_at: "2026-12-18T00:00:00Z" })),
    order_flow: { recorded: false, reason: "SYNTHETIC" }, authority: { qualification_authorized: false, approval_authorized: false, execution_authorized: false },
  };
}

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

async function openDesk({ visible, layout = "single", width = 1440, height = 900, settings = {}, series = { closes: CLOSES, overrides: OVERRIDES }, mark = false }) {
  const page = await browser.newPage({ viewport: { width, height } });
  page.setDefaultTimeout(15_000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.addInitScript(([value, mode]) => {
    if (sessionStorage.getItem("seeded")) return;
    localStorage.setItem("spot-research.desk-market.v1", "spot");
    localStorage.setItem("spot-research.auto-refresh.v1", "off");
    localStorage.setItem("spot-research.desk-preferences.v1", value);
    localStorage.setItem("spot-research.desk-selection.v1", JSON.stringify({ instrumentId: "BTC-USDT-SPOT", timeframe: "1h" }));
    localStorage.setItem("spot-research.desk-layout.v1", JSON.stringify({ layout: mode, maximised: null }));
    sessionStorage.setItem("seeded", "1");
  }, [JSON.stringify({ mode: "pro", visible, volume: true, signals: false, studySettings: settings }), layout]);
  await page.route(`${API}/**`, (route) => {
    const url = new URL(route.request().url());
    const json = (body, status = 200) => route.fulfill({ status, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: JSON.stringify(body) });
    if (url.pathname.endsWith("/symbols")) {
      return json({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: [{ instrument_id: "BTC-USDT-SPOT", symbol: "BTCUSDT", venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" }] });
    }
    if (url.pathname.endsWith("/candles")) return json(syntheticSnapshot("BTC-USDT-SPOT", "BTCUSDT", series));
    if (url.pathname.endsWith("/forward/verdicts")) return json({ items: [] });
    if (/^\/api\/research\/futures\/[A-Z]+USDT$/.test(url.pathname) && url.searchParams.get("interval") === "1h") return json(futuresBody(url.pathname.split("/").at(-1), mark));
    return json({ code: "FORWARD_STRATEGY_NOT_REGISTERED" }, 404);
  });
  await page.routeWebSocket(/stream\.binance\.com/, () => {});
  await page.route(/^https:\/\/f?api\.binance\.com\//, (route) => route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" }, body: "[]" }));
  await page.goto(`${origin}/#charts`);
  await page.waitForFunction((count) => document.querySelector("#chart-container")?.chartModel?.bars?.length === count, series.closes.length);
  return { page, errors };
}

// What the hint layer drew on the main chart, with each label's right edge against the plot.
const hints = async (page) => {
  // The overlay is redrawn once the chart has its size: wait for a sized price pane.
  await page.waitForFunction(() => {
    const rect = document.querySelector('#chart-container .chart-overlay clipPath[id^="price-pane-clip"] rect');
    const first = document.querySelector("#chart-container .smc-overlay line");
    return Number(rect?.getAttribute("height")) > 200 && (!first || Number(first.getAttribute("y1")) > 20);
  });
  return page.evaluate(() => {
  const svg = document.querySelector("#chart-container .chart-overlay");
  const plot = Number(svg.querySelector('clipPath[id^="price-pane-clip"] rect').getAttribute("width"));
  const all = (selector) => [...svg.querySelectorAll(`.smc-overlay ${selector}`)];
  const right = (node) => { const box = node.getBBox(); return box.x + box.width; };
  return {
    plot,
    levels: all("text.auto-fib-level").map((node) => node.textContent),
    lines: all("line.auto-fib-level").length,
    labelYs: all("text.auto-fib-level, text.auto-fib-zone").map((node) => Number(node.getAttribute("y"))),
    zone: all("rect.auto-fib-zone").length,
    zoneLabel: all("text.auto-fib-zone").map((node) => node.textContent),
    tags: all(".wyckoff-tag").map((node) => [node.dataset.hint, node.querySelector("title").textContent]),
    range: all("rect.wyckoff-range").length,
    rangeLabel: all("text.wyckoff-range").map((node) => node.textContent),
    phases: all("text.wyckoff-phase").map((node) => node.textContent),
    maxRight: Math.max(...all("text.hint-label, .wyckoff-tag").map(right)),
    legend: [...document.querySelectorAll("#chart-container .legend-study")].map((node) => node.textContent),
  };
  });
};

test("off by default; on: Auto Fib levels, zone and Wyckoff labels with rule tooltips, inside the plot, legend in the dialog row", async () => {
  const off = await openDesk({ visible: ["smc-liquidity"] });
  try {
    assert.equal(await off.page.locator("#chart-container .smc-overlay .smc-liquidity").count() > 0, true, "SMC swing liquidity still draws as before");
    assert.equal(await off.page.locator("#chart-container .hint-label, #chart-container .wyckoff-tag").count(), 0, "nothing drawn unless added");
  } finally {
    await off.page.close();
  }
  const { page, errors } = await openDesk({ visible: ["auto-fib", "wyckoff"] });
  try {
    const drawn = await hints(page);
    // Seven teal lines always; a price label wherever it fits without overlapping another.
    assert.equal(drawn.lines, 7);
    const all = ["0.0% 112.20", "23.6% 113.64", "38.2% 114.53", "50.0% 115.25", "61.8% 115.97", "78.6% 116.99", "100.0% 118.30"];
    assert.ok(drawn.levels.length >= 4 && drawn.levels.every((text) => all.includes(text)), drawn.levels.join(" | "));
    assert.equal(drawn.levels[0], "0.0% 112.20");
    const ys = [...drawn.labelYs].sort((a, b) => a - b);
    assert.ok(ys.every((y, index) => index === 0 || y - ys[index - 1] >= 11), `labels do not overlap: ${ys}`);
    assert.equal(drawn.zone, 1);
    assert.deepEqual(drawn.tags.map(([code]) => code), ["SC", "AR", "ST", "Spring", "SOS", "LPS"]);
    assert.match(drawn.tags[0][1], /^SC — Selling climax: .*\nCandle: \d{4}-\d\d-\d\d \d\d:\d\d UTC\nHint — not validated\.$/s);
    assert.deepEqual([drawn.range, drawn.rangeLabel], [1, ["Trading range (possible accumulation)"]]);
    assert.deepEqual(drawn.phases, ["phase A", "phase B", "phase C", "phase D", "phase E"]);
    assert.ok(drawn.maxRight <= drawn.plot - 50, `labels stay left of the price-axis tags (${drawn.maxRight} of ${drawn.plot})`);
    assert.ok(drawn.legend.some((text) => /Auto Fibonacci.*last swing 118\.30 → 112\.20/.test(text)), drawn.legend.join(" | "));
    assert.ok(drawn.legend.some((text) => /Wyckoff events \(hints\).*possible accumulation · hints, not validated/.test(text)));
    // The tooltip is reachable by keyboard too (focusable, labelled).
    assert.match(await page.locator("#chart-container .wyckoff-tag").first().getAttribute("aria-label"), /^SC — Selling climax/);

    // The plain-words legend lives in the indicator's row (not a new panel).
    await page.locator("#indicators-button").click();
    const row = page.locator('#indicators-rows .indicator-row[data-row="wyckoff"]');
    await row.locator('[data-control="legend-wyckoff"] summary').click();
    assert.match(await row.locator('[data-control="legend-wyckoff"]').innerText(), /SC \/ BC[\s\S]*Spring \/ UTAD[\s\S]*Phases A–E[\s\S]*not validated/);
    assert.equal(await page.locator('#indicators-rows .indicator-row[data-row="auto-fib"] [data-control^="legend-"]').count(), 0);
    await page.keyboard.press("Escape");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("settings: extensions on, zone off, phases off at 1570 px", async () => {
  const { page, errors } = await openDesk({ visible: ["auto-fib", "wyckoff"], width: 1570,
    settings: { "auto-fib": { zone: "off", extensions: "on" }, wyckoff: { phases: "off" } } });
  try {
    const drawn = await hints(page);
    assert.equal(drawn.lines, 9);
    assert.ok(drawn.levels.includes("161.8% 122.07"), drawn.levels.join(" | "));
    assert.equal(drawn.zone, 0);
    assert.deepEqual(drawn.phases, []);
    assert.deepEqual(drawn.tags.map(([code]) => code), ["SC", "AR", "ST", "Spring", "SOS", "LPS"]);
    assert.ok(drawn.maxRight <= drawn.plot - 50);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

// Every panel's box in the 3-panel layout, to compare with the hints on and off.
const panelBoxes = (page) => page.evaluate(() => [...document.querySelectorAll(".desk-panel, .chart-card, .desk-header, .dom-ladder-card, [data-panel]")]
  .map((node) => { const box = node.getBoundingClientRect(); return [node.className || node.dataset.panel, box.x, box.y, box.width, box.height].join(" "); }));

test("3 panels at 1570 px: hints on change no panel position or size; Single then draws them on the price chart", async () => {
  const before = await openDesk({ visible: ["smc-liquidity"], layout: "panels", width: 1570 });
  let off;
  try {
    await before.page.waitForTimeout(500);
    off = await panelBoxes(before.page);
  } finally {
    await before.page.close();
  }
  const { page, errors } = await openDesk({ visible: ["smc-liquidity", "auto-fib", "wyckoff"], layout: "panels", width: 1570 });
  try {
    await page.waitForTimeout(500);
    assert.ok(off.length > 3, off.join(" | "));
    assert.deepEqual(await panelBoxes(page), off, "every panel keeps its exact position and size");
    await page.getByRole("button", { name: "Single", exact: true }).click();
    await page.waitForFunction(() => document.querySelectorAll("#chart-container .smc-overlay .wyckoff-tag").length === 6);
    assert.equal((await hints(page)).lines, 7);
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("Futures: the same hints draw on the research candles and are listed in the legend", async () => {
  const { page, errors } = await openDesk({ visible: ["auto-fib", "wyckoff"] });
  try {
    await page.locator('#of-market [data-market="futures"]').click();
    await page.waitForFunction(() => document.querySelector("#symbol-button")?.innerText.includes("PERP")
      && document.querySelectorAll("#chart-container .smc-overlay .wyckoff-tag").length === 6);
    const drawn = await hints(page);
    assert.equal(drawn.lines, 7);
    assert.deepEqual(drawn.tags.map(([code]) => code), ["SC", "AR", "ST", "Spring", "SOS", "LPS"]);
    assert.ok(drawn.legend.some((text) => /Auto Fibonacci.*last swing/.test(text)), drawn.legend.join(" | "));
    assert.ok(drawn.legend.some((text) => /Wyckoff events \(hints\).*possible accumulation/.test(text)));
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

// What the Auto Fib lines span, and where each drawn phase label sits.
const geometry = (page) => page.evaluate(() => {
  const svg = document.querySelector("#chart-container .chart-overlay");
  return {
    lines: [...svg.querySelectorAll(".smc-overlay line.auto-fib-level")].map((node) => [Number(node.getAttribute("x1")), Number(node.getAttribute("x2"))]),
    phaseXs: [...svg.querySelectorAll(".smc-overlay text.wyckoff-phase")].map((node) => Number(node.getAttribute("x"))),
  };
});

test("a swing that starts in the last candles still draws every Fib line and price label left of the price tags", async () => {
  for (const extensions of ["off", "on"]) {
    const { page, errors } = await openDesk({ visible: ["auto-fib"], width: 1570, series: EDGE, settings: { "auto-fib": { zone: "off", extensions } } });
    try {
      const drawn = await hints(page);
      const percents = ["0.0%", "23.6%", "38.2%", "50.0%", "61.8%", "78.6%", "100.0%", ...(extensions === "on" ? ["127.2%", "161.8%"] : [])];
      assert.equal(drawn.lines, percents.length, extensions);
      assert.deepEqual(drawn.levels.map((text) => text.split(" ")[0]), percents, drawn.levels.join(" | "));
      assert.ok(drawn.maxRight <= drawn.plot - 50, `labels stay left of the price-axis tags (${drawn.maxRight} of ${drawn.plot})`);
      const { lines } = await geometry(page);
      assert.ok(lines.every(([x1, x2]) => x2 - x1 >= 80 && x2 <= drawn.plot - 50), JSON.stringify(lines));
      assert.deepEqual(errors, []);
    } finally {
      await page.close();
    }
  }
});

test("crowded phases: a phase label that would overlap the previous one is skipped; every event label keeps its tooltip", async () => {
  const { page, errors } = await openDesk({ visible: ["wyckoff"], width: 1570, series: CROWDED });
  try {
    const drawn = await hints(page);
    assert.deepEqual(drawn.tags.map(([code]) => code), ["SC", "AR", "ST", "Spring", "SOS", "LPS"]);
    assert.ok(drawn.tags.every(([, title]) => /Hint — not validated\.$/.test(title)));
    const all = ["phase A", "phase B", "phase C", "phase D", "phase E"];
    assert.equal(drawn.phases[0], "phase A");
    assert.ok(drawn.phases.length < all.length && drawn.phases.every((text, index) => index === 0 || all.indexOf(text) > all.indexOf(drawn.phases[index - 1])), drawn.phases.join(" | "));
    const { phaseXs } = await geometry(page);
    assert.ok(phaseXs.every((x, index) => index === 0 || x - phaseXs[index - 1] >= 50), JSON.stringify(phaseXs));
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("Futures with the mark line: hint labels and lines end left of the wide \"Mark (research)\" price tag", async () => {
  const { page, errors } = await openDesk({ visible: ["auto-fib"], width: 1570, mark: true });
  try {
    await page.locator('#of-market [data-market="futures"]').click();
    await page.waitForFunction(() => document.querySelector("#symbol-button")?.innerText.includes("PERP")
      && document.querySelectorAll("#chart-container .smc-overlay line.auto-fib-level").length === 7);
    const drawn = await hints(page);
    const clear = "Mark (research)".length * 7 + 16;
    assert.ok(drawn.maxRight <= drawn.plot - clear + 1, `labels clear the Mark tag (${drawn.maxRight} of ${drawn.plot})`);
    const { lines } = await geometry(page);
    assert.ok(lines.every(([, x2]) => x2 <= drawn.plot - clear), JSON.stringify(lines));
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});

test("Swing setting (owner-answer:auto-fib-major-swing): Recent by default; Major redraws from the major leg and the legend chip names it", async () => {
  const { page, errors } = await openDesk({ visible: ["auto-fib"], width: 1570 });
  try {
    const before = await hints(page);
    assert.ok(before.legend.some((text) => /Auto Fibonacci.*last swing 118\.30 → 112\.20/.test(text)), before.legend.join(" | "));
    await page.locator("#indicators-button").click();
    await page.locator('#indicators-rows .indicator-row[data-row="auto-fib"] .study-settings > summary').click();
    const select = page.locator('[data-control="setting-auto-fib-swing"]');
    assert.equal(await select.inputValue(), "Recent");
    assert.deepEqual(await select.locator("option").allTextContents(), ["Recent", "Major"]);
    assert.match(await select.evaluate((node) => node.closest("label").title), /Major: the latest confirmed swing \(same swing rule\) at least 5 × ATR\(14\)/);
    await select.selectOption("Major");
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => [...document.querySelectorAll("#chart-container .legend-study")].some((node) => /major swing/.test(node.textContent)));
    const drawn = await hints(page);
    assert.equal(drawn.lines, 7);
    const legend = drawn.legend.find((text) => /Auto Fibonacci/.test(text));
    assert.match(legend, /major swing [\d.]+ → [\d.]+/);
    assert.notEqual(legend, before.legend.find((text) => /Auto Fibonacci/.test(text)));
    assert.equal(JSON.parse(await page.evaluate(() => localStorage.getItem("spot-research.desk-preferences.v1"))).studySettings["auto-fib"].swing, "Major");
    assert.deepEqual(errors, []);
  } finally {
    await page.close();
  }
});
