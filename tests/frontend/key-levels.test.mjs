// #516 Key levels (signal engine): what the chart draws from the #790 endpoint.
// Every response below is a SYNTHETIC fixture in the endpoint's shape (not real levels).
import assert from "node:assert/strict";
import test from "node:test";
import { chosenLevels, DEFAULT_KEY_LEVELS, KEY_LEVELS, KEY_LEVELS_KEY, keyLevelsView, loadKeyLevels, roleText, saveKeyLevels } from "../../apps/web/src/key-levels.mjs";

const both = ["LONG", "SHORT"];
const all = ["S1", "S2", "S3"].map((setup) => ({ setup, sides: both }));
const used = (name) => ({
  trigger: name.startsWith("prior_day") ? [{ setup: "S1", sides: both }, ...(name.endsWith("high") ? [{ setup: "S2", sides: ["SHORT"] }] : name.endsWith("low") ? [{ setup: "S2", sides: ["LONG"] }] : []), { setup: "S3", sides: both }]
    : name.startsWith("hours48") ? [{ setup: "S2", sides: [name.endsWith("high") ? "SHORT" : "LONG"] }] : [],
  second_level: name.startsWith("prior_week") ? all : [],
  target: all,
});
const PRICES = { prior_day_high: "128.5", prior_day_low: "121.2", prior_day_poc: "125.05", prior_day_vah: "127", prior_day_val: "122.4", hours48_high: "129.3", hours48_low: "120.6",
  prior_week_high: "131.75", prior_week_low: "105", prior_week_poc: "118.2", prior_week_vah: "124" };
const level = (name, price) => ({ name, group: name.replace(/_(high|low|poc|vah|val)$/, ""), label: `SYNTHETIC ${name}`, calculation: `SYNTHETIC calculation of ${name}.`,
  period: { start: "2026-12-20T00:00:00Z", end: "2026-12-21T00:00:00Z" }, price, used_by: used(name), inputs_sha256: "0".repeat(64) });
function synthetic({ status = "CURRENT", reason = null, forming = true } = {}) {
  return {
    notice: "SYNTHETIC", authority: { execution_authorized: false }, label: "Key levels (signal engine)", note: "SYNTHETIC note about the 48-hour levels.",
    rules_version: "practice-signals-v1", as_of: "2026-12-21T03:45:00Z",
    items: [{
      coin: "BTCUSDT", status, reason,
      levels: status === "CURRENT" ? Object.entries(PRICES).map(([name, price]) => level(name, price)) : [],
      left_out: status === "CURRENT" ? [{ ...level("prior_week_val", undefined), reason: "MISSING_DATA: SYNTHETIC week gap" }] : [],
      today_forming: forming
        ? { label: "still forming", used_by_signals: false, status: "FORMING", reason: null, as_of: "2026-12-21T03:45:00Z",
          levels: [["today_high", "126.9"], ["today_low", "123.3"], ["today_poc", "124.4"]].map(([name, price]) => ({ name, group: "today_forming", label: `SYNTHETIC ${name}`, calculation: "SYNTHETIC today.", period: { start: "2026-12-21T00:00:00Z", end: "2026-12-21T03:45:00Z" }, price })) }
        : { status: "UNAVAILABLE", reason: "STALE: SYNTHETIC", levels: [] },
    }],
  };
}
const times = { firstTime: "first", lastTime: "last", startAt: (iso) => `candle-at-${iso}` };

test("All: every served level as a line at its served price, labelled short name, prior-day / prior-week words and role; today forming from today's start", () => {
  const view = keyLevelsView(synthetic(), "BTCUSDT", DEFAULT_KEY_LEVELS, times);
  assert.equal(view.shapes.length, 11 + 3);
  const by = Object.fromEntries(view.shapes.map((shape) => [shape.label.split(" ").slice(0, 2).join(" "), shape]));
  assert.deepEqual([by["PDH prior-day"].price, by["PDH prior-day"].suffix, by["PDH prior-day"].className], [128.5, "trigger · target", "key-level key-level-prior_day key-level-high"]);
  assert.deepEqual([by["PWL prior-week"].price, by["PWL prior-week"].suffix], [105, "target · bonus"]);
  assert.equal(view.shapes.find((shape) => shape.label.startsWith("48H H")).suffix, "trigger · target");
  const today = view.shapes.find((shape) => shape.label.startsWith("T H"));
  assert.deepEqual([today.suffix, today.from, today.className], ["info only", "candle-at-2026-12-21T00:00:00Z", "key-level key-level-today key-level-high"]);
  assert.ok(view.shapes.filter((shape) => !shape.className.includes("today")).every((shape) => shape.from === "first" && shape.to === "last"));
  // Never recomputed: the prices are exactly the served ones.
  assert.deepEqual(view.prices.slice(0, 11), Object.values(PRICES).map(Number));
  // The left-out level is not drawn, and the legend says why.
  assert.equal(view.shapes.some((shape) => shape.label.startsWith("PW VAL")), false);
  assert.match(view.legend, /^All · signal engine, as of 2026-12-21 03:45 UTC · left out — PW VAL: MISSING_DATA: SYNTHETIC week gap$/);
});

test("hover title: how it is calculated, the UTC period, which setups use it; 48-hour levels carry the as-of note", () => {
  const view = keyLevelsView(synthetic(), "BTCUSDT", DEFAULT_KEY_LEVELS, times);
  const pdl = view.shapes.find((shape) => shape.label.startsWith("PDL")).title;
  assert.match(pdl, /^PDL — SYNTHETIC prior_day_low 121\.2 \(trigger · target\)\nSYNTHETIC calculation of prior_day_low\.\nUTC period: 2026-12-20 00:00 UTC to 2026-12-21 00:00 UTC\nTrigger for S1, S2 \(LONG\), S3; target for S1, S2, S3\.\nSignal engine levels — display only, not a signal\.$/);
  assert.match(view.shapes.find((shape) => shape.label.startsWith("PWH")).title, /strength bonus \(second level\) for S1, S2, S3/);
  assert.match(view.shapes.find((shape) => shape.label.startsWith("48H L")).title, /As of the latest 15m close \(2026-12-21 03:45 UTC\)\. SYNTHETIC note about the 48-hour levels\./);
  assert.match(view.shapes.find((shape) => shape.label.startsWith("T POC")).title, /Still forming — information only, never used by signals\./);
});

test("presets: Prior week only; Trigger levels only (prior day + 48-hour); Custom, each level on its own", () => {
  const names = (settings) => keyLevelsView(synthetic(), "BTCUSDT", settings, times).shapes.map((shape) => shape.label.split(" ")[0]);
  assert.deepEqual(names({ preset: "Prior week", custom: [] }), ["PWH", "PWL", "PW", "PW"]);
  assert.deepEqual(names({ preset: "Triggers", custom: [] }), ["PDH", "PDL", "PD", "PD", "PD", "48H", "48H"]);
  assert.deepEqual(names({ preset: "Custom", custom: ["hours48_low", "today_poc"] }), ["48H", "T"]);
  assert.equal(chosenLevels({ preset: "All" }).size, KEY_LEVELS.length);
});

test("fail closed: stale / engine not run / failed read / coin not evaluated draw nothing and say why", () => {
  const stale = keyLevelsView(synthetic({ status: "UNAVAILABLE", reason: "STALE: computed at 2026-12-20T23:45:00Z, before the current UTC day", forming: false }), "BTCUSDT", DEFAULT_KEY_LEVELS, times);
  assert.deepEqual([stale.shapes.length, stale.legend], [0, "not drawn: STALE: computed at 2026-12-20T23:45:00Z, before the current UTC day"]);
  const notRun = keyLevelsView(synthetic({ status: "UNAVAILABLE", reason: "NOT_COMPUTED_YET: the engine has not finished a run since it started", forming: false }), "BTCUSDT", DEFAULT_KEY_LEVELS, times);
  assert.match(notRun.legend, /^not drawn: NOT_COMPUTED_YET/);
  assert.deepEqual(keyLevelsView(null, "BTCUSDT", DEFAULT_KEY_LEVELS, { ...times, error: "The local research API is unreachable." }).shapes, []);
  assert.equal(keyLevelsView(synthetic(), "DOGEUSDT", DEFAULT_KEY_LEVELS, times).legend, "not drawn: DOGEUSDT is not evaluated by the signal engine");
  const bad = synthetic();
  bad.items[0].levels[0].price = "12e3";
  assert.equal(keyLevelsView(bad, "BTCUSDT", DEFAULT_KEY_LEVELS, times).shapes.some((shape) => shape.label.startsWith("PDH")), false, "an odd price is never drawn");
  assert.equal(roleText({ group: "today_forming" }), "info only");
});

test("settings: All by default, remembered; bad values fall back", () => {
  const values = new Map();
  const storage = { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) };
  assert.equal(loadKeyLevels(storage).preset, "All");
  saveKeyLevels(storage, { preset: "Custom", custom: ["prior_day_high", "nope"] });
  assert.deepEqual(loadKeyLevels(storage), { preset: "Custom", custom: ["prior_day_high"] });
  values.set(KEY_LEVELS_KEY, JSON.stringify({ preset: "Weird" }));
  assert.equal(loadKeyLevels(storage).preset, "All");
});
