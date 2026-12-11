// UI Bundle 4 (#585) UI-IND + UI-TF unit tests. Every candle below is a
// SYNTHETIC fixture (round numbers), not a market observation.
import assert from "node:assert/strict";
import test from "node:test";
import {
  adx, anchoredVwap, atr, bollinger, donchian, ema, fairValueGaps, ichimoku, marketStructure, obv, pivotPoints,
  previousHighLow, relativeVolume, rsi, sma, stochRsi, supertrend, swingLiquidity, vwma, wma,
} from "../../apps/web/src/indicator-studies.mjs";
import {
  dialogFooter, dialogRows, navForSet, rowsForSet, studySettings, toggleRow, INDICATOR_ROWS,
} from "../../apps/web/src/indicator-catalog.mjs";
import { browserStudy } from "../../apps/web/src/study-series.mjs";
import {
  activeSeries, loadPreferences, savePreferences, shownIndicators, withActiveSeries,
} from "../../apps/web/src/workspace-state.mjs";
import { BINANCE_INTERVALS, timeframeOptions } from "../../apps/web/src/timeframes.mjs";

const HOUR = 3600_000;
const START = Date.parse("2026-01-05T00:00:00Z"); // a Monday, 00:00 UTC
// SYNTHETIC candles: [open, high, low, close, volume] per hour from START.
function candles(rows, step = HOUR) {
  return rows.map(([open, high, low, close, volume = 1], index) => ({
    source: { open_time: new Date(START + index * step).toISOString(), close_time: new Date(START + (index + 1) * step - 1).toISOString() },
    values: Object.fromEntries(Object.entries({ open, high, low, close, volume }).map(([key, numeric]) => [key, { numeric, exact: String(numeric) }])),
  }));
}
const round = (values) => values.map((value) => value === null ? null : Number(value.toFixed(6)));

test("moving averages: SMA, EMA (SMA seed), WMA and VWMA are deterministic and leave warm-up empty", () => {
  const values = [1, 2, 3, 4, 5, 6];
  assert.deepEqual(sma(values, 3), [null, null, 2, 3, 4, 5]);
  assert.deepEqual(round(ema(values, 3)), [null, null, 2, 3, 4, 5]);
  assert.deepEqual(round(ema([2, 4, 6, 20], 3)), [null, null, 4, 12]);
  assert.deepEqual(round(wma([1, 2, 3], 3)), [null, null, Number((14 / 6).toFixed(6))]);
  assert.deepEqual(vwma([10, 20], [1, 3], 2), [null, 17.5]);
});

test("oscillators and bands: RSI, ATR, Bollinger, Stoch RSI, ADX stay in range and use only past candles", () => {
  assert.deepEqual(rsi([1, 2, 3, 4], 3).slice(3), [100]);
  assert.equal(rsi([5, 5, 5, 5], 3)[3], null, "a flat window has no RSI, not 50");
  const series = candles([[10, 12, 9, 11], [11, 13, 10, 12], [12, 15, 11, 14], [14, 14, 12, 13]]);
  // #660 C6: true range starts at the second candle (as the backend ATR 14): TR = 3, 4, 2.
  assert.deepEqual(round(atr(series, 2)), [null, null, 3.5, 2.75]);
  const bands = bollinger([2, 4, 6], { period: 3, multiplier: 2 });
  assert.equal(bands.middle[2], 4);
  assert.equal(Number(bands.upper[2].toFixed(6)), Number((4 + 2 * Math.sqrt(8 / 3)).toFixed(6)));
  const closes = Array.from({ length: 40 }, (_, index) => 100 + Math.sin(index / 3) * 5 + index * 0.1);
  for (const value of [...stochRsi(closes).k, ...stochRsi(closes).d]) assert.ok(value === null || (value >= 0 && value <= 100));
  const trending = candles(Array.from({ length: 40 }, (_, index) => [100 + index, 101 + index, 99 + index, 100.5 + index]));
  const dmi = adx(trending, 14);
  assert.ok(dmi.adx.at(-1) > 90 && dmi.plus.at(-1) > dmi.minus.at(-1), "a steady rise is a strong up-trend");
  // No look-ahead: values up to candle i do not change when later candles arrive.
  assert.deepEqual(round(adx(trending.slice(0, 30), 14).adx), round(dmi.adx.slice(0, 30)));
});

test("channels, Supertrend, Ichimoku, OBV, relative volume and anchored VWAP", () => {
  const series = candles([[10, 11, 9, 10, 2], [10, 12, 10, 11, 4], [11, 13, 10, 12, 2], [12, 12, 8, 9, 4]]);
  assert.deepEqual(donchian(series, 2).upper, [null, 12, 13, 13]);
  assert.deepEqual(donchian(series, 2).lower, [null, 9, 10, 8]);
  assert.deepEqual(obv(series), [0, 4, 6, 2]);
  assert.deepEqual(relativeVolume(series, 2), [null, null, 2 / 3, 4 / 3]);
  // Anchored 2 candles back: typical prices 35/3 (volume 2) and 29/3 (volume 4).
  assert.deepEqual(round(anchoredVwap(series, 2)), [null, null, 11.666667, 10.333333]);
  const flipping = candles([...Array.from({ length: 15 }, (_, i) => [100 + i, 101 + i, 99 + i, 100.5 + i]), ...Array.from({ length: 15 }, (_, i) => [114 - i * 3, 115 - i * 3, 110 - i * 3, 111 - i * 3])]);
  const trend = supertrend(flipping, { period: 5, multiplier: 1 });
  assert.ok(trend.up.slice(5, 14).every((value) => value !== null), "up-trend side during the rise");
  assert.ok(trend.down.at(-1) !== null && trend.up.at(-1) === null, "flips to the down side after the fall");
  const cloud = ichimoku(candles(Array.from({ length: 60 }, (_, i) => [i, i + 1, i - 1, i])));
  assert.equal(cloud.spanA.slice(0, 51).every((value) => value === null), true, "spans start 26 candles after their inputs");
  assert.equal(cloud.lagging.at(-1), null, "the lagging line never draws a future close");
});

test("previous day/week high-low and pivots use complete UTC periods only", () => {
  // Two full UTC days of synthetic 1h candles; day 1 high 30 low 1, close 24.
  const rows = [...Array.from({ length: 24 }, (_, i) => [i + 1, i === 5 ? 30 : i + 2, i + 1, i + 1]),
    ...Array.from({ length: 24 }, (_, i) => [50, 51, 49, 50])];
  const series = candles(rows);
  const levels = previousHighLow(series, 3600, "day");
  assert.ok(levels.high.slice(0, 24).every((value) => value === null), "no previous day on screen for day 1");
  assert.deepEqual([levels.high[24].value, levels.low[24].value], [30, 1]);
  const pivots = pivotPoints(series, 3600);
  const p = (30 + 1 + 24) / 3;
  assert.equal(pivots.p[30].value, p);
  assert.equal(pivots.r1[30].value, 2 * p - 1);
  assert.equal(pivots.s2[30].value, p - 29);
  // A partly loaded first day is not used.
  assert.ok(previousHighLow(series.slice(3), 3600, "day").high.every((value) => value === null));
  assert.ok(previousHighLow(series, 3600, "week").high.every((value) => value === null), "no complete previous week on screen");
});

test("SMC visual aids: swings, BOS/CHoCH, fair value gaps and swing liquidity are deterministic", () => {
  const series = candles([
    [10, 11, 9, 10], [10, 12, 10, 11], [11, 15, 11, 14], [14, 13, 12, 12], [12, 12, 10, 11],
    [11, 12, 9, 10], [10, 11, 8, 9], [9, 13, 9, 12], [12, 16, 12, 16], [16, 17, 15, 16],
    [16, 16, 13, 14], [14, 14, 7, 7.5],
  ]);
  const events = marketStructure(series, 2);
  assert.deepEqual(events.map(({ kind, direction, from, to }) => [kind, direction, from, to]), [["BOS", "up", 2, 8], ["CHoCH", "down", 6, 11]]);
  const gaps = fairValueGaps(candles([[10, 11, 9, 10], [10, 14, 10, 13], [13, 15, 12, 14], [14, 14, 9, 10]]));
  assert.deepEqual(gaps.map(({ direction, from, top, bottom, filled, to }) => [direction, from, top, bottom, filled, to]), [["up", 0, 12, 11, true, 3]]);
  const liquidity = swingLiquidity(series, 2);
  assert.ok(liquidity.some((level) => level.type === "high" && level.price === 15 && level.swept));
  const shapes = browserStudy("smc-structure", series, {}, 3600).shapes;
  assert.deepEqual(shapes.map((shape) => shape.label), ["BOS", "CHoCH"]);
});

test("dialog state: Beginner set of 7, Pro set adds the rest; nav shows only categories in the set", () => {
  assert.deepEqual(rowsForSet("beginner").map((row) => row.name), [
    "Moving average", "Bollinger Bands", "RSI", "Volume", "VWAP", "Previous day / week high-low", "ATR"]);
  assert.equal(rowsForSet("pro").length, INDICATOR_ROWS.length);
  assert.deepEqual(navForSet("beginner").map((group) => group.items), [["All", "Active"], ["Trend", "Volatility", "Price action", "Volume"]]);
  assert.deepEqual(navForSet("pro").at(-1).items, ["Order flow", "Delta & CVD"]);
  const active = ["ema-20", "bollinger-bands-20", "volume"];
  assert.deepEqual(dialogRows({ set: "beginner", category: "Active", active }).map((row) => row.id), ["ma", "bollinger", "volume"]);
  assert.deepEqual(dialogRows({ set: "pro", query: "keltner" }).map((row) => row.id), ["keltner"]);
  assert.equal(dialogFooter("beginner", active), "3 of 7 indicators active · Beginner set");
  const orderFlow = dialogRows({ set: "pro", category: "Order flow" });
  assert.deepEqual(orderFlow.map((row) => [row.id, row.addable, row.readiness.badge]), [
    ["footprint", false, "Needs data"], ["imbalance", false, "Needs data"], ["absorption", false, "Needs data"]]);
  assert.deepEqual(dialogRows({ set: "pro", category: "Delta & CVD" }).map((row) => [row.id, row.kind, row.addable]), [
    ["volume-delta", "live", true], ["cvd", "live", true]]);
  const ma = INDICATOR_ROWS.find((row) => row.id === "ma");
  assert.deepEqual(toggleRow(ma, ["volume"]), ["volume", "ema-20"]);
  assert.deepEqual(toggleRow(ma, ["ema-20", "ema-50", "volume"]), ["volume"], "REMOVE drops every line of the row");
});

test("dialog choices persist per set and settings are clamped to their allowed values", () => {
  const values = new Map();
  const storage = { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) };
  let preferences = loadPreferences(storage);
  preferences = withActiveSeries(preferences, ["ema-20", "prev-hl"]);
  preferences = withActiveSeries({ ...preferences, mode: "pro" }, ["macd-12-26-9", "supertrend", "volume"]);
  savePreferences(storage, preferences);
  const loaded = loadPreferences(storage);
  assert.deepEqual(activeSeries(loaded), ["macd-12-26-9", "supertrend", "volume"]);
  assert.deepEqual(activeSeries({ ...loaded, mode: "beginner" }), ["ema-20", "prev-hl"], "Beginner keeps its own choice, volume off");
  assert.deepEqual(shownIndicators(withActiveSeries({ ...loaded, mode: "beginner" }, ["macd-12-26-9", "rsi-14"])), ["rsi-14"], "Pro-only series never enter Beginner");
  assert.deepEqual(studySettings("ma-custom", { type: "EMA", period: 9999, source: "<script>", color: "red" }),
    { type: "EMA", period: 20, source: "close", color: "#4ade80" });
  values.set("spot-research.desk-preferences.v1", "{broken");
  assert.deepEqual(activeSeries(loadPreferences(storage)), ["ema-20", "ema-50", "volume"], "#635 C4: Beginner defaults to two overlays plus Volume");
});

test("timeframes: every Binance interval is listed; only served ones can be chosen (TF1)", () => {
  assert.deepEqual(BINANCE_INTERVALS, ["1m", "3m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "8h", "12h", "1d", "3d", "1w", "1M"]);
  const options = timeframeOptions({ served: ["1h", "4h", "1d"], selected: "4h" });
  assert.deepEqual(options.filter((option) => option.available).map((option) => option.id), ["1h", "4h", "1d"]);
  assert.deepEqual(options.filter((option) => option.favorite).map((option) => option.label), ["15m", "1h", "4h", "1D"]);
  const fifteen = options.find((option) => option.id === "15m");
  assert.deepEqual([fifteen.available, fifteen.reason], [false, "data not available yet (TF1)"]);
  assert.deepEqual(options.find((option) => option.id === "1M").name, "1 month");
  assert.equal(options.find((option) => option.selected).id, "4h");
});

test("VWAP is anchored per UTC session, never cumulative over the loaded window; anchored VWAP starts where chosen", async () => {
  const { sessionVwap, anchoredVwapFrom } = await import("../../apps/web/src/indicator-studies.mjs");
  // SYNTHETIC: 2 full UTC days of 1h candles; day 1 typical 10, day 2 typical 20.
  const rows = [...Array.from({ length: 24 }, () => [10, 10, 10, 10, 1]), ...Array.from({ length: 24 }, () => [20, 20, 20, 20, 1])];
  const series = candles(rows);
  const values = sessionVwap(series, 3600);
  assert.equal(values[23].value, 10);
  assert.equal(values[24].value, 20, "resets at 00:00 UTC; a whole-window VWAP would be 10.4");
  assert.notEqual(values[23].segment, values[24].segment);
  assert.ok(sessionVwap(series.slice(3), 3600).slice(0, 21).every((value) => value === null), "a partly loaded first session has no value");
  const daily = sessionVwap(candles(rows.slice(0, 14), 86_400_000), 86_400);
  assert.equal(daily[0].segment, daily[6].segment, "daily candles use the UTC week");
  const anchored = anchoredVwapFrom(series, Date.parse("2026-01-05T22:00:00Z"));
  assert.deepEqual([anchored[21], anchored[22], anchored[24]].map((value) => value === null ? null : Number(value.toFixed(4))), [null, 10, 13.3333]);
});
