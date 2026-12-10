// #635 UI Bundle 7: pure presentation helpers. Every series, book and value
// below is SYNTHETIC (labelled; not market data).
import assert from "node:assert/strict";
import test from "node:test";
import { axisTitle, BOLLINGER_HUE, BOLLINGER_STYLE, legendPoint, loadLegendOpen, saveLegendOpen } from "../../apps/web/src/chart-readability.mjs";

const memory = () => { const map = new Map(); return { getItem: (key) => map.get(key) ?? null, setItem: (key, value) => map.set(key, value) }; };

test("C1: the legend shows the latest value when not hovering, the hovered candle's value while hovering (synthetic)", () => {
  const data = [{ time: 1 }, { time: 2, value: 10.5 }, { time: 3, value: 11.25 }, { time: 4 }];
  assert.equal(legendPoint(data).value, 11.25, "latest, skipping trailing whitespace");
  assert.equal(legendPoint(data, 2).value, 10.5);
  assert.equal(legendPoint(data, 1), null, "no point at the hovered candle");
  assert.equal(legendPoint([], null), null);
  const storage = memory();
  assert.equal(loadLegendOpen(storage), true, "expanded by default");
  saveLegendOpen(storage, false);
  assert.equal(loadLegendOpen(storage), false, "the collapse is remembered");
  assert.equal(loadLegendOpen({ getItem() { throw new Error("blocked"); } }), true);
});

test("C2: each overlay series gets a short axis name (synthetic labels)", () => {
  const cases = [
    ["ema-20", "EMA20"], ["ema-50", "EMA50"], ["bollinger-upper", "BB↑"], ["bollinger-middle", "BB mid"],
    ["bollinger-lower", "BB↓"], ["spot-vwap-line", "VWAP"], ["anchored-vwap-line", "AVWAP"],
  ];
  for (const [className, title] of cases) assert.equal(axisTitle({ className, label: "ignored" }), title, className);
  assert.equal(axisTitle({ className: "donchian-upper", label: "DC20 upper " }), "DC20 upper", "others keep their legend label");
});

test("C3: Bollinger Bands use one neutral hue, thin dashed bands and a dotted mid", () => {
  assert.deepEqual(BOLLINGER_STYLE["bollinger-upper"], { color: BOLLINGER_HUE, width: 1, lineStyle: "dashed" });
  assert.deepEqual(BOLLINGER_STYLE["bollinger-lower"], { color: BOLLINGER_HUE, width: 1, lineStyle: "dashed" });
  assert.deepEqual(BOLLINGER_STYLE["bollinger-middle"], { color: BOLLINGER_HUE, width: 1, lineStyle: "dotted" });
  assert.ok(!["#4ade80", "#22c55e", "#f87171", "#ef4444", "#fb923c"].includes(BOLLINGER_HUE), "not a bullish/bearish colour");
});

test("C4: Beginner defaults to at most two overlays plus Volume; Pro keeps its selection", async () => {
  const { activeSeries, BEGINNER_DEFAULT, defaultPreferences, normalisePreferences, shownIndicators } = await import("../../apps/web/src/workspace-state.mjs");
  const { rowForSeries } = await import("../../apps/web/src/indicator-catalog.mjs");
  const defaults = defaultPreferences();
  const overlays = shownIndicators(defaults).filter((id) => rowForSeries(id)?.placement === "overlay");
  assert.ok(overlays.length <= 2, `Beginner overlays ${overlays}`);
  assert.deepEqual(shownIndicators(defaults), [...BEGINNER_DEFAULT]);
  assert.ok(activeSeries(defaults).includes("volume"), "Volume on by default");
  const pro = normalisePreferences({ mode: "pro", visible: ["ema-20", "ema-50", "bollinger-bands-20", "vwap", "rsi-14"] });
  assert.deepEqual(shownIndicators(pro), ["ema-20", "ema-50", "bollinger-bands-20", "vwap", "rsi-14"], "Pro keeps the owner's selection");
});

test("C7: footprint Δ/V labels round half away from zero to the shown precision (synthetic values)", async () => {
  const { roundHalfAway } = await import("../../apps/web/src/chart-readability.mjs");
  const { footprintShort } = await import("../../apps/web/src/panel-layers.mjs");
  // The owner's examples (12:00–12:02 UTC): these were shown truncated.
  assert.equal(footprintShort(5.89), "5.9");
  assert.equal(footprintShort(2.49), "2.5");
  assert.equal(footprintShort(6.38), "6.4");
  // Halves go away from zero, including binary halves that toFixed gets wrong.
  assert.equal(footprintShort(5.85), "5.9");
  assert.equal(footprintShort(1.15), "1.2");
  assert.equal(footprintShort(0.0005), "0.001");
  assert.equal(footprintShort(12.5), "13");
  assert.equal(footprintShort(1234.56), "1.2k");
  assert.equal(footprintShort(1250), "1.3k");
  assert.equal(footprintShort(0), "0");
  assert.equal(roundHalfAway(-2.45, 1), "-2.5");
  assert.equal(roundHalfAway(-0.04, 1), "0.0", "no negative zero");
  assert.equal(roundHalfAway(15.43, 2), "15.43");
});
