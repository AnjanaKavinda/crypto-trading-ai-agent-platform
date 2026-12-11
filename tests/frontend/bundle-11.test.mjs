// #667 UI Bundle 11: pure rules. Every input below is SYNTHETIC (labelled;
// not market data or real results). No network.
import assert from "node:assert/strict";
import test from "node:test";
import { drawFootprint, footprintAutoStep, FOOTPRINT_MIN_ROW_PX, FOOTPRINT_MAX_ROWS } from "../../apps/web/src/panel-layers.mjs";
import { AUTO_ROW_PX, autoGroupMultiple, heatReference, nextHeatReference } from "../../apps/web/src/bookmap-data.mjs";
import { BUBBLE_MAX_PX, BUBBLE_MIN_PX, bubbleMaxPx, bubbleSize, mergeOverlappingBubbles } from "../../apps/web/src/bookmap-view.mjs";
import { rampTable } from "../../apps/web/src/bookmap-panel.mjs";
import { ALREADY_RUNNING_RETRY_MS, ALREADY_RUNNING_TEXT, createAutoRefresh } from "../../apps/web/src/auto-refresh.mjs";
import { LIVE_INDICATOR_NOTE, liveIndicatorExtension, realizedVolatility, researchIndicators } from "../../apps/web/src/research-indicators.mjs";

// ---------- M8: footprint rows readable (regression from #665 B5) ----------
function fakeDocument() {
  const make = (tag) => ({ tag, attributes: {}, children: [], textContent: "",
    setAttribute(key, value) { this.attributes[key] = value; },
    append(...items) { this.children.push(...items); },
    prepend(...items) { this.children.unshift(...items); },
    get dataset() { return this.attributes; } });
  return { createElementNS: (_, tag) => make(tag), make };
}
const all = (node) => [node, ...node.children.flatMap(all)];

test("M8 Auto rows: the finest step with rows ≥ 14 px at the current zoom; ≤ 40 rows per candle is a bound, not a target", () => {
  // SYNTHETIC: a 1h candle that moved 420 USDT; 300 px show 1,200 USDT (0.25 px per USDT).
  const step = footprintAutoStep([420], 1200, 0.25);
  assert.ok(step * 0.25 >= FOOTPRINT_MIN_ROW_PX, `${step} USDT rows are ${step * 0.25} px`);
  assert.ok(step * 0.25 < FOOTPRINT_MIN_ROW_PX * 2.5, "the finest such step (1-2-2.5-5)");
  // Zoom in (more px per USDT): finer rows; zoom out: coarser.
  assert.ok(footprintAutoStep([420], 300, 1) < step);
  assert.ok(footprintAutoStep([420], 4800, 0.0625) > step);
  // Zoomed far in, the row bound stops it: at most FOOTPRINT_MAX_ROWS rows on the widest candle.
  assert.ok(420 / footprintAutoStep([420], 10, 30) <= FOOTPRINT_MAX_ROWS);
  assert.ok(footprintAutoStep([], 600, 0.5) * 0.5 >= FOOTPRINT_MIN_ROW_PX, "no traded candle: the pixel rule alone");
});

test("M8 regression: a synthetic 1h candle at the default footprint zoom shows bid × ask on every row, inside its own slot", () => {
  // SYNTHETIC geometry of the default footprint view (about 12 candles in a ~760 px plot; 330 px price pane).
  const document = fakeDocument();
  const svg = document.make("svg");
  const HOUR = 3_600_000;
  const T0 = Date.UTC(2026, 11, 11, 8);
  const candle = (index, low, high) => ({ source: { open_time: new Date(T0 + index * HOUR).toISOString(), close_time: new Date(T0 + (index + 1) * HOUR - 1).toISOString(), live: true },
    values: { open: { numeric: low + 40 }, close: { numeric: high - 40 }, high: { numeric: high }, low: { numeric: low } } });
  const candles = Array.from({ length: 12 }, (_, index) => candle(index, 90_000 + index * 20, 90_420 + index * 20));
  const spacing = 62;
  const priceMin = 89_900;
  const priceMax = 90_900;
  const priceHeight = 330;
  const priceY = (price) => ((priceMax - price) / (priceMax - priceMin)) * priceHeight;
  const g = { svg, candles, allCandles: candles, spacing, left: 0, plotWidth: 760, priceTop: 0, priceHeight, priceMin, priceMax,
    xOf: (index) => 31 + index * spacing, priceY, timeX: (ms) => 31 + ((ms - T0) / HOUR) * spacing };
  // Trades at every USDT across the last candle's 420 USDT range.
  const last = candles.at(-1);
  const cells = new Map();
  for (let price = last.values.low.numeric; price <= last.values.high.numeric; price += 1) cells.set(String(price), { bid: 0.4, ask: 0.7 });
  drawFootprint(document, g, { connectedAt: T0 - 1, footprint: new Map([[Date.parse(last.source.open_time), cells]]) }, { step: "auto" });
  const nodes = all(svg);
  const rects = nodes.filter((node) => /footprint-cell/.test(node.attributes.class ?? ""));
  const texts = nodes.filter((node) => node.attributes.class === "footprint-text");
  assert.ok(rects.length >= 5, `${rects.length} rows`);
  assert.equal(texts.length, rects.length, "a bid × ask number on every row");
  assert.ok(rects.every((rect) => Number(rect.attributes.height) >= FOOTPRINT_MIN_ROW_PX - 1.5), "rows tall enough for the numbers");
  const center = g.xOf(11);
  for (const rect of rects) {
    const x = Number(rect.attributes.x);
    assert.ok(x >= center - spacing / 2 && x + Number(rect.attributes.width) <= center + spacing / 2, `cells inside the candle's slot: ${x}–${x + Number(rect.attributes.width)} vs ${center} ± ${spacing / 2}`);
  }
});

// ---------- M1: Bookmap heat (regression from #663 K7) ----------
test("M1 Auto grouping: whole base rows so a row is 2–4 px at the range on screen; 1× when rows are already tall", () => {
  // SYNTHETIC: BTC base row 1 USDT; 360 px show 270 USDT (1.33 px per row, the measured #663 case).
  const multiple = autoGroupMultiple(1, 270, 360);
  const rowPx = (multiple * 360) / 270;
  assert.ok(rowPx >= AUTO_ROW_PX && rowPx < 4, `${multiple}× → ${rowPx.toFixed(2)} px`);
  assert.equal(autoGroupMultiple(1, 60, 360), 1, "6 px rows stay 1×");
  for (const [span, height] of [[1200, 300], [90, 620], [40, 180]]) {
    const px = (autoGroupMultiple(1, span, height) * height) / span;
    assert.ok(px >= 2 && px < 4 || autoGroupMultiple(1, span, height) === 1, `${span}/${height}: ${px}`);
  }
});

test("M1 intensity: the ~95th percentile of non-zero visible cells (not the single wall) lights most of a synthetic book above the darkest step", () => {
  // SYNTHETIC book: 300 one-USDT rows of 0.2–2 BTC and one 120 BTC wall.
  const levels = [];
  for (let r = 0; r < 300; r += 1) levels.push([100_000 - 150 + r, 0.2 + ((r * 37) % 19) / 10]);
  levels.push([100_010, 120]);
  const values = levels.map(([, size]) => size);
  const reference = heatReference(values);
  assert.ok(reference < 120 / 10, `reference ${reference} is not the wall`);
  // The panel's mapping: level = sqrt(size / reference) on a 256-entry ramp; the darkest step is level ≤ 0.2.
  const table = rampTable("bookmap", 1.2, 0);
  assert.ok(table.length === 256);
  const level = (size, ref) => (Math.min(1, Math.sqrt(size / ref)) - 0.5) * 1.2 + 0.5; // contrast 1.2
  const brightShare = (ref) => values.filter((size) => level(size, ref) > 0.2).length / values.length;
  assert.ok(brightShare(reference) > 0.8, `share above the darkest step with the p95 reference: ${brightShare(reference)}`);
  assert.ok(brightShare(120) < 0.3, `the old single-wall reference left most rows dark: ${brightShare(120)}`);
  // Smoothed: one sample moves it 30% of the way.
  assert.equal(nextHeatReference(10, 20), 13);
  assert.equal(nextHeatReference(null, 20), 20);
  assert.equal(heatReference([0, 0]), null);
});

// ---------- M2: bubbles ----------
test("M2 bubbles: at most 5% of the plot height and never above 40 px; overlapping neighbours merge into one with the summed value", () => {
  assert.equal(bubbleMaxPx(300), 15);
  assert.equal(bubbleMaxPx(2000), BUBBLE_MAX_PX);
  assert.equal(bubbleMaxPx(60), BUBBLE_MIN_PX);
  assert.equal(bubbleSize({ notional: 1e9, reference: 1e5, percentile: 1, scale: 2, max: 15 }), 15);
  assert.equal(bubbleSize({ notional: 1e9, reference: 1e5, percentile: 1, scale: 2 }), 40);
  // SYNTHETIC prints: three buys 4 px apart at the same price (15 px bubbles), one sell between, one buy far right.
  const bubbles = [
    { x: 10, side: 1, quantity: 1, notional: 100 }, { x: 12, side: 0, quantity: 1, notional: 100 },
    { x: 14, side: 1, quantity: 2, notional: 200 }, { x: 18, side: 1, quantity: 1, notional: 100 }, { x: 80, side: 1, quantity: 1, notional: 100 },
  ];
  const merged = mergeOverlappingBubbles(bubbles, (item) => ({ x: item.x, y: 50, d: 15 }));
  const buys = merged.filter((item) => item.side === 1);
  assert.equal(buys.length, 2, "the three close buys became one");
  assert.equal(buys[0].quantity, 4);
  assert.equal(buys[0].notional, 400, "summed value");
  assert.equal(merged.filter((item) => item.side === 0).length, 1, "the other side is not merged in");
  assert.equal(mergeOverlappingBubbles(bubbles, (item) => ({ x: item.x * 10, y: 50, d: 15 })).length, 5, "apart: unchanged");
});

// ---------- M5: auto-refresh chip ----------
function harness({ refresh, seconds = () => 3600 }) {
  let clock = Date.parse("2026-12-05T12:59:58Z");
  const timers = [];
  const statuses = [];
  const auto = createAutoRefresh({
    refresh, timeframeSeconds: seconds, enabled: () => true, onStatus: (status) => statuses.push(status), now: () => clock,
    setTimeout: (fn, ms) => { const timer = { fn, at: clock + ms, done: false }; timers.push(timer); return timer; },
    clearTimeout: (timer) => { if (timer) timer.done = true; },
    document: { hidden: false, addEventListener() {}, removeEventListener() {} },
  });
  const advance = async (ms) => {
    clock += ms;
    for (const timer of timers) if (!timer.done && timer.at <= clock) { timer.done = true; await timer.fn(); }
    await new Promise((resolve) => setImmediate(resolve));
  };
  return { auto, advance, statuses };
}

test("M5 Spot: REFRESH_ALREADY_RUNNING reads 'Refresh already in progress, retrying' and retries once a few seconds later", async () => {
  let attempts = 0;
  const { auto, advance, statuses } = harness({ refresh: async () => { attempts += 1; if (attempts === 1) throw Object.assign(new Error("busy"), { code: "REFRESH_ALREADY_RUNNING" }); } });
  auto.schedule();
  await advance(7_000);
  assert.equal(statuses.at(-1).text, ALREADY_RUNNING_TEXT);
  assert.ok(ALREADY_RUNNING_RETRY_MS >= 3000 && ALREADY_RUNNING_RETRY_MS <= 10_000);
  await advance(ALREADY_RUNNING_RETRY_MS - 1);
  assert.equal(attempts, 1);
  await advance(1);
  assert.equal(attempts, 2, "one retry");
  assert.equal(statuses.at(-1).state, "on");
  assert.ok(!statuses.some((status) => /REFRESH_ALREADY_RUNNING/.test(status.text)), "the code is not shown");
});

test("M5 Futures: a run never refreshes the Spot snapshot and never shows a Spot error; a Spot failure after switching shows the Futures state", async () => {
  let market = "futures";
  let attempts = 0;
  const { auto, advance, statuses } = harness({ seconds: () => (market === "futures" ? 0 : 3600), refresh: async () => { attempts += 1; throw Object.assign(new Error("busy"), { code: "REFRESH_ALREADY_RUNNING" }); } });
  await auto.run();
  assert.equal(attempts, 0, "no Spot refresh from the Futures view");
  assert.equal(statuses.at(-1).state, "unavailable");
  market = "spot";
  const pending = auto.run();
  market = "futures"; // switched while the Spot refresh runs
  await pending;
  await advance(ALREADY_RUNNING_RETRY_MS);
  assert.equal(statuses.at(-1).state, "unavailable");
  assert.ok(!statuses.some((status) => status.state === "failed"));
});

// ---------- M6: live candles in the display indicators ----------
test("M6 live extension: the same functions on validated + live candles; validated values unchanged; realized vol as the backend computes it", () => {
  // SYNTHETIC closes (a slow sine around 100), 1h.
  const candles = Array.from({ length: 80 }, (_, index) => {
    const close = 100 + Math.sin(index / 5) * 3 + index * 0.05;
    return { source: { close_time: new Date(Date.UTC(2026, 11, 1) + (index + 1) * 3_600_000 - 1).toISOString() }, values: { high: { numeric: close + 1 }, low: { numeric: close - 1 }, close: { numeric: close } } };
  });
  const validated = researchIndicators(candles.slice(0, 75));
  const extended = liveIndicatorExtension(candles, 3600);
  for (const id of ["ema-20", "rsi-14", "atr-14"]) {
    assert.deepEqual(extended[id].value.slice(0, validated[id].value.length), validated[id].value, `${id}: values on validated candles unchanged`);
    assert.equal(extended[id].value.at(-1).candleEnd, candles.at(-1).source.close_time, `${id} reaches the live candle`);
  }
  // Realized vol: sample stdev of log returns × √(8760) for 1h.
  const closes = [100, 101, 100.5, 102, 101, 103];
  const [value] = realizedVolatility(closes, 5, 3600).slice(5);
  const returns = closes.slice(1).map((close, index) => Math.log(close / closes[index]));
  const mean = returns.reduce((a, b) => a + b, 0) / 5;
  const expected = Math.sqrt(returns.reduce((a, b) => a + (b - mean) ** 2, 0) / 4) * Math.sqrt(8760);
  assert.ok(Math.abs(value - expected) < 1e-12);
  assert.equal(LIVE_INDICATOR_NOTE, "incl. live candles — display only");
});

// ---------- M3: "before connect" label ----------
test("M3 before-connect label: across when it fits, upright in a narrow blank strip (it vanished under 150 px), none only when there is no room", async () => {
  const { beforeConnectLabel } = await import("../../apps/web/src/bookmap-panel.mjs");
  const calls = [];
  // SYNTHETIC 2D context: 7 px per character.
  const context = { font: "", fillStyle: "", textAlign: "", measureText: (text) => ({ width: text.length * 7 }),
    fillText: (text, x, y) => calls.push({ text, x, y }), save() {}, restore() {}, translate() {}, rotate: (angle) => calls.push({ angle }) };
  assert.equal(beforeConnectLabel(context, 400, 300), "across");
  assert.ok(calls.some((call) => call.text === "before connect" && call.x === 200));
  calls.length = 0;
  assert.equal(beforeConnectLabel(context, 120, 300), "across", "120 px: the words fit (the old rule needed 150)");
  assert.ok(!calls.some((call) => /no history/.test(call.text ?? "")), "the second line only when it fits");
  calls.length = 0;
  assert.equal(beforeConnectLabel(context, 40, 300), "upright");
  assert.ok(calls.some((call) => call.angle === -Math.PI / 2) && calls.some((call) => call.text === "before connect"));
  assert.equal(beforeConnectLabel(context, 10, 300), "none");
});

// ---------- M6 review: MACD / Stochastic / CCI over live candles ----------
test("M6 review: MACD 12-26-9, Stochastic 14-3 and CCI 20 follow the backend's rules; values before the live candles are unchanged; the note names only what is true", async () => {
  const { cciSeries, liveLegendNote, macdSeries, stochasticSeries } = await import("../../apps/web/src/research-indicators.mjs");
  // SYNTHETIC candles: a slow sine with a drift.
  const candles = Array.from({ length: 60 }, (_, index) => {
    const close = 100 + Math.sin(index / 4) * 2 + index * 0.03;
    return { source: { close_time: new Date(Date.UTC(2026, 11, 1) + (index + 1) * 3_600_000 - 1).toISOString() }, values: { high: { numeric: close + 0.8 }, low: { numeric: close - 0.6 }, close: { numeric: close } } };
  });
  const closes = candles.map(({ values }) => values.close.numeric);
  // Adding candles never changes earlier values (so served points are continued, not altered).
  const shortM = macdSeries(closes.slice(0, 50));
  const longM = macdSeries(closes);
  for (const key of ["line", "signal", "histogram"]) assert.deepEqual(longM[key].slice(0, 50), shortM[key]);
  assert.equal(longM.line.findIndex((v) => v !== null), 25, "MACD line from the 26th candle (slow EMA seed)");
  assert.equal(longM.signal.findIndex((v) => v !== null), 33, "signal from the 9th line value");
  assert.ok(Math.abs(longM.histogram[59] - (longM.line[59] - longM.signal[59])) < 1e-12);
  const stoch = stochasticSeries(candles);
  const w = candles.slice(46, 60);
  const hi = Math.max(...w.map((c) => c.values.high.numeric));
  const lo = Math.min(...w.map((c) => c.values.low.numeric));
  assert.ok(Math.abs(stoch.k[59] - (100 * (closes[59] - lo)) / (hi - lo)) < 1e-9, "raw %K over the last 14");
  assert.ok(Math.abs(stoch.d[59] - (stoch.k[57] + stoch.k[58] + stoch.k[59]) / 3) < 1e-9, "%D the mean of the last 3");
  assert.equal(stoch.k[12], null);
  assert.equal(stoch.d[14], null, "%D needs 3 raw values (from index k + d − 2)");
  const cci = cciSeries(candles);
  const tp = candles.map(({ values }) => (values.high.numeric + values.low.numeric + values.close.numeric) / 3);
  const win = tp.slice(40, 60);
  const mean = win.reduce((a, b) => a + b, 0) / 20;
  const mad = win.reduce((a, b) => a + Math.abs(b - mean), 0) / 20;
  assert.ok(Math.abs(cci[59] - (tp[59] - mean) / (0.015 * mad)) < 1e-9);
  assert.equal(cci[18], null);
  const flat = Array.from({ length: 25 }, () => ({ values: { high: { numeric: 5 }, low: { numeric: 5 }, close: { numeric: 5 } } }));
  assert.equal(cciSeries(flat)[24], null, "zero deviation: undefined, as the backend");
  assert.equal(stochasticSeries(flat).k[24], null, "zero range: undefined, as the backend");
  // The legend note.
  assert.equal(liveLegendNote({ live: [], stale: ["MACD"] }), null, "nothing got live points: no note");
  assert.equal(liveLegendNote({ live: ["CCI"], stale: [] }), "incl. live candles — display only");
  assert.equal(liveLegendNote({ live: ["CCI"], stale: ["MACD"] }), "incl. live candles — display only (not MACD: last value)");
});
