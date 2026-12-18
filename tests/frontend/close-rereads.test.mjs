// U3 re-reads after candle closes (#516 owner-answer:desk-live-updates). SYNTHETIC data, no network.
import assert from "node:assert/strict";
import test from "node:test";
import { afterEachClose } from "../../apps/web/src/close-rereads.mjs";
import { createDesk } from "../../apps/web/src/desk-data.mjs";
import { createSnapshot } from "./spot-fixture.mjs";

function fakeClock(start) {
  let now = start;
  const timers = [];
  return {
    now: () => now,
    setTimeout: (fn, ms) => { const t = { at: now + ms, fn }; timers.push(t); return t; },
    clearTimeout: (t) => { const i = timers.indexOf(t); if (i >= 0) timers.splice(i, 1); },
    advance(ms) {
      const end = now + ms;
      for (;;) {
        timers.sort((a, b) => a.at - b.at);
        const next = timers[0];
        if (!next || next.at > end) break;
        timers.shift();
        now = next.at;
        next.fn();
      }
      now = end;
    },
  };
}
const fakeDocument = () => {
  const listeners = [];
  return { hidden: false, addEventListener: (_, fn) => listeners.push(fn), removeEventListener() {}, show(hidden) { this.hidden = hidden; listeners.forEach((fn) => fn()); } };
};

test("after each close: one run a minute after each close on the timeframe's grid; none while hidden; one catch-up on return", () => {
  const clock = fakeClock(Date.parse("2026-12-18T15:10:00Z"));
  const document = fakeDocument();
  const runs = [];
  afterEachClose({ seconds: () => 3600, run: () => runs.push(new Date(clock.now()).toISOString()), now: clock.now, setTimeout: clock.setTimeout, clearTimeout: clock.clearTimeout, document });
  clock.advance(2 * 3600_000);
  assert.deepEqual(runs, ["2026-12-18T16:01:00.000Z", "2026-12-18T17:01:00.000Z"]);
  document.show(true);
  clock.advance(2 * 3600_000); // 19:10, two closes passed while hidden
  assert.equal(runs.length, 2, "nothing read while hidden");
  document.show(false);
  assert.equal(runs.length, 3, "one catch-up read on return, not one per missed close");
  clock.advance(30 * 60_000);
  assert.equal(runs.length, 3);
  clock.advance(31 * 60_000);
  assert.deepEqual(runs.at(-1), "2026-12-18T20:01:00.000Z");
});

test("desk.reread: the other coins' stored snapshots are read again; the coin on screen is left alone; a failed read keeps the earlier entry; listeners are told once", async () => {
  const COINS = [["BTC-USDT-SPOT", "BTCUSDT"], ["ETH-USDT-SPOT", "ETHUSDT"], ["SOL-USDT-SPOT", "SOLUSDT"]];
  const reads = [];
  let failing = null;
  let end = Date.parse("2026-12-18T12:00:00Z");
  const respond = (body, status = 200) => ({ ok: status < 400, status, json: async () => body });
  const fetcher = async (url) => {
    const { pathname, searchParams } = new URL(url, "http://127.0.0.1");
    if (pathname.endsWith("/symbols")) return respond({ provider: "binance-spot-public", redistribution: "NOT_AUTHORIZED", instruments: COINS.map(([instrument_id, symbol]) => ({ instrument_id, symbol, venue_id: "BINANCE-SPOT", eligibility: "CHECKED_ON_EACH_REFRESH" })) });
    if (pathname.endsWith("/readiness")) return respond({ code: "SYNTHETIC_NOT_SERVED" }, 404);
    const instrumentId = pathname.split("/").at(-2);
    reads.push(instrumentId);
    if (instrumentId === failing) return respond({ code: "SYNTHETIC_UNAVAILABLE" }, 503);
    const symbol = COINS.find(([id]) => id === instrumentId)[1];
    return respond(createSnapshot({ instrumentId, symbol, timeframe: searchParams.get("timeframe"), count: 501, endTime: end }));
  };
  const desk = createDesk({ fetcher, storage: null, search: "?instrument=BTC-USDT-SPOT&timeframe=4h" });
  const selection = await desk.selection();
  assert.equal(selection.instrumentId, "BTC-USDT-SPOT");
  const lastClose = async (id) => (await desk.entry({ instrument_id: id, symbol: COINS.find(([i]) => i === id)[1] }, "4h")).snapshot.candles.at(-1).close_time;
  await desk.watchlist("4h");
  assert.equal(reads.length, 3);
  const told = [];
  desk.onChange((_, change) => told.push(change));
  end = Date.parse("2026-12-18T16:00:00Z"); // SYNTHETIC: the server stored the 16:00 candle
  failing = "SOL-USDT-SPOT";
  assert.equal(await desk.reread("4h"), 1);
  assert.deepEqual(reads.slice(3).sort(), ["ETH-USDT-SPOT", "SOL-USDT-SPOT"], "the coin on screen is not read again");
  assert.equal(await lastClose("ETH-USDT-SPOT"), "2026-12-18T16:00:00.000Z");
  assert.equal(await lastClose("SOL-USDT-SPOT"), "2026-12-18T12:00:00.000Z", "failed read: the earlier entry stays (re-judged stale)");
  assert.equal(await lastClose("BTC-USDT-SPOT"), "2026-12-18T12:00:00.000Z", "the chart's snapshot changes only through its own refresh");
  assert.deepEqual(told, [{ invalidated: "4h", reread: true }]);
  assert.equal(await desk.reread("1h"), 0, "nothing cached for 1h: nothing read");
});
