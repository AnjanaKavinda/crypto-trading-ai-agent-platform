// #516 signal groups and conflicts: the pure rules. Every signal below is SYNTHETIC.
import assert from "node:assert/strict";
import test from "node:test";
import { colomboText, conflictNote, groupNote, groupTag, resultsByGroup, signalConflicts, signalGroups } from "../../apps/web/src/signal-groups.mjs";

const T = "2026-12-22T00:00:00Z";
let n = 0;
const sig = (extra) => ({ signal_id: `SYNTHETIC-${++n}`, coin: "BTCUSDT", timeframe: "4h", side: "LONG", setup: "S2", candle_close_time: T, status: "TRIGGERED", plan: { entry: "1.5" }, outcome: null, ...extra });

test("group: 3 or more with the same side, timeframe and candle close (any coins); 2 is not a group", () => {
  const three = [sig({ coin: "SOLUSDT" }), sig({ coin: "XRPUSDT" }), sig({ coin: "ETHUSDT", status: "CANCELLED" })];
  const groups = signalGroups([...three, sig({ side: "SHORT" }), sig({ timeframe: "1h" }), sig({ candle_close_time: "2026-12-22T04:00:00Z" })]);
  assert.equal(groups.size, 3);
  assert.deepEqual(groups.get(three[0].signal_id).coins, ["SOL", "XRP", "ETH"]);
  assert.equal(signalGroups([sig(), sig()]).size, 0);
  assert.equal(signalGroups([sig(), sig(), { signal_id: "bad", side: "UP" }]).size, 0, "malformed items are left out");
});

test("conflict: both open or waiting, same coin and timeframe, opposite side", () => {
  const long = sig({ coin: "SOLUSDT" });
  const short = sig({ coin: "SOLUSDT", side: "SHORT", status: "ACTIVE" });
  const closedShort = sig({ coin: "SOLUSDT", side: "SHORT", status: "CLOSED" });
  const otherTf = sig({ coin: "SOLUSDT", side: "SHORT", timeframe: "1h" });
  const conflicts = signalConflicts([long, short, closedShort, otherTf]);
  assert.deepEqual(conflicts.get(long.signal_id), [short]);
  assert.deepEqual(conflicts.get(short.signal_id), [long]);
  assert.equal(conflicts.has(closedShort.signal_id), false);
  assert.equal(conflicts.has(otherTf.signal_id), false);
  assert.match(conflictNote([short]).lines[0], /^BTCUSDT|^SOLUSDT 4h also has a waiting SHORT \(S2, signal 22 Dec 05:30 Colombo, entry 1\.5 not reached yet\)\.$/);
});

test("tag, note texts and Colombo time", () => {
  const items = [sig(), sig({ coin: "ETHUSDT" }), sig({ coin: "SOLUSDT" }), sig({ coin: "SOLUSDT", side: "SHORT", candle_close_time: "2026-12-20T16:00:00Z" }), sig({ coin: "ADAUSDT", side: "SHORT", candle_close_time: "2026-12-19T16:00:00Z" })];
  const groups = signalGroups(items);
  const conflicts = signalConflicts(items);
  assert.deepEqual(items.map((i) => groupTag(i.signal_id, groups, conflicts)), ["group of 3", "group of 3", "group of 3 · conflict", "conflict", "—"]);
  assert.equal(groupNote(groups.get(items[0].signal_id)).title, "⚠ Moves together with 2 other signals");
  assert.equal(colomboText("2026-12-21T18:45:00Z"), "22 Dec 00:15 Colombo");
  for (const line of [...groupNote(groups.get(items[0].signal_id)).lines, ...conflictNote([items[3]]).lines]) assert.doesNotMatch(line, /\b(buy|sell)\b/i);
});

test("results by group: exact decimal averages after costs, 'too few to judge' under 30", () => {
  const closed = (r, extra = {}) => sig({ status: "CLOSED", outcome: { result: "CLOSED", r_after_costs: r }, ...extra });
  const items = [closed("-1.0925"), closed("-1.0853", { coin: "ETHUSDT" }), closed("-1.0833", { coin: "SOLUSDT" }), closed("1.9500", { timeframe: "1h" }), sig({ status: "CANCELLED", outcome: { result: "CANCELLED", r_after_costs: null } })];
  assert.equal(resultsByGroup(items, signalGroups(items)), "Results by group (closed signals loaded, all coins, after costs; information only): single 1 (too few to judge) · grouped 3 (too few to judge)");
  assert.match(resultsByGroup([], new Map()), /single 0 \(too few to judge\) · grouped 0 \(too few to judge\)$/);
  const many = Array.from({ length: 30 }, (_, i) => closed(i % 2 ? "0.005" : "0.000", { timeframe: `tf${i}` }));
  assert.match(resultsByGroup(many, signalGroups(many)), /single 30, avg 0\.00 R · grouped 0/);
  const all = (r, count = 30) => resultsByGroup(Array.from({ length: count }, () => closed(r)), new Map());
  assert.match(all("0.0050"), /single 30, avg 0\.01 R · /, "half away from zero");
  assert.match(all("-0.0050"), /single 30, avg -0\.01 R · /);
  assert.match(all("1.9500", 29), /: single 29 \(too few to judge\) · /);
});
