// #516 chart hover text: where the tip box goes, which item is under the pointer, and names of very close levels.
import assert from "node:assert/strict";
import test from "node:test";
import { tipAt, tipPosition } from "../../apps/web/src/chart-tip.mjs";
import { placeCloseLabels } from "../../apps/web/src/key-levels.mjs";

test("the tip box stays inside the chart: above its anchor, below near the top, clamped at both sides", () => {
  const size = { width: 280, height: 120 };
  const bounds = { width: 900, height: 500 };
  assert.deepEqual(tipPosition({ x: 450, top: 300, bottom: 310 }, size, bounds), { left: 310, top: 172 });
  assert.deepEqual(tipPosition({ x: 450, top: 50, bottom: 60 }, size, bounds), { left: 310, top: 68 }, "flips below");
  assert.equal(tipPosition({ x: 890, top: 300, bottom: 310 }, size, bounds).left, 616, "right edge");
  assert.equal(tipPosition({ x: 3, top: 300, bottom: 310 }, size, bounds).left, 4, "left edge");
  const tight = tipPosition({ x: 100, top: 60, bottom: 70 }, size, { width: 300, height: 130 });
  assert.ok(tight.top >= 4 && tight.top + size.height <= 130, "no room on either side: still inside");
});

test("under the pointer: a label before a line, the nearest line, a hidden label only when nothing visible is there", () => {
  const line = (id, y) => ({ id, line: true, rect: { left: 0, right: 500, top: y, bottom: y } });
  const label = (id, yielded = false) => ({ id, yielded, rect: { left: 400, right: 480, top: 90, bottom: 102 } });
  const items = [line("PDH", 100), line("PWH", 107), label("tag")];
  assert.equal(tipAt(items, 450, 100).id, "tag");
  assert.equal(tipAt(items, 100, 103).id, "PDH");
  assert.equal(tipAt(items, 100, 104).id, "PWH");
  assert.equal(tipAt(items, 100, 120), null);
  assert.equal(tipAt([label("shown"), label("hidden", true)], 450, 95).id, "shown");
  assert.equal(tipAt([label("hidden", true)], 450, 95).id, "hidden");
});

test("two very close levels keep both names: one above, one below; with no room the name is left out", () => {
  const room = { gap: 11, below: 10, above: 3, bottom: 400 };
  // The upper level is labelled first: the lower one's name goes below its line.
  assert.deepEqual(placeCloseLabels([{ line: 100, y: 97 }], [107], [], room), [{ index: 0, y: 117, move: null }]);
  assert.deepEqual(placeCloseLabels([{ line: 100, y: 97 }], [100], [], room), [{ index: 0, y: 110, move: null }], "the same price");
  // The lower one came first: its name moves below, the upper one's goes above.
  assert.deepEqual(placeCloseLabels([{ line: 107, y: 104 }], [100], [], room), [{ index: 0, y: 97, move: { index: 0, y: 117 } }]);
  assert.deepEqual(placeCloseLabels([{ line: 100, y: 97 }], [107], [118], room), [], "another label below: no room");
  assert.deepEqual(placeCloseLabels([{ line: 100, y: 97 }], [107], [], { ...room, bottom: 110 }), [], "the pane ends");
});
