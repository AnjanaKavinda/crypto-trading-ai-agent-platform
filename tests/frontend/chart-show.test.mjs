// #516 owner-answer:default-zoom-candle-selector: the "Show" choice and the
// "Show on chart" window. Times below are SYNTHETIC (round numbers, not market data).
import assert from "node:assert/strict";
import test from "node:test";
import { DEFAULT_SHOW, focusWindow, loadShow, saveShow, SHOW_KEY, SHOW_OPTIONS, showBars } from "../../apps/web/src/chart-show.mjs";

const memory = () => { const values = new Map(); return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) }; };

test("Show: 50 · 100 · 200 · All, default 100, remembered; anything else falls back", () => {
  assert.deepEqual(SHOW_OPTIONS, ["50", "100", "200", "All"]);
  assert.equal(DEFAULT_SHOW, "100");
  const storage = memory();
  assert.equal(loadShow(storage), "100");
  saveShow(storage, "50");
  assert.equal(loadShow(storage), "50");
  saveShow(storage, "75");
  assert.equal(loadShow(storage), "50", "an unknown value is never saved");
  storage.setItem(SHOW_KEY, "999");
  assert.equal(loadShow(storage), "100");
  assert.equal(loadShow({ getItem: () => { throw new Error("blocked"); } }), "100");
  assert.deepEqual(SHOW_OPTIONS.map(showBars), [50, 100, 200, null]);
});

test("Show on chart: the most recent candles of the choice, widened to keep the signal's candle (and 5 before it) in view", () => {
  const step = 3600;
  const base = { firstOpen: 0, lastOpen: 299 * step, step };
  assert.deepEqual(focusWindow({ ...base, signalOpen: 290 * step, bars: 100 }), { from: 200 * step, to: 299 * step }, "signal inside the latest 100");
  assert.deepEqual(focusWindow({ ...base, signalOpen: 150 * step, bars: 100 }), { from: 145 * step, to: 299 * step }, "older signal: widened");
  assert.deepEqual(focusWindow({ ...base, signalOpen: 2 * step, bars: 50 }), { from: 0, to: 299 * step }, "never before the first candle");
  assert.deepEqual(focusWindow({ ...base, signalOpen: 290 * step, bars: null }), { from: 0, to: 299 * step }, "All");
  assert.equal(focusWindow({ ...base, signalOpen: Number.NaN, bars: 100 }), null);
});
