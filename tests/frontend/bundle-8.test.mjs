// #644 UI Bundle 8: Bookmap view maths and #642 verdict mapping. Every
// input below is SYNTHETIC (labelled; not market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import { axisLabel, MAX_WINDOW_MS, MIN_WINDOW_MS, panTime, priceProjection, scaleSpanByDrag, wheelZoom, zoomTime } from "../../apps/web/src/bookmap-view.mjs";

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
