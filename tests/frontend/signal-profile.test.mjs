// #516 Signal profile (auto FRVP around a signal): the range rule, the zones, and the
// card's plain words. Every candle and signal below is SYNTHETIC (labelled; not
// market data, not real signals or results).
import assert from "node:assert/strict";
import test from "node:test";
import { MIN_ZONE_ROWS, profileLimits, profileRangeText, profileRows, profileZones, rangeNote, signalProfile, whereIs } from "../../apps/web/src/signal-profile.mjs";

const H = 3_600_000;
const T0 = Date.parse("2026-12-01T00:00:00Z");
const iso = (ms) => new Date(ms).toISOString().replace(".000Z", "Z");
const n = (value) => ({ numeric: value });
// SYNTHETIC candle: high h, low h - 1, close h - 0.5, volume v.
const candle = (i, h, v = 10) => ({ source: { open_time: iso(T0 + i * H) }, values: { open: n(h - 0.5), high: n(h), low: n(h - 1), close: n(h - 0.5), volume: n(v) } });
const series = (highs) => highs.map((h, i) => candle(i, h));
const signal = (extra) => ({ signal_id: "synthetic", market: "usdm", coin: "BTCUSDT", timeframe: "1h", side: "LONG", level: { name: "hours48_low", price: "100" },
  plan: { entry: "100.5", stop: "99.0", target: "112.0", levels_in_the_way: [{ name: "prior_day_poc", price: "106.0" }] }, ...extra });

// SYNTHETIC highs: an older swing high (index 3, 115), the latest one above the level
// (index 9, 112), a swing high BELOW the level after it (index 15, 99.6, never used for a
// LONG), and a swing high at index 19 not yet confirmed at the signal candle (index 20).
const HIGHS = [108, 110, 112, 115, 112, 110, 108, 109, 111, 112, 110, 108, 106, 104, 101, 99.6, 99, 98, 99, 101, 100.5];

test("range: the latest confirmed swing on the far side of the setup level, to the signal candle", () => {
  const candles = series(HIGHS);
  const sp = signalProfile(candles, signal({ candle_close_time: iso(T0 + 21 * H) }), H);
  assert.equal(sp.ok, true);
  assert.deepEqual([sp.swing.type, sp.swing.index, sp.swing.price], ["high", 9, 112]);
  // A 12-hour swing-to-signal range on 21 loaded 1h candles: extended back toward 48 hours, to the first loaded candle.
  assert.deepEqual([sp.from, sp.to, sp.applied, sp.loadedHours], [0, 20, "extended", 21]);
  assert.equal(sp.profile.rows, 40);
  // SHORT: a swing low below the level (index 17, low 97) is the far side.
  const short = signalProfile(candles, signal({ side: "SHORT", level: { name: "prior_day_high", price: "101" }, plan: { entry: "100.5", stop: "102", target: "95" }, candle_close_time: iso(T0 + 21 * H) }), H);
  assert.deepEqual([short.swing.type, short.swing.index, short.from, short.to], ["low", 17, 0, 20]);
});

test("range: fail closed, with a reason, when the candle or a far-side swing is missing", () => {
  const candles = series(HIGHS);
  assert.match(signalProfile(candles, signal({ candle_close_time: iso(T0 + 90 * H) }), H).reason, /signal's candle is not in the candles on screen/);
  assert.match(signalProfile(candles, signal({ level: { name: "x", price: "200" }, candle_close_time: iso(T0 + 21 * H) }), H).reason, /No confirmed swing high above the setup level/);
  assert.match(signalProfile(candles, signal({ level: null, plan: { entry: "bad" }, candle_close_time: iso(T0 + 21 * H) }), H).reason, /no stored setup level/);
});

// A hand-made profile (SYNTHETIC volumes), rows of 1 from 0.
const profileOf = (volumes, extra = {}) => ({ rows: volumes.length, bins: volumes.map((volume, i) => ({ lower: i, upper: i + 1, volume })), ...extra });

test("zones: top 20% rows are high-volume; bottom 20% rows between two high-volume areas are low-volume; adjacent rows merged", () => {
  // 10 rows → 2 per kind. High: rows 8 (10) and 2 (9). Bottom: row 3 (0) and row 1 (1, beats row 7 on the tie by the lower row);
  // row 1 has no high-volume row below it, so only row 3 is a low-volume zone.
  assert.deepEqual(profileZones(profileOf([5, 1, 9, 0, 8, 2, 7, 1, 10, 3]), { minRows: 1 }),
    [{ kind: "high", lower: 2, upper: 3 }, { kind: "low", lower: 3, upper: 4 }, { kind: "high", lower: 8, upper: 9 }]);
  // 20 rows → 4 per kind: high rows 2,3 and 15,16 merge into two zones; low rows 8,9,10 merge into one (row 0 is not between).
  const volumes = [0, 5, 20, 21, 6, 7, 8, 6, 1, 1, 1, 6, 7, 8, 6, 22, 23, 5, 6, 7];
  assert.deepEqual(profileZones(profileOf(volumes)),
    [{ kind: "high", lower: 2, upper: 4 }, { kind: "low", lower: 8, upper: 11 }, { kind: "high", lower: 15, upper: 17 }]);
});

test("card words: value area, inside a zone, at the edge of a zone; entry, stop, target and levels in the way", () => {
  const profile = profileOf([], { vah: 17, val: 2, pocLine: 15.5 });
  const sp = { profile, rowSize: 1, decimals: 1, zones: [{ kind: "high", lower: 15, upper: 17 }, { kind: "low", lower: 8, upper: 11 }] };
  assert.deepEqual(whereIs(16, sp), { text: "inside the value area · inside a high-volume zone (15.0–17.0): price often stalls or settles here", zone: "high" });
  assert.deepEqual(whereIs(11.6, sp), { text: "inside the value area · at the edge of a low-volume zone (8.0–11.0): price often moves fast here or turns at the edge", zone: "low" });
  assert.deepEqual(whereIs(20, sp), { text: "above VAH: outside the value area", zone: null });
  assert.deepEqual(whereIs(1, sp), { text: "below VAL: outside the value area", zone: null });
  const rows = profileRows({ plan: { entry: "9.5", stop: "1", target: "20", levels_in_the_way: [{ name: "prior_day_poc", price: "16" }] } }, sp, (name) => name.replaceAll("_", " "));
  assert.deepEqual(rows.map((row) => [row.role, row.price, row.zone]),
    [["Entry", "9.5", "low"], ["Stop", "1", null], ["Target", "20", null], ["In the way · prior day poc", "16", "high"]]);
});

test("short ranges: empty rows are never high-volume zones, low-volume zones never sit in empty space at the edges, and too few candles or rows give no zones", () => {
  // 40 rows (SYNTHETIC), volume only in rows 5–16: the high-volume rows all have volume; the empty rows
  // at both edges (the bottom 20% by volume) are not between two high-volume areas, so no low-volume zone.
  const volumes = Array.from({ length: 40 }, (_, i) => (i >= 5 && i <= 16 ? [3, 9, 4, 8, 2, 7, 5, 9, 3, 6, 8, 4][i - 5] : 0));
  const zones = profileZones(profileOf(volumes));
  assert.ok(zones.length > 0 && zones.every((zone) => zone.kind === "high"), JSON.stringify(zones));
  assert.ok(zones.every((zone) => zone.lower >= 5 && zone.upper <= 17), "every high-volume zone lies on rows with volume");
  // Fewer than MIN_ZONE_ROWS rows with volume: no zones at all (before the fix, empty rows filled the top 20%).
  assert.equal(MIN_ZONE_ROWS, 10);
  assert.equal(profileZones(profileOf(Array.from({ length: 40 }, (_, i) => (i % 8 === 0 ? 5 : 0)))), null);
  // A 4-candle range (swing high at index 9, signal candle 12) with only 13 hours loaded: extended back to the
  // first candle, and the card says so.
  const sp = signalProfile(series(HIGHS), signal({ level: { name: "x", price: "107" }, plan: { entry: "107.5", stop: "106.5", target: "112" }, candle_close_time: iso(T0 + 13 * H) }), H);
  assert.deepEqual([sp.ok, sp.swing.index, sp.from, sp.to, sp.applied, sp.loadedHours], [true, 9, 0, 12, "extended", 13]);
  assert.match(profileRangeText(sp), /\(Colombo\) · range extended to 48 hours \(only 13 hours loaded\) · POC /);
  // Too few rows with volume still give no zones, and the card says so.
  const thin = { ...sp, zones: [], zonesTooShort: true };
  assert.match(profileRangeText(thin), / · VAL [\d.]+ · range too short for zones$/);
  assert.ok(Number.isFinite(sp.profile.pocLine) && sp.profile.vah > sp.profile.val);
  assert.equal(whereIs(107.5, thin).zone, null);
});

// SYNTHETIC flat 1h candles (high 100, low 99) with one swing high (105) at index k: the only swing.
const spike = (count, k) => Array.from({ length: count }, (_, i) => candle(i, i === k ? 105 : 100));
const at = (to) => signal({ level: { name: "x", price: "101" }, plan: { entry: "101.5", stop: "100.5", target: "104" }, candle_close_time: iso(T0 + (to + 1) * H) });

test("range limits (defaults 48 hours and 1 week): short → extended to 48 hours, natural → as is, long → the last week", () => {
  // Short: swing 12 hours before the signal close → the last 48 hours (48 candles).
  const short = signalProfile(spike(300, 288), at(299), H);
  assert.deepEqual([short.swing.index, short.from, short.to, short.applied, short.loadedHours], [288, 252, 299, "extended", null]);
  assert.match(profileRangeText(short), /\(Colombo\) · range extended to 48 hours · POC /);
  // Natural: swing 60 hours before → from the swing, nothing said.
  const natural = signalProfile(spike(300, 240), at(299), H);
  assert.deepEqual([natural.from, natural.applied], [240, null]);
  assert.match(profileRangeText(natural), /\(Colombo\) · POC /);
  assert.doesNotMatch(profileRangeText(natural), /range (extended|limited)/);
  // Long: swing 200 hours before → only the last week (168 candles).
  const long = signalProfile(spike(300, 100), at(299), H);
  assert.deepEqual([long.swing.index, long.from, long.applied], [100, 132, "limited"]);
  assert.match(profileRangeText(long), /\(Colombo\) · range limited to the last week · POC /);
});

test("range limits are settings: other choices apply; unknown values fall back to the defaults; the minimum never exceeds the maximum", () => {
  assert.deepEqual(profileLimits({}), { minHours: 48, maxHours: 168 });
  assert.deepEqual(profileLimits({ profileMinHours: 24, profileMaxHours: 72 }), { minHours: 24, maxHours: 72 });
  assert.deepEqual(profileLimits({ profileMinHours: 96, profileMaxHours: 72 }), { minHours: 72, maxHours: 72 });
  assert.deepEqual(profileLimits({ profileMinHours: 5, profileMaxHours: 9999 }), { minHours: 48, maxHours: 168 });
  const custom = { minHours: 24, maxHours: 72 };
  assert.deepEqual([signalProfile(spike(300, 288), at(299), H, custom).from, signalProfile(spike(300, 288), at(299), H, custom).applied], [276, "extended"]);
  const long = signalProfile(spike(300, 200), at(299), H, custom);
  assert.deepEqual([long.from, long.applied], [228, "limited"]);
  assert.match(profileRangeText(long), / · range limited to the last 3 days · /);
});

test("signal profile: 'only N hours loaded' only when no earlier candle is loaded (SYNTHETIC candles)", () => {
  // SYNTHETIC 1h candles, a swing high 6 hours before the end; 'hours' = how many are loaded, 'gap' = missing indexes.
  const make = (hours, gap = []) => Array.from({ length: hours }, (_, i) => i).filter((i) => !gap.includes(i)).map((i) => candle(i, i === hours - 6 ? 120 : 105 + (i % 5) / 10, 10 + (i % 7)));
  const signalFor = (candles) => ({ side: "LONG", candle_close_time: new Date(Date.parse(candles.at(-1).source.open_time) + H).toISOString(), level: { price: "110" }, plan: { entry: "111", stop: "99", target: "130" } });
  // Only 30 hours loaded: extended, and says so.
  const few = make(30);
  const a = signalProfile(few, signalFor(few), H, { minHours: 48, maxHours: 168 });
  assert.equal(a.applied, "extended");
  assert.equal(a.from, 0);
  assert.equal(a.loadedHours, 30);
  assert.match(rangeNote(a), /\(only 30 hours loaded\)/);
  // 60 hours loaded but the 48-hour start falls in a gap: earlier candles are loaded, so no "only … loaded".
  const gapped = make(60, [12, 13]);
  const b = signalProfile(gapped, signalFor(gapped), H, { minHours: 48, maxHours: 168 });
  assert.equal(b.applied, "extended");
  assert.ok(b.from > 0);
  assert.equal(b.loadedHours, null);
  assert.equal(rangeNote(b), " · range extended to 48 hours");
});
