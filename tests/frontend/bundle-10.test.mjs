// #660 UI Bundle 10: pure parts. Every input below is SYNTHETIC (labelled;
// not market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import { atr, bollinger, ema, rsi, trueRange } from "../../apps/web/src/indicator-studies.mjs";
import { MIN_VISIBLE_BARS, ZOOM_STEP, zoomedRange } from "../../apps/web/src/chart-engine.mjs";
import { FOOTPRINT_MAX_ROWS, FOOTPRINT_MIN_ROW_PX, footprintAutoStep } from "../../apps/web/src/panel-layers.mjs";
import { percentText, plainFacts, plainResearchLabel, utcText } from "../../apps/web/src/futures-data.mjs";
import { researchIndicators, RESEARCH_INDICATOR_IDS } from "../../apps/web/src/research-indicators.mjs";
import { flowPanelRows } from "../../apps/web/src/flow-panels.mjs";
import { PANE_DEFINITIONS } from "../../apps/web/src/chart-panes.mjs";
import { FOOTPRINT_INITIAL_BARS, footprintInitialBars } from "../../apps/web/src/chart-series.mjs";
import { PANEL_LADDER_STRIP } from "../../apps/web/src/dom-ladder.mjs";

const candle = (index, [open, high, low, close], volume = 10) => ({
  source: { open_time: new Date(Date.UTC(2026, 11, 1) + index * 3_600_000).toISOString(), close_time: new Date(Date.UTC(2026, 11, 1) + (index + 1) * 3_600_000).toISOString() },
  values: { open: { numeric: open }, high: { numeric: high }, low: { numeric: low }, close: { numeric: close }, volume: { numeric: volume } },
});

test("C6: true range starts at the second candle (as the backend ATR 14), so ATR seeds on TR 1..n", () => {
  const series = [[10, 12, 9, 11], [11, 13, 10, 12], [12, 15, 11, 14], [14, 14, 12, 13]].map((ohlc, index) => candle(index, ohlc));
  assert.deepEqual(trueRange(series), [null, 3, 4, 2], "no true range without a previous close");
  assert.deepEqual(atr(series, 2), [null, null, 3.5, 2.75]);
});

test("B2: a zoom step is a fixed ×1.25 of the visible candles (the empty right gap kept), never below 5 candles", () => {
  assert.equal(ZOOM_STEP, 1.25);
  // 300 candles fully shown plus a right gap of 2 bars.
  const all = { from: -0.5, to: 301.5 };
  const once = zoomedRange(all, 1 / ZOOM_STEP, 300);
  assert.ok(Math.abs(once.to - all.to) < 1e-9, "the right gap stays");
  assert.ok(Math.abs((299.5 - once.from) - 240) < 1e-9, "300 → 240 candles");
  const twice = zoomedRange(once, 1 / ZOOM_STEP, 300);
  assert.ok(Math.abs((299.5 - twice.from) - 192) < 1e-9, "240 → 192 candles");
  let range = all;
  for (let step = 0; step < 60; step += 1) range = zoomedRange(range, 1 / ZOOM_STEP, 300);
  assert.ok(Math.abs((299.5 - range.from) - MIN_VISIBLE_BARS) < 1e-9, "never below 5 candles");
  const out = zoomedRange({ from: 279.5, to: 299.5 }, ZOOM_STEP, 300);
  assert.ok(Math.abs((299.5 - out.from) - 25) < 1e-9, "zoom out 20 → 25");
});

// Bundle 13 amends B3: about 15 candles, fewer when the plot is too narrow for readable numbers.
test("B3 (as amended by Bundle 13): the footprint opens and resets to about 15 candles, fewer on a narrow plot", () => {
  assert.equal(FOOTPRINT_INITIAL_BARS, 15);
  assert.equal(footprintInitialBars(1100), 15);
  assert.equal(footprintInitialBars(400), 6);
  assert.equal(footprintInitialBars(100), 6, "never fewer than 6");
});

test("B4: the panels' live depth strip has its own narrow gutter width", () => {
  assert.ok(PANEL_LADDER_STRIP > 0 && PANEL_LADDER_STRIP <= 64);
});

// #667 M8 replaced the B5 target (20–40 rows regardless of pixels): rows are
// at least FOOTPRINT_MIN_ROW_PX tall, and at most FOOTPRINT_MAX_ROWS per candle.
test("B5 (as amended by #667 M8): footprint Auto rows are readable and at most 40 per candle", () => {
  // A 4h candle that moved 958 USDT; 6,000 USDT over 400 px.
  const step = footprintAutoStep([958, 410], 6000, 400 / 6000);
  assert.ok(step * (400 / 6000) >= FOOTPRINT_MIN_ROW_PX, `${step}`);
  for (const range of [0.37, 3.2, 47, 958, 12_345]) {
    const rowsFor = range / footprintAutoStep([range], range * 10, 4000 / range);
    assert.ok(rowsFor <= FOOTPRINT_MAX_ROWS, `${range}: ${rowsFor} rows`);
  }
  assert.ok(footprintAutoStep([], 600) > 0, "no traded candle and no pixels: the visible range decides");
});

test("A3: plain funding / basis words with exact values on hover; times as YYYY-MM-DD HH:MM UTC", () => {
  assert.equal(percentText("0.00006635"), "0.0066%");
  assert.equal(percentText("-0.00041632"), "−0.0416%");
  assert.equal(utcText("2026-12-11T00:00:00Z"), "2026-12-11 00:00 UTC");
  assert.equal(plainResearchLabel("2026-12-11T05:00:02.128764+00:00"), "RESEARCH DATA, as of 2026-12-11 05:00 UTC, not current market data");
  const facts = plainFacts({
    funding: [{ funding_time: "2026-12-10T16:00:00Z", funding_rate: "0.00010000" }, { funding_time: "2026-12-11T00:00:00Z", funding_rate: "0.00006635" }],
    funding_interval_ms: 28_800_000,
    premium_index: [{ open_time: "2026-12-11T03:00:00Z", close: "-0.00041632" }],
    mark_unavailable_reason: null,
  });
  assert.equal(facts.text, "Funding every 8h · last 0.0066% at 2026-12-11 00:00 UTC · Basis (premium index) −0.0416% at 03:00 UTC");
  assert.doesNotMatch(facts.text, /funding_interval_ms|GET \/api|E11a|T00:00:00Z/);
  assert.match(facts.title, /funding_rate 0\.00006635[\s\S]*premium_index close -0\.00041632[\s\S]*funding_interval_ms 28800000/);
});

test("A2: on research data the chart indicators are computed with the same functions (EMA, Bollinger, RSI, ATR), in the backend's point shape", () => {
  const series = Array.from({ length: 60 }, (_, index) => candle(index, [100 + index, 101.5 + index, 99 + index, 100.5 + index + Math.sin(index)]));
  const result = researchIndicators(series);
  assert.deepEqual(Object.keys(result), [...RESEARCH_INDICATOR_IDS]);
  const closes = series.map(({ values }) => values.close.numeric);
  const last = (points) => Number(points.at(-1).value);
  assert.equal(last(result["ema-20"].value), ema(closes, 20).at(-1));
  assert.equal(last(result["rsi-14"].value), rsi(closes, 14).at(-1));
  assert.equal(last(result["atr-14"].value), atr(series, 14).at(-1));
  assert.equal(last(result["bollinger-bands-20"].upper), bollinger(closes, { period: 20, multiplier: 2 }).upper.at(-1));
  assert.equal(result["ema-20"].value[0].candleEnd, series[19].source.close_time, "first EMA20 at the 20th candle, as the backend");
  assert.equal(result["ema-500"].value.length, 0, "no EMA500 on 60 candles");
});

test("B6: on Futures the order-flow menu says Live view for the panels drawn from the live stream", () => {
  const rows = Object.fromEntries(flowPanelRows("futures", { liveEnabled: true }).map((row) => [row.id, row]));
  for (const id of ["liquidation-map", "footprint", "tape"]) {
    assert.equal(rows[id].badge, "Live view", id);
    assert.equal(rows[id].showable, true, id);
  }
});

test("C8: the realized-volatility pane is named for what it is and shows a percentage; RVOL stays relative volume", () => {
  const pane = PANE_DEFINITIONS.find((item) => item.id === "realized-volatility-20");
  assert.equal(pane.title, "Realized vol 20 (annualised)");
  assert.doesNotMatch(pane.title, /RVOL/);
  assert.equal(pane.series[0].percent, true);
});
