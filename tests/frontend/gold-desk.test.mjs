// #713 part 2: the gold research source, the order_flow note and the recorder
// status units (item 4b). Every input below is SYNTHETIC (labelled; not market
// data or real results). No network is used.
import assert from "node:assert/strict";
import test from "node:test";
import { goldDataToText, goldSource, orderFlowNote } from "../../apps/web/src/gold-data.mjs";
import { recordedStatusText } from "../../apps/web/src/recorder-history.mjs";

test("#713: PAXG body → chart source: candles exactly as served, RESEARCH status, 'data to' the file's fetched_at", () => {
  const body = { symbol: "PAXGUSDT", interval: "4h", candles: [{ open_time: "2026-11-20T00:00:00Z", close_time: "2026-11-20T04:00:00Z", open: "2600.10", high: "2604.00", low: "2597.50", close: "2601.25", volume: "3.25" }],
    provenance: { fetched_at: "2026-11-20T08:15:00Z", file_sha256: "a".repeat(64) }, order_flow: { recorded: false, reason: "ORDER_FLOW_NOT_RECORDED (SYNTHETIC)" } };
  const source = goldSource(body);
  assert.equal(source.data_quality.status, "RESEARCH");
  assert.equal(source.candles[0].metrics.close.value, "2601.25");
  assert.equal(source.candles[0].metrics.volume.unit, "PAXG");
  assert.equal(source.gold.asOf, "2026-11-20T08:15:00Z");
  assert.equal(goldDataToText(source.gold.asOf), "data to 2026-11-20 08:15 UTC");
  assert.equal(goldDataToText(null), "data to an unrecorded time");
  assert.deepEqual(goldSource({ candles: "x" }).candles, [], "an off-contract body draws nothing");
});

test("#713: order_flow note only when the API says not recorded; the API's reason stays on hover", () => {
  assert.deepEqual(orderFlowNote({ order_flow: { recorded: false, reason: "ORDER_FLOW_NOT_RECORDED (SYNTHETIC)" } }, "XAUUSDT"),
    { text: "Order flow not recorded for this symbol (XAUUSDT).", title: "ORDER_FLOW_NOT_RECORDED (SYNTHETIC)" });
  assert.equal(orderFlowNote({ order_flow: { recorded: true, reason: null } }, "BTCUSDT"), null);
  assert.equal(orderFlowNote({}, "BTCUSDT"), null, "no block (an older API): nothing is claimed");
});

test("#713 4b: unverified and unreadable recorder days carry units (1 day / 2 days)", () => {
  const view = (states) => ({ status: "ready", days: states.map((state, i) => ({ day: `2026-11-${String(i + 1).padStart(2, "0")}`, state })) });
  assert.equal(recordedStatusText(view(["unverified", "error", "error"])), "recorded (OF5) — not evidence · 0 days drawn · 1 day unverified (nothing drawn) · 2 days unreadable (nothing drawn)");
  assert.equal(recordedStatusText(view(["unverified", "unverified", "error"])), "recorded (OF5) — not evidence · 0 days drawn · 2 days unverified (nothing drawn) · 1 day unreadable (nothing drawn)");
});
