// U1/U2 live-update basics (#516 owner-answer:desk-live-updates). SYNTHETIC times only.
import assert from "node:assert/strict";
import test from "node:test";
import { countdown, localTime, nextClose, researchAge, snapshotStale, snapshotsView, stampView, utcTitle } from "../../apps/web/src/freshness.mjs";
import { dataItem } from "../../apps/web/src/status-bar.mjs";
import { byNearness, nearness } from "../../apps/web/src/practice-signals-panel.mjs";

const NOW = Date.parse("2026-12-18T15:10:00Z"); // 20:40 in Colombo

test("times: Colombo HH:MM on screen (date added when not today), the exact UTC in the tooltip; read time when no time is served", () => {
  assert.equal(localTime("2026-12-18T15:00:00Z", NOW), "20:30");
  assert.equal(localTime("2026-12-15T16:31:48Z", NOW), "15 Dec 22:01");
  assert.equal(localTime("not a time", NOW), null);
  assert.equal(utcTitle("2026-12-18T15:00:00.123Z"), "2026-12-18 15:00:00 UTC");
  assert.deepEqual(stampView({ asOf: "2026-12-18T15:00:00Z", nowMs: NOW }), { text: "as of 20:30 (Colombo)", title: "2026-12-18 15:00:00 UTC", state: "ok" });
  assert.equal(stampView({ readAt: NOW, nowMs: NOW }).text, "read 20:40 (Colombo)");
  assert.deepEqual(stampView({ asOf: "2026-12-18T15:00:00Z", stale: "the reason", nowMs: NOW }).state, "stale");
});

test("fail-closed: a VALID snapshot turns STALE once no new candle has closed within the policy's freshness_seconds (the server's rule, re-applied as time passes)", () => {
  // SYNTHETIC 4h snapshot: last candle closed 12:00 UTC, policy freshness 4h, judged VALID at 15:49.
  const snapshot = { snapshot_id: "synthetic", timeframe: "4h", temporal_context: "CURRENT", as_of: "2026-12-18T12:00:45Z", freshness_cutoff: "2026-12-18T15:49:35Z",
    data_quality: { status: "VALID", policy: { freshness_seconds: 14400 } }, candles: [{ close_time: "2026-12-18T12:00:00Z" }] };
  const before = Date.parse("2026-12-18T16:00:00Z");
  const after = Date.parse("2026-12-18T16:00:01Z");
  assert.equal(snapshotStale(snapshot, before), null, "past freshness_cutoff (when it was judged) but still within 4h of the last close");
  assert.equal(dataItem(snapshot, before).value, "VALID · fresh");
  assert.equal(snapshotStale(snapshot, after), "no new candle since 17:30 (Colombo); stale since 21:30");
  const stale = dataItem(snapshot, after);
  assert.equal(stale.value, "STALE · no new candle");
  assert.equal(stale.state, "warning");
  assert.match(stale.title, /Stale: no new candle since/);
  // Not served: the timeframe's length.
  assert.equal(snapshotStale({ ...snapshot, data_quality: { status: "VALID" } }, after) !== null, true);
  // Historical cutoffs and non-VALID statuses keep their own words.
  assert.equal(dataItem({ ...snapshot, temporal_context: "HISTORICAL" }, after).value, "VALID · historical");
  assert.equal(dataItem({ ...snapshot, data_quality: { status: "STALE" } }, after).value, "STALE · stale");
  // Several coins: the oldest as_of, and which are stale.
  const fresh = { ...snapshot, as_of: "2026-12-18T11:00:00Z", candles: [{ close_time: "2026-12-18T16:00:00Z" }] };
  const view = snapshotsView([{ symbol: "BTCUSDT", snapshot }, { symbol: "ETHUSDT", snapshot: fresh }], after);
  assert.equal(view.text, "as of 16:30 (Colombo) · stale: BTC no new candle within the freshness limit, or not VALID");
  assert.match(researchAge("2026-12-15T16:31:48Z", NOW), /^research data fetched 15 Dec 22:01 \(Colombo\), 2 days ago; not refreshed automatically$/);
});

test("next checks: closes on the UTC grid with plain countdowns", () => {
  assert.equal(new Date(nextClose(NOW, 15)).toISOString(), "2026-12-18T15:15:00.000Z");
  assert.equal(new Date(nextClose(NOW, 60)).toISOString(), "2026-12-18T16:00:00.000Z");
  assert.equal(new Date(nextClose(NOW, 240)).toISOString(), "2026-12-18T16:00:00.000Z");
  assert.equal(new Date(nextClose(Date.parse("2026-12-18T15:15:00Z"), 15)).toISOString(), "2026-12-18T15:30:00.000Z", "at a close: the next one");
  assert.deepEqual([countdown(0), countdown(30_000), countdown(5 * 60_000), countdown(125 * 60_000)], ["now", "in <1 min", "in 5 min", "in 2 h 5 min"]);
});

test("nearness from the served distance in 1h ATRs, closest first; nothing guessed when it is not served", () => {
  assert.deepEqual(["0.05", "0.25", "0.26", "0.5", "0.51", "1.0", "1.01", "-0.2", null, undefined, "x"].map(nearness),
    ["Very close", "Very close", "Close", "Close", "Near", "Near", null, "Very close", null, null, null]);
  const sorted = byNearness([{ coin: "A", distance_atr_1h: "0.8" }, { coin: "B" }, { coin: "C", distance_atr_1h: "0.1" }, { coin: "D", distance_atr_1h: "0.8" }]);
  assert.deepEqual(sorted.map((item) => item.coin), ["C", "A", "D", "B"]);
});
