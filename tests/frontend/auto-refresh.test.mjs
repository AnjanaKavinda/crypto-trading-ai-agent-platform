// CE6 auto-refresh while viewing (#598). Fake timers and clock; no network.
import assert from "node:assert/strict";
import test from "node:test";
import { closeMissed, createAutoRefresh, nextRefreshAt } from "../../apps/web/src/auto-refresh.mjs";

const at = (iso) => Date.parse(iso);

test("next refresh: 5 s after the next candle close, for each timeframe and across a UTC day", () => {
  assert.equal(nextRefreshAt(at("2026-12-05T12:34:56Z"), 3600), at("2026-12-05T13:00:05Z"));
  assert.equal(nextRefreshAt(at("2026-12-05T12:34:56Z"), 4 * 3600), at("2026-12-05T16:00:05Z"));
  assert.equal(nextRefreshAt(at("2026-12-05T23:59:59Z"), 86400), at("2026-12-06T00:00:05Z"), "UTC day boundary");
  assert.equal(nextRefreshAt(at("2026-12-05T13:00:03Z"), 3600), at("2026-12-05T13:00:05Z"), "inside the delay the just-closed candle is still due");
  assert.equal(nextRefreshAt(at("2026-12-05T13:00:06Z"), 3600), at("2026-12-05T14:00:05Z"));
  assert.equal(closeMissed(at("2026-12-05T12:50:00Z"), at("2026-12-05T13:10:00Z"), 3600), true);
  assert.equal(closeMissed(at("2026-12-05T13:01:00Z"), at("2026-12-05T13:50:00Z"), 3600), false);
});

function harness({ refresh, timeframe = 3600, start = "2026-12-05T12:59:58Z" } = {}) {
  let clock = at(start);
  const timers = [];
  const listeners = {};
  const document = { hidden: false, addEventListener: (type, fn) => { listeners[type] = fn; }, removeEventListener() {} };
  const statuses = [];
  const calls = [];
  const auto = createAutoRefresh({
    refresh: refresh ?? (async () => { calls.push(clock); }),
    timeframeSeconds: () => timeframe,
    enabled: () => true,
    onStatus: (status) => statuses.push(status),
    now: () => clock,
    setTimeout: (fn, ms) => { const timer = { fn, at: clock + ms, done: false }; timers.push(timer); return timer; },
    clearTimeout: (timer) => { if (timer) timer.done = true; },
    document,
  });
  const advance = async (ms) => {
    clock += ms;
    for (const timer of timers) if (!timer.done && timer.at <= clock) { timer.done = true; await timer.fn(); }
    await new Promise((resolve) => setImmediate(resolve));
  };
  return { auto, advance, calls, statuses, document, listeners, setClock: (iso) => { clock = at(iso); }, timers };
}

test("one refresh per close; the status names the next refresh", async () => {
  const { auto, advance, calls, statuses } = harness();
  auto.schedule();
  assert.equal(statuses.at(-1).text, "Auto-refresh on · next 13:00:05 UTC");
  await advance(7_000);
  assert.equal(calls.length, 1);
  assert.equal(new Date(calls[0]).toISOString(), "2026-12-05T13:00:05.000Z");
  assert.equal(statuses.at(-1).text, "Auto-refresh on · next 14:00:05 UTC");
  await advance(30_000);
  assert.equal(calls.length, 1, "no second refresh for the same close");
});

test("hidden tab pauses; on return only one refresh for the missed closes", async () => {
  const { auto, advance, calls, document, listeners, setClock } = harness();
  auto.schedule();
  document.hidden = true;
  listeners.visibilitychange();
  setClock("2026-12-05T15:30:00Z"); // two closes missed while hidden
  await advance(0);
  assert.equal(calls.length, 0, "nothing runs while hidden");
  document.hidden = false;
  listeners.visibilitychange();
  await advance(0);
  assert.equal(calls.length, 1, "one refresh, not one per missed close");
});

test("rate-limited: at most two retries with backoff; already running (#667 M5): one retry; other failures keep the reason", async () => {
  let attempts = 0;
  const limited = harness({ refresh: async () => { attempts += 1; throw Object.assign(new Error("limited"), { code: "REFRESH_RATE_LIMITED" }); } });
  limited.auto.schedule();
  await limited.advance(7_000);
  await limited.advance(1_499);
  assert.equal(attempts, 1, "waits at least 1.5 s");
  await limited.advance(1);
  await limited.advance(3_000);
  assert.equal(attempts, 3, "first try + two retries");
  assert.match(limited.statuses.at(-1).text, /^Auto-refresh failed: REFRESH_RATE_LIMITED · next 14:00:05 UTC$/);
  let busyAttempts = 0;
  const busy = harness({ refresh: async () => { busyAttempts += 1; throw Object.assign(new Error("busy"), { code: "REFRESH_ALREADY_RUNNING" }); } });
  busy.auto.schedule();
  await busy.advance(7_000);
  await busy.advance(5_000);
  await busy.advance(10_000);
  assert.equal(busyAttempts, 2, "first try + one retry");
  assert.match(busy.statuses.at(-1).text, /^Auto-refresh failed: refresh still in progress elsewhere · next 14:00:05 UTC$/);
  const failing = harness({ refresh: async () => { throw new Error("The local research API is unreachable."); } });
  failing.auto.schedule();
  await failing.advance(7_000);
  assert.equal(failing.statuses.at(-1).state, "failed");
  assert.match(failing.statuses.at(-1).text, /unreachable/);
});
