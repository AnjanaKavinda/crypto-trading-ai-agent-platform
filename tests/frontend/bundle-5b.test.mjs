// #614 UI Bundle 5b: pure mappings and geometry. Every input below is
// SYNTHETIC (labelled; not market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import { liveOnlyTimeframes, servedTimeframes, timeframeMode } from "../../apps/web/src/served-timeframes.mjs";
import { nextRefreshAt } from "../../apps/web/src/auto-refresh.mjs";

test("B0b served-timeframe mapping: every served interval is validated; live-only only where unserved", () => {
  const readiness = { served_intervals: { spot: ["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w"], futures: ["1h"] } };
  const served = servedTimeframes(readiness);
  assert.deepEqual(served, ["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w"]);
  assert.equal(timeframeMode("5m", served), "validated");
  assert.equal(timeframeMode("2h", served), "validated");
  assert.equal(timeframeMode("1M", served), "unavailable");
  assert.deepEqual(liveOnlyTimeframes(served), []);
  // A backend serving fewer intervals: short unserved ones stay live-only, longer ones crossed out.
  const partial = servedTimeframes({ served_intervals: { spot: ["5m", "1h", "4h", "1d", "bogus"] } });
  assert.deepEqual(partial, ["5m", "1h", "4h", "1d"]);
  assert.equal(timeframeMode("1m", partial), "live-only");
  assert.equal(timeframeMode("6h", partial), "unavailable");
  assert.deepEqual(liveOnlyTimeframes(partial), ["1m", "3m", "15m", "30m"]);
  // No readiness: the known validated set, nothing guessed.
  assert.deepEqual(servedTimeframes(null), ["1h", "4h", "1d"]);
  assert.deepEqual(servedTimeframes({ served_intervals: { spot: [] } }), ["1h", "4h", "1d"]);
  // Weekly candles close on Monday 00:00 UTC (auto-refresh follows).
  assert.equal(new Date(nextRefreshAt(Date.UTC(2026, 11, 10, 5), 604800, 5000)).toISOString(), "2026-12-14T00:00:05.000Z");
});
