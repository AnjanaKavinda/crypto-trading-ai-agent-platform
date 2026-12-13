// Lane U polish round 1: the recorder status wording (#1) and DOM ladder
// sizes below 0.001 (#2). Every input below is SYNTHETIC (labelled; not
// market data or real results). No network is used.
import assert from "node:assert/strict";
import test from "node:test";
import { ladderSize } from "../../apps/web/src/dom-ladder.mjs";
import { shortSize } from "../../apps/web/src/bookmap-data.mjs";
import { recordedStatusText } from "../../apps/web/src/recorder-history.mjs";

test("Polish #1: not-pulled days are counted in days (1 day / 24 days)", () => {
  const view = (n) => ({ status: "ready", days: Array.from({ length: n }, (_, i) => ({ day: `2026-11-${String(i + 1).padStart(2, "0")}`, state: "not-pulled" })) });
  assert.match(recordedStatusText(view(1)), / · 1 day not pulled yet — run recorder-pull$/);
  assert.match(recordedStatusText(view(24)), / · 24 days not pulled yet — run recorder-pull$/);
  assert.doesNotMatch(recordedStatusText(view(0)), /not pulled/);
});

test("Polish #2: a ladder size below 0.001 shows its significant digits; 0.001 and up and a true zero are unchanged", () => {
  assert.equal(ladderSize(0.00018), "0.00018");
  assert.equal(ladderSize(0.0003), "0.0003");
  assert.equal(ladderSize(0.00011), "0.00011");
  assert.equal(ladderSize(1e-9), "0.000000001", "never rounded to zero");
  for (const value of [0, 0.001, 0.0105, 0.367, 4.2, 35.101, 2010.05, 1.5e6]) assert.equal(ladderSize(value), shortSize(value), String(value));
});
