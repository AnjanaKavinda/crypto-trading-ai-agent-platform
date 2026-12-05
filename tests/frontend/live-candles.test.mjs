// Live candles never hide a time gap (#590 review). Candles are SYNTHETIC.
import assert from "node:assert/strict";
import test from "node:test";
import { contiguousLive } from "../../apps/web/src/live-candles.mjs";

const H = 3_600_000;
const T0 = Date.UTC(2026, 9, 16);
const candle = (open) => ({ source: { open_time: new Date(open).toISOString() } });
const validated = [candle(T0 - 2 * H), candle(T0 - H)];

test("live candles continuing the last validated candle are shown", () => {
  const { live, gap } = contiguousLive(validated, [candle(T0), candle(T0 + H)], H);
  assert.equal(live.length, 2);
  assert.equal(gap, null);
});

test("a missing stretch (catch-up stopped early) is a named gap; later candles are not shown", () => {
  const first = contiguousLive(validated, [candle(T0 + 3 * H), candle(T0 + 4 * H)], H);
  assert.deepEqual(first.live, []);
  assert.equal(first.gap, "3 candles missing after the last validated candle; later live candles are not shown");
  const middle = contiguousLive(validated, [candle(T0), candle(T0 + 2 * H)], H);
  assert.equal(middle.live.length, 1);
  assert.match(middle.gap, /^1 candle missing after the live catch-up/);
});

test("a failed catch-up is shown as the gap reason, never drawn as continuous", () => {
  assert.equal(contiguousLive(validated, [], H, "klines HTTP 451").gap, "live catch-up failed (klines HTTP 451)");
  const streamOnly = contiguousLive(validated, [candle(T0 + 5 * H)], H, "klines HTTP 451");
  assert.deepEqual(streamOnly.live, []);
  assert.match(streamOnly.gap, /^live catch-up failed \(klines HTTP 451\); later live candles are not shown$/);
  assert.equal(contiguousLive(validated, [], H).gap, null, "live view off: no gap");
});

test("live-only charts keep the newest contiguous run", () => {
  const { live, gap } = contiguousLive([], [candle(T0), candle(T0 + 2 * H), candle(T0 + 3 * H)], H);
  assert.deepEqual(live.map((item) => item.source.open_time), [new Date(T0 + 2 * H).toISOString(), new Date(T0 + 3 * H).toISOString()]);
  assert.match(gap, /not contiguous/);
});
