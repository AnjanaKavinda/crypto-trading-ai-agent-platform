// #516 Signal levels on the chart: rows, sizing and ticks from the signal's own
// stored levels. Every signal below is SYNTHETIC (the design board's illustrative
// numbers; not a real signal, not market data).
import assert from "node:assert/strict";
import test from "node:test";
import { futuresSizing } from "../../apps/web/src/futures-sizing.mjs";
import { loadPractice, PRACTICE_KEY } from "../../apps/web/src/practice-signals.mjs";
import { LEVELS_FOOTNOTE, levelSource, levelsSignal, signalLevels, sizingWords } from "../../apps/web/src/signal-levels.mjs";

const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const SYNTHETIC = {
  signal_id: id(1), market: "usdm", coin: "BTCUSDT", timeframe: "4h", setup: "S2", side: "LONG", status: "TRIGGERED", stars: 2,
  candle_close_time: "2026-12-20T08:00:00Z", level: { name: "prior_day_val", price: "45530" },
  plan: { entry: "45530", stop: "43672", target: "51104", target_level: "prior_week_high", reward_to_risk: "3.00",
    levels_in_the_way: [{ name: "prior_day_poc", price: "46820" }, { name: "hours48_high", price: "48190" }] },
  costs: { round_trip_percent: "0.16" },
};
const SETTINGS = { account: "1000", risk: "1", leverage: "3", maintenance: "0.4" };

test("rows: target, levels in the way (farthest first), entry, stop — source, price, R, move and profit if reached after costs", () => {
  const view = signalLevels(SYNTHETIC, SETTINGS);
  assert.deepEqual(view.rows.map(({ role, source, price, r, move, usdt }) => [role, source, price, r, move, usdt]), [
    ["Target", "last week's high", "51104", "+3.0R", "+12.2%", "+29.6"],
    ["In the way", "48h high", "48190", "+1.4R", "+5.8%", "+13.9"],
    ["In the way", "prior-day POC", "46820", "+0.7R", "+2.8%", "+6.6"],
    ["Entry", "setup level: prior-day VAL", "45530", "0", "—", "—"],
    ["Stop", "beyond the setup's low", "43672", "−1.0R", "−4.1%", "−10.4"],
  ]);
  // #516 polish: stored prior-day / prior-week levels are marked "(at signal time)" on the chart; 48h is not.
  assert.deepEqual(view.rows.map((row) => row.atSignalTime), [true, false, true, true, false]);
  assert.deepEqual(view.ticks.map((tick) => [tick.label, tick.value]), [["1R", 47388], ["2R", 49246], ["3R", 51104]]);
  assert.match(LEVELS_FOOTNOTE, /^\* profit if price reaches the level, after costs \(0\.16% round trip; 0\.20% altcoins, per v1\); funding not included\. Leverage changes the margin, not the profit\.$/);
});

test("sizing: futures-sizing.mjs (isolated 1–3×): risk, position, margin, liquidation; a red warning when liquidation comes before the stop", () => {
  const view = signalLevels(SYNTHETIC, SETTINGS);
  assert.deepEqual([view.sizing.riskAmount, view.sizing.notional, view.sizing.margin, view.sizing.liquidationPrice, view.sizing.liquidationBeforeStop],
    ["10.00", "245.04", "81.68", "30535.45348510", false]);
  assert.deepEqual(sizingWords(view), { text: "→ risk 10.00 USDT · position 245.04 USDT · margin 81.68 USDT (3× isolated) · liquidation ≈ 30535.45348510 ✓ beyond the stop", warn: false });
  // Leverage changes the margin, not the profit.
  const one = signalLevels(SYNTHETIC, { ...SETTINGS, leverage: "1" });
  assert.equal(one.sizing.margin, "245.04");
  assert.deepEqual(one.rows.map((row) => row.usdt), view.rows.map((row) => row.usdt));
  // SYNTHETIC wide stop: liquidation at 3× comes before it.
  const wide = signalLevels({ ...SYNTHETIC, side: "SHORT", plan: { ...SYNTHETIC.plan, entry: "100", stop: "140", target: "20", levels_in_the_way: [] } }, SETTINGS);
  assert.equal(wide.sizing.liquidationBeforeStop, true);
  assert.equal(sizingWords(wide).warn, true);
  assert.match(sizingWords(wide).text, /liquidation ≈ 132\.93333300 comes BEFORE the stop/);
  // No maintenance rate: the position is still sized; the liquidation is said to be unknown, never guessed.
  const unknown = signalLevels(SYNTHETIC, { ...SETTINGS, maintenance: "" });
  assert.equal(unknown.sizing.notional, "245.04");
  assert.equal(unknown.sizing.liquidationPrice, null);
  assert.match(sizingWords(unknown).text, /liquidation: enter the maintenance-margin rate/);
  // Spot: no leverage.
  assert.match(sizingWords(signalLevels({ ...SYNTHETIC, market: "spot" }, SETTINGS)).text, /Spot: no leverage$/);
});

test("futures-sizing: an explicit null maintenance rate sizes without liquidation; an empty one still fails as before", () => {
  const base = { account: "1000", riskPct: "1", leverage: "2", side: "long", entry: "100", stop: "98" };
  const sized = futuresSizing({ ...base, maintenancePct: null });
  assert.deepEqual([sized.ok, sized.notional, sized.liquidationDistance, sized.liquidationPrice, sized.skip], [true, "500.00", null, null, false]);
  assert.equal(futuresSizing({ ...base, maintenancePct: "" }).ok, false);
  const known = futuresSizing({ ...base, maintenancePct: "0.5" });
  assert.deepEqual([known.liquidationDistance, known.liquidationPrice, known.liquidationBeforeStop], ["49.50%", "50.50000000", false]);
});

test("which signal: the selected one on this chart, else the newest active one; S4 and signals without a target never", () => {
  const older = { ...SYNTHETIC, signal_id: id(2), candle_close_time: "2026-12-19T08:00:00Z" };
  const closed = { ...SYNTHETIC, signal_id: id(3), status: "CLOSED", outcome: { result: "CLOSED" }, candle_close_time: "2026-12-20T12:00:00Z" };
  const s4 = { ...SYNTHETIC, signal_id: id(4), setup: "S4", plan: { entry: "1", stop: "0.9", target: null, target_text: "exit by rule" }, candle_close_time: "2026-12-21T00:00:00Z" };
  assert.equal(levelsSignal([older, SYNTHETIC, closed, s4], null).signal_id, id(1));
  assert.equal(levelsSignal([older, SYNTHETIC, closed, s4], id(3)).signal_id, id(3), "a selected closed signal shows its levels");
  assert.equal(levelsSignal([s4], id(4)), null);
  assert.equal(levelsSignal([], null), null);
  assert.equal(levelSource("hours48_low"), "48h low");
  assert.equal(levelSource("new_level"), "new level", "an unknown key is shown as served");
});

test("settings: levels on by default; leverage 1–3× and the maintenance rate are kept in this browser, bad values fall back", () => {
  const memory = (value) => ({ getItem: (key) => (key === PRACTICE_KEY ? value : null) });
  const fresh = loadPractice(memory(null));
  assert.deepEqual([fresh.levels, fresh.leverage, fresh.maintenance, fresh.boxes], [true, "1", "", false]);
  const odd = loadPractice(memory(JSON.stringify({ levels: false, leverage: "5", maintenance: "150" })));
  assert.deepEqual([odd.levels, odd.leverage, odd.maintenance], [false, "1", ""]);
  assert.deepEqual(loadPractice(memory(JSON.stringify({ leverage: "3", maintenance: "0.4" }))).leverage, "3");
});
