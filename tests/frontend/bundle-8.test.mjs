// #644 UI Bundle 8: Bookmap view maths and #642 verdict mapping. Every
// input below is SYNTHETIC (labelled; not market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import { autoPriceRange, axisLabel, BUBBLE_MAX_PX, BUBBLE_MIN_PX, bubbleDiameter, mergeSmallBubbles, percentileRanks, MAX_WINDOW_MS, needsRefit, MIN_WINDOW_MS, panTime, priceProjection, scaleSpanByDrag, wheelZoom, zoomTime } from "../../apps/web/src/bookmap-view.mjs";

test("K1 time zoom and pan: clamped to 10 s – 60 min; panning back to now follows live", () => {
  assert.equal(zoomTime(60_000, 0.8), 48_000);
  assert.equal(zoomTime(12_000, 0.5), MIN_WINDOW_MS);
  assert.equal(zoomTime(50 * 60_000, 2), MAX_WINDOW_MS);
  const T = Date.UTC(2026, 11, 10, 17, 0);
  assert.deepEqual(panTime({ rightTime: null, now: T, windowMs: 60_000, fraction: -0.2 }), { follow: false, rightTime: T - 12_000 });
  assert.deepEqual(panTime({ rightTime: T - 12_000, now: T, windowMs: 60_000, fraction: 0.2 }), { follow: true, rightTime: null });
});

test("K1 price scale: linear and log projections invert; % labels change from the base; log needs prices above zero", () => {
  const linear = priceProjection({ center: 100, span: 10, height: 100 });
  assert.equal(linear.priceToY(105), 0);
  assert.equal(linear.priceToY(95), 100);
  assert.equal(linear.yToPrice(50), 100);
  const log = priceProjection({ center: 100, span: 10, height: 100, mode: "log" });
  assert.equal(log.effective, "log");
  assert.ok(Math.abs(log.priceToY(105)) < 1e-9 && Math.abs(log.priceToY(95) - 100) < 1e-9);
  assert.ok(log.priceToY(100) < 50, "log: the midpoint price sits above the middle");
  assert.ok(Math.abs(log.yToPrice(log.priceToY(101.3)) - 101.3) < 1e-9);
  assert.equal(priceProjection({ center: 1, span: 4, height: 100, mode: "log" }).effective, "linear", "a range below zero falls back");
  assert.equal(axisLabel(101, { mode: "percent", base: 100, decimals: 0 }), "+1.00%");
  assert.equal(axisLabel(99.5, { mode: "percent", base: 100, decimals: 0 }), "-0.50%");
  assert.equal(axisLabel(47_550.4, { mode: "linear", base: 100, decimals: 0 }), "47550");
});

test("K2 mouse maths: wheel zooms time (Shift/Ctrl+wheel price); price-axis drag scales about the centre, never pans", () => {
  assert.deepEqual(wheelZoom({ deltaY: 100 }), { target: "time", factor: 1.15 });
  assert.deepEqual(wheelZoom({ deltaY: -100, ctrlKey: true }), { target: "price", factor: 1 / 1.15 });
  assert.deepEqual(wheelZoom({ deltaY: 0, deltaX: 100, shiftKey: true }), { target: "price", factor: 1.15 }, "Shift+wheel as deltaX");
  assert.equal(wheelZoom({ deltaY: 0 }), null);
  const span = 360;
  assert.equal(scaleSpanByDrag(span, 0, 400), span);
  assert.ok(scaleSpanByDrag(span, 100, 400) > span, "drag down widens");
  assert.ok(scaleSpanByDrag(span, -100, 400) < span, "drag up narrows");
  assert.ok(Math.abs(scaleSpanByDrag(scaleSpanByDrag(span, 80, 400), -80, 400) - span) < 1e-9, "dragging back restores");
});

test("K3 Auto price range: fits the visible trades and last price with a margin of at least 0.15% or 10 rows; refits with hysteresis", () => {
  // SYNTHETIC: a quiet BTC-like minute, trades within $20 around 90,000; step 1.
  const prices = [89_990, 89_995, 90_004, 90_010];
  const fitted = autoPriceRange({ prices, last: 90_000, step: 1 });
  assert.equal(fitted.low, 89_990 - 135, "0.15% of 90,000 = 135 below the lowest trade");
  assert.equal(fitted.high, 90_010 + 135);
  assert.equal(fitted.span, 290, "about ±0.16% instead of the old ±0.4%");
  assert.equal(fitted.center, 90_000);
  // A coarse grouping: 10 rows is the larger margin.
  const coarse = autoPriceRange({ prices: [99.9, 100.1], last: 100, step: 0.1 });
  assert.ok(Math.abs(coarse.low - 98.9) < 1e-9 && Math.abs(coarse.high - 101.1) < 1e-9, JSON.stringify(coarse));
  assert.equal(autoPriceRange({ prices: [], last: Number.NaN, step: 1 }), null);
  // Hysteresis: a trade inside the current range keeps it; one outside, or a much narrower fit, refits.
  const current = { low: fitted.low, high: fitted.high };
  assert.equal(needsRefit(current, autoPriceRange({ prices: [...prices, 90_012], last: 90_001, step: 1 })), false);
  assert.equal(needsRefit(current, autoPriceRange({ prices: [90_200], last: 90_200, step: 1 })), true);
  assert.equal(needsRefit({ low: 89_000, high: 91_000 }, fitted), true, "a much wider view refits");
  assert.equal(needsRefit(null, fitted), true);
});

test("K4 bubbles: the percentile floor within the window (#663 K10: 8–20 px, scaled, never below 8); small prints join the next bubble on their side", () => {
  // SYNTHETIC quiet minute: tiny prints of nearly equal size still span the full range.
  const quantities = [0.0011, 0.0012, 0.0013, 0.0012, 0.0050];
  const ranks = percentileRanks(quantities);
  assert.deepEqual(ranks, [0, 0.375, 0.75, 0.375, 1], "ties share their mean rank");
  assert.equal(bubbleDiameter(0), BUBBLE_MIN_PX);
  assert.equal(bubbleDiameter(1), 20);
  assert.equal(bubbleDiameter(0.5), 14);
  assert.equal(bubbleDiameter(0, 0.5), BUBBLE_MIN_PX, "the size scale never goes below 8 px");
  assert.equal(bubbleDiameter(1, 2), 40);
  assert.equal(BUBBLE_MAX_PX, 40);
  assert.deepEqual(percentileRanks([3]), [1]);
  assert.deepEqual(percentileRanks([]), []);
  // Min size 1,000 USDT: buys of 400 + 400 + 400 become one bubble of 1,200 at the third one's place.
  const bubble = (x, side, notional) => ({ x, side, quantity: notional / 100, notional });
  const merged = mergeSmallBubbles([bubble(1, 1, 400), bubble(2, 0, 2_000), bubble(3, 1, 400), bubble(4, 1, 400), bubble(5, 0, 300)], 1_000);
  assert.deepEqual(merged.map((item) => [item.x, item.side, item.notional]), [[2, 0, 2_000], [4, 1, 1_200]], "the trailing small sell waits for the next print");
  assert.equal(mergeSmallBubbles(quantities, 0), quantities, "off: unchanged");
});

// SYNTHETIC tournament and carry verdicts shaped like GET /api/research/forward/verdicts (#640).
const { filterVerdicts, VERDICTS, verdictRows, verdictSlug, verdictWord, VERDICT_NOTES } = await import("../../apps/web/src/research-results-state.mjs");
test("K5 (#642 T1): tournament statuses map to their badges; any other served status is verbatim, never Unavailable", () => {
  assert.equal(verdictWord("TOURNAMENT_PASS"), "PASS");
  assert.equal(verdictWord("PROVISIONAL_PASS"), "PROVISIONAL PASS");
  assert.equal(VERDICT_NOTES["PROVISIONAL PASS"], "passed development and holdout, not yet forward-tested");
  assert.equal(verdictWord("GOLD_PASS"), "GOLD PASS");
  assert.equal(verdictWord("GOLD_FAIL"), "GOLD FAIL");
  assert.equal(verdictWord("GOLD_INCONCLUSIVE"), "GOLD INCONCLUSIVE");
  assert.equal(verdictWord("NEW_STATUS"), "NEW_STATUS");
  assert.equal(verdictWord(undefined), "UNAVAILABLE");
  assert.equal(verdictSlug("PROVISIONAL PASS"), "provisional-pass");
  const rows = verdictRows({ protocolVerdicts: [{
    verdict_id: "synthetic-tournament", protocol_id: "tournament", protocol_version: "1", report_kind: "TOURNAMENT", recorded_at: "2026-12-10T05:00:00Z",
    files: [{ symbol: "ALL", dataset: "spot_1d", data_set: "S1" }], timeframe: "1d",
    instruments: ["BTCUSDT", "ETHUSDT", "PAXGUSDT"], instruments_by_set: { S1: ["BTCUSDT", "ETHUSDT"], S5: ["PAXGUSDT"] },
    candidates: [
      { candidate_id: "C1", strategy_id: "a", strategy_version: "1", status: "TOURNAMENT_PASS", reasons: [] },
      { candidate_id: "C2", strategy_id: "b", strategy_version: "1", status: "PROVISIONAL_PASS", reasons: [] },
      { candidate_id: "C2-S5", strategy_id: "b", strategy_version: "1", status: "GOLD_PASS", reasons: [] },
      { candidate_id: "C3-S5", strategy_id: "c", strategy_version: "1", status: "GOLD_FAIL", reasons: [] },
      { candidate_id: "C4-S5", strategy_id: "d", strategy_version: "1", status: "GOLD_INCONCLUSIVE", reasons: [] },
    ],
  }] });
  assert.deepEqual(rows.map((row) => row.verdict), ["PASS", "PROVISIONAL PASS", "GOLD PASS", "GOLD FAIL", "GOLD INCONCLUSIVE"]);
  // Every tournament badge is a filter option (review on #646).
  for (const word of ["PROVISIONAL PASS", "GOLD PASS", "GOLD FAIL", "GOLD INCONCLUSIVE"]) {
    assert.ok(VERDICTS.includes(word), word);
    assert.equal(filterVerdicts(rows, { verdict: word }).length, 1, word);
  }
  assert.ok(rows.every((row) => row.verdict !== "UNAVAILABLE"));
});

test("K5 (#642 T2): timeframe, instruments and per-set symbols come from the served fields, not from files (carry is 1h, never ALL)", () => {
  const [carry] = verdictRows({ protocolVerdicts: [{
    verdict_id: "synthetic-carry", report_kind: "FUTURES_CARRY", protocol_id: "futures-carry-holdout", protocol_version: "1", recorded_at: "2026-11-27T08:59:54Z",
    files: [{ symbol: "ALL", dataset: "funding" }, { symbol: "BTCUSDT", dataset: "spot_4h" }],
    timeframe: "1h", instruments: ["BTCUSDT", "ETHUSDT"], instruments_by_set: { development: ["BTCUSDT"], holdout: ["BTCUSDT", "ETHUSDT"] },
    candidates: [{ candidate_id: "K1", strategy_id: "funding-carry-8h", strategy_version: "1", status: "FAIL", reasons: [] }],
  }] });
  assert.equal(carry.timeframe, "1h", "served, not the 4h in files");
  assert.equal(carry.instruments, "BTCUSDT, ETHUSDT");
  assert.ok(!carry.instruments.includes("ALL"));
  assert.equal(carry.instrumentsBySet, "development: BTCUSDT\nholdout: BTCUSDT, ETHUSDT");
  const [old] = verdictRows({ protocolVerdicts: [{ verdict_id: "x", files: [{ symbol: "BTCUSDT", dataset: "spot_4h" }], candidates: [{ candidate_id: "A", strategy_id: "s", strategy_version: "1", status: "FAIL" }] }] });
  assert.deepEqual([old.timeframe, old.instruments, old.instrumentsBySet], ["Unavailable", "Unavailable", null], "not served: says so, never inferred");
});

// SYNTHETIC candles for the K6 volume profile (not market data).
const { candleVolumeProfile, profileCandles, vpStripWidth, VP_OPACITY } = await import("../../apps/web/src/chart-series.mjs");
const { studySettings } = await import("../../apps/web/src/indicator-catalog.mjs");
test("K6 volume profile: 'Visible range' (default) re-profiles the candles on screen when zoomed; 'Whole snapshot' keeps all; own ~15% strip; readable", () => {
  const candle = (price, volume) => ({ values: { high: { numeric: price + 1 }, low: { numeric: price - 1 }, close: { numeric: price }, volume: { numeric: volume } } });
  // 20 candles around 100 with heavy volume, then 20 around 200.
  const validated = [...Array.from({ length: 20 }, () => candle(100, 50)), ...Array.from({ length: 20 }, (_, i) => candle(200 + (i % 5), 5))];
  assert.equal(studySettings("volume-profile", {}).range, "Visible range", "the default");
  const whole = candleVolumeProfile(profileCandles({ validated, range: { from: 0, to: 39 }, mode: "Whole snapshot" }), { rows: 60 });
  assert.ok(whole.pocLine < 110, "whole snapshot: the POC is the heavy 100 area");
  // Zoomed to the last 10 candles: recomputed from those only.
  const zoomed = profileCandles({ validated, range: { from: 29.6, to: 42.4 }, mode: "Visible range" });
  assert.equal(zoomed.length, 11, "candles 29–39 (live candles past the validated ones are not profiled)");
  const visible = candleVolumeProfile(zoomed, { rows: 60 });
  assert.ok(visible.pocLine > 190 && visible.val >= 199 - 1e-9, "the visible profile's POC / VAL follow the zoom");
  assert.equal(profileCandles({ validated, range: { from: 5, to: 30 }, mode: "Whole snapshot" }), validated);
  assert.deepEqual(profileCandles({ validated, range: { from: 50, to: 60 }, mode: "Visible range" }), [], "nothing validated on screen");
  assert.equal(vpStripWidth(1200), 180, "15% of the plot");
  assert.equal(vpStripWidth(400), 90, "at least 90 px");
  assert.equal(vpStripWidth(3000), 240, "at most 240 px");
  assert.deepEqual([VP_OPACITY.bin, VP_OPACITY.valueArea], [0.55, 0.85]);
});
