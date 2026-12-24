// #516 chart views (owner-answer:chart-views-close-reasons-design): the pure rules.
// Every value below is SYNTHETIC (labelled; not real settings of anyone).
import assert from "node:assert/strict";
import test from "node:test";
import {
  CHART_VIEW_KEY, CLEAN_KEY_LEVELS, labelsToHide, loadChartView, noteToggles, presetSnapshot, sameToggles, saveChartView, targetSnapshot, toggleSnapshot, viewFlags,
} from "../../apps/web/src/chart-views.mjs";

// SYNTHETIC "today": EMAs and Bollinger on, all key levels, boxes off, markers on.
const TODAY = toggleSnapshot({ preferences: { visible: ["ema-20", "ema-50", "bollinger-bands-20"], beginnerVisible: ["ema-20"], volume: true, beginnerVolume: true },
  keyLevels: { preset: "All", custom: ["prior_day_high"] }, practice: { boxes: false, levels: false, profile: false }, markers: true });

test("presets: Clean and Standard set the existing toggles", () => {
  assert.deepEqual(presetSnapshot("Clean", TODAY), { volume: false, beginnerVolume: false, boxes: true, levels: true, profile: false, markers: true,
    visible: ["key-levels"], beginnerVisible: [], keyPreset: "Custom", keyCustom: [...CLEAN_KEY_LEVELS].sort() });
  assert.deepEqual(presetSnapshot("Standard", TODAY), { volume: false, beginnerVolume: false, boxes: true, levels: true, profile: false, markers: true,
    visible: ["key-levels", "volume-profile", "vwap"], beginnerVisible: ["vwap"], keyPreset: "All", keyCustom: ["prior_day_high"] });
  assert.equal(presetSnapshot("Full", TODAY), null, "Full is no preset: today's own toggles");
  assert.deepEqual([...CLEAN_KEY_LEVELS], ["prior_day_high", "prior_day_low", "prior_week_high", "prior_week_low"]);
});

test("Full is captured once (today, no change); a toggle changed by hand switches to Custom, remembered; Full restores today's set", () => {
  let state = { view: "Full", full: null, custom: null };
  state = noteToggles(state, TODAY);
  assert.equal(state.view, "Full");
  assert.deepEqual(state.full, TODAY);
  assert.equal(noteToggles(state, TODAY), state, "nothing changed");
  const moved = { ...TODAY, markers: false };
  state = noteToggles(state, moved);
  assert.equal(state.view, "Custom");
  assert.deepEqual(state.custom, moved);
  const again = { ...moved, boxes: true };
  state = noteToggles(state, again);
  assert.deepEqual([state.view, state.custom], ["Custom", again], "Custom follows each change");
  assert.deepEqual(targetSnapshot({ ...state, view: "Full" }, again), TODAY);
  // A preset kept as set stays; any change switches to Custom.
  const clean = { ...state, view: "Clean" };
  const set = { ...TODAY, ...presetSnapshot("Clean", TODAY) };
  assert.equal(noteToggles(clean, set), clean);
  assert.equal(noteToggles(clean, { ...set, visible: ["key-levels", "vwap"] }).view, "Custom");
  // Order aside: the same set is the same toggles.
  assert.ok(sameToggles({ ...TODAY, visible: ["ema-50", "bollinger-bands-20", "ema-20"] }, TODAY));
});

test("remembered in the browser: load / save, unreadable or blocked storage falls back to Full", () => {
  const box = new Map();
  const storage = { getItem: (key) => box.get(key) ?? null, setItem: (key, value) => box.set(key, value) };
  assert.deepEqual(loadChartView(storage), { view: "Full", full: null, custom: null }, "default: Full (no surprise change)");
  saveChartView(storage, { view: "Custom", full: TODAY, custom: { ...TODAY, markers: false } });
  assert.ok(box.has(CHART_VIEW_KEY));
  assert.deepEqual(loadChartView(storage), { view: "Custom", full: TODAY, custom: { ...TODAY, markers: false } });
  box.set(CHART_VIEW_KEY, JSON.stringify({ view: "Custom", full: TODAY }));
  assert.equal(loadChartView(storage).view, "Full", "Custom needs its saved set");
  box.set(CHART_VIEW_KEY, "{not json");
  assert.equal(loadChartView(storage).view, "Full");
  const blocked = { getItem: () => { throw new Error("SYNTHETIC blocked"); }, setItem: () => { throw new Error("SYNTHETIC blocked"); } };
  assert.equal(loadChartView(blocked).view, "Full");
  assert.doesNotThrow(() => saveChartView(blocked, { view: "Clean", full: null, custom: null }));
});

test("how each view draws: Full and Custom exactly as today", () => {
  assert.deepEqual(viewFlags("Clean"), { shortLabels: true, eventTicks: true, axis: "price" });
  assert.deepEqual(viewFlags("Standard"), { shortLabels: true, eventTicks: true, axis: "vwap" });
  assert.deepEqual(viewFlags("Full"), { shortLabels: false, eventTicks: false, axis: "all" });
  assert.deepEqual(viewFlags("Custom"), viewFlags("Full"));
});

test("overlap rule: the lower-priority label hides; ENTRY/STOP/TARGET never; no collision, nothing hidden", () => {
  const at = (priority, x, y, width = 40, height = 10) => ({ priority, x, y, width, height });
  // 0 signal level, 1 key level over it, 2 profile over the key level, 3 Fib apart, 4 tag over the Fib.
  const rects = [at(4, 300, 100), at(1, 10, 10), at(0, 20, 12), at(2, 15, 14), at(3, 290, 95), at(0, 25, 15)];
  assert.deepEqual(labelsToHide(rects), [0, 1, 3]);
  assert.deepEqual(labelsToHide([at(1, 0, 0), at(1, 10, 2)]), [], "same priority: left to the existing rules");
  assert.deepEqual(labelsToHide([at(0, 0, 0), at(0, 5, 2)]), [], "signal levels are never hidden");
  assert.deepEqual(labelsToHide([at(1, 0, 0), at(3, 100, 100)]), []);
});
