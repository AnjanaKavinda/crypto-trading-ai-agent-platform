// #635 UI Bundle 7: pure presentation helpers. Every series, book and value
// below is SYNTHETIC (labelled; not market data).
import assert from "node:assert/strict";
import test from "node:test";
import { legendPoint, loadLegendOpen, saveLegendOpen } from "../../apps/web/src/chart-readability.mjs";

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
