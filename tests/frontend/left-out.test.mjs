// #516 the signals behind the numbers of "Signals the record did not take": list and number from one function. SYNTHETIC data only.
import assert from "node:assert/strict";
import test from "node:test";
import { leftOutView, unnamedText } from "../../apps/web/src/paper-record-state.mjs";
import { STATES, desk } from "./paper-record-fixture.mjs";
import { REASONS, UPDATED, leftBody, rowOf, several } from "./left-out-fixture.mjs";

const HOUR = 3_600_000;
const row = (view, reason) => view.rows.find((one) => one.reason === reason);

test("for each reason the list is as long as the number: from the record, from the check, from both, and with an older check (SYNTHETIC)", () => {
  const record = REASONS.flatMap((reason, at) => several(reason, at + 1, { from: 1 + at * 10 }));
  const today = REASONS.flatMap((reason, at) => several(reason, 2, { end: UPDATED + 24 * HOUR, from: 1 + at * 3 }));
  const old = REASONS.flatMap((reason, at) => several(reason, 3, { from: 100 + at * 3 })); // before the record's last day: it has them already
  for (const [given, add] of [[{ record }, [1, 0]], [{ today }, [0, 2]], [{ record, today }, [1, 2]], [{ record, today: old, since: "2027-01-07T00:00:00Z" }, [1, 0]], [{ record, today: [...old, ...today], since: "2027-01-07T00:00:00Z" }, [1, 2]]]) {
    const view = leftOutView(leftBody(given));
    REASONS.forEach((reason, at) => {
      const one = row(view, reason);
      assert.equal(one.count, add[0] * (at + 1) + add[1], reason);
      assert.equal(one.signals.length, one.count, reason);
      assert.equal(unnamedText(one), null);
      assert.deepEqual(one.signals.map((signal) => signal.at), one.signals.map((signal) => signal.at).sort((a, b) => b - a), "newest first");
    });
    const ids = view.rows.flatMap((one) => one.signals.map((signal) => signal.id));
    assert.equal(new Set(ids).size, ids.length, "each signal once");
  }
});

test("a signal in both parts is counted and listed once; at the same time by coin, then by rule (SYNTHETIC)", () => {
  const same = several(REASONS[2], 3, { end: UPDATED + 5 * HOUR });
  const view = leftOutView(leftBody({ record: same, today: same }));
  assert.deepEqual([row(view, REASONS[2]).count, row(view, REASONS[2]).signals.length], [3, 3]);
  const at = UPDATED - HOUR;
  const mixed = [rowOf("t3-4h", "BTCUSDT", "short", at, REASONS[4]), rowOf("t1-4h", "SOLUSDT", "long", at, REASONS[4]), rowOf("r2-1h", "BTCUSDT", "long", at, REASONS[4]), rowOf("t1-4h", "ADAUSDT", "long", at, REASONS[4])];
  assert.deepEqual(row(leftOutView(leftBody({ record: mixed })), REASONS[4]).signals.map((one) => [one.coin, one.rule, one.time]),
    [["ADA", "New trend · T1 · 4-hour", "12 Jan, 04:30"], ["BTC", "Back to the average · R2 · 1-hour", "12 Jan, 04:30"], ["BTC", "Strong trend · T3 · 4-hour", "12 Jan, 04:30"], ["SOL", "New trend · T1 · 4-hour", "12 Jan, 04:30"]]);
});

test("fewer are named than counted; an empty record; an unknown reason; the words under the table (SYNTHETIC)", () => {
  const counts = { [REASONS[2]]: 17, "a new reason": 2 };
  const today = several(REASONS[2], 1, { end: UPDATED + 3 * HOUR });
  const some = leftOutView(leftBody({ counts, named: false, today }));
  assert.equal(unnamedText(row(some, REASONS[2])), "1 of 18 signals is listed. The other 17 can’t be named now. The number itself is right.");
  const none = leftOutView(leftBody({ counts: { [REASONS[2]]: 18, [REASONS[0]]: 1 }, named: false }));
  assert.equal(unnamedText(row(none, REASONS[2])), "These 18 signals can’t be named now. The number itself is right.");
  assert.equal(unnamedText(row(none, REASONS[0])), "This signal can’t be named now. The number itself is right.");
  assert.equal(unnamedText({ count: 18, signals: [1, 2, 3] }), "3 of 18 signals are listed. The other 15 can’t be named now. The number itself is right.");
  const unknown = leftOutView(leftBody({ record: several("a new reason", 2) }));
  assert.deepEqual([row(unknown, "a new reason").text, row(unknown, "a new reason").signals.length], ["a new reason", 2]);
  const empty = leftOutView(leftBody());
  assert.deepEqual(empty.rows.map((one) => [one.count, one.signals.length]), REASONS.map(() => [0, 0]));
  assert.equal(empty.foot, "0 signals, last check 12 Jan, 13:31. The numbers can grow after each check.");
  assert.deepEqual(leftOutView(desk((b) => { STATES["first-day"].change(b); b.today.since = "2026-12-29T00:00:00Z"; })).rows, []);
  assert.equal(leftOutView(leftBody({ record: several(REASONS[0], 22), checked: "2027-01-14T03:01:00Z" })).foot, "22 signals, last check 14 Jan, 08:31. The numbers can grow after each check. Press a row to see its signals.");
  assert.equal(leftOutView(leftBody({ record: several(REASONS[0], 1), checked: null })).foot, "1 signal. The numbers can grow after each check. Press a row to see its signals.");
});

test("nothing of a price or a result is in the list (SYNTHETIC)", () => {
  const record = several(REASONS[4], 3).map((one) => ({ ...one, entry_price: "4321.99", result_after_costs_1_5x_usdt: "8.88", page: { status: "SHOWN", signal_close: "4321.99" } }));
  const view = leftOutView(leftBody({ record }));
  assert.deepEqual(Object.keys(row(view, REASONS[4]).signals[0]).sort(), ["at", "coin", "id", "rule", "side", "time"]);
  assert.doesNotMatch(JSON.stringify(view), /4321|8\.88/);
});
