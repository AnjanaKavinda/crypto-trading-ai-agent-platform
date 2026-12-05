// 3-panel models (#590 review). Every input is SYNTHETIC, not market data.
import assert from "node:assert/strict";
import test from "node:test";
import { bucketSize, footprintDelta, footprintRows, liquidationModel, liquidationRows } from "../../apps/web/src/panel-models.mjs";

test("footprint: bid × ask per price bucket, 3:1 imbalances and candle delta", () => {
  const cells = new Map([["100.2", { bid: 1, ask: 4 }], ["100.7", { bid: 0, ask: 1 }], ["101.1", { bid: 3, ask: 0.5 }]]);
  assert.equal(bucketSize(10, 20), 0.5);
  const rows = footprintRows(cells, 1);
  assert.deepEqual(rows.map(({ low, bid, ask, imbalance }) => [low, bid, ask, imbalance]), [[101, 3, 0.5, "sell"], [100, 1, 5, "buy"]]);
  assert.equal(footprintDelta(cells), 1.5);
});

test("liquidation model: levels per assumed leverage, removed once price trades through them", () => {
  // SYNTHETIC candles: typical price 100, then a fall to 95.
  const candles = [{ high: 101, low: 99, close: 100, volume: 8 }, { high: 100, low: 95, close: 96, volume: 4 }];
  const bands = liquidationModel(candles, { leverage: [10, 50], maintenance: 0 });
  const first = bands.filter((band) => band.from === 0).map((band) => [band.side, band.leverage, Number(band.price.toFixed(2))]);
  // 50× long (98) was traded through by the 95 low; 10× long (90) and both shorts remain.
  assert.deepEqual(first, [["long", 10, 90], ["short", 10, 110], ["short", 50, 102]]);
  const rows = liquidationRows(bands, 5);
  assert.ok(rows.every((row) => row.weight >= 0 && row.weight <= 1));
  assert.equal(Math.max(...rows.map((row) => row.weight)), 1);
});
