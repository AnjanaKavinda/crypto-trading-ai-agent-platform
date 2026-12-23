// #516 practice signals UI: the pure views and the client (no DOM, no network).
// Every value below is SYNTHETIC (labelled; not real signals or results).
import assert from "node:assert/strict";
import test from "node:test";
import {
  chartCoverage, chartSignals, contextCandles, endReason, engineNote, listItems, listQuery, loadPractice, notServed, outcomeText,
  PracticeError, practiceApi, PRACTICE_KEY, recordRow, starsView,
} from "../../apps/web/src/practice-signals.mjs";

const memory = (value) => ({ getItem: (key) => (key === PRACTICE_KEY ? value : null) });
const id = (n) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const item = (n, extra) => ({ signal_id: id(n), market: "usdm", coin: "BTCUSDT", timeframe: "1h", setup: "S1", stars: 3, status: "ACTIVE", ...extra });

test("settings: boxes OFF by default; bad stored values fall back; account and risk are positive decimals", () => {
  const fresh = loadPractice(memory(null));
  assert.equal(fresh.boxes, false);
  assert.deepEqual(fresh.setups, ["S1", "S2", "S3", "S4"]);
  assert.deepEqual([fresh.account, fresh.risk, fresh.filter.show], ["1000", "1", "ACTIVE"]);
  const odd = loadPractice(memory(JSON.stringify({ boxes: true, account: "-5", risk: "150", minStars: 9, setups: ["S2", "X"], filter: { coin: "bad coin", timeframe: "2h", show: "?" } })));
  assert.deepEqual([odd.boxes, odd.account, odd.risk, odd.minStars, odd.setups, odd.filter.coin, odd.filter.timeframe, odd.filter.show], [true, "1000", "1", 1, ["S2"], "", "", "ACTIVE"]);
  assert.equal(loadPractice(memory("{not json")).boxes, false);
});

test("list: only known filters reach the URL; Active / Closed split; S4 kept by the chart's star filter", () => {
  assert.equal(listQuery({ coin: "BTCUSDT", timeframe: "4h", minStars: 3, setup: "S2" }), "?coin=BTCUSDT&timeframe=4h&min_stars=3&setup=S2&limit=200");
  assert.equal(listQuery({ coin: "x;y", timeframe: "2h", minStars: 0, setup: "S9" }), "?limit=200");
  const body = { items: [item(1), item(2, { status: "TRIGGERED" }), item(3, { status: "CLOSED" }), item(4, { status: "CANCELLED" }), { signal_id: "bad", status: "ACTIVE" }] };
  assert.deepEqual(listItems(body, "ACTIVE").map((i) => i.signal_id), [id(1), id(2)]);
  assert.deepEqual(listItems(body, "CLOSED").map((i) => i.signal_id), [id(3), id(4)]);
  const settings = { boxes: true, active: true, closed: false, minStars: 3, setups: ["S1", "S4"] };
  const chart = { market: "usdm", symbol: "BTCUSDT", timeframe: "1h" };
  const shown = chartSignals({ items: [item(1), item(2, { stars: 2 }), item(3, { status: "CLOSED" }), item(4, { timeframe: "4h" }), item(5, { setup: "S2" }), item(6, { setup: "S4", stars: null })] }, chart, settings);
  assert.deepEqual(shown.map((i) => i.signal_id), [id(1), id(6)]);
  assert.deepEqual(chartSignals({ items: [item(1)] }, chart, { ...settings, boxes: false }), [], "nothing while the boxes are off");
});

test("states and words: engine off, not served, chart not evaluated, outcomes, stars, too few to judge", () => {
  assert.match(engineNote({ engine: { disabled_reason: "PRACTICE_SIGNALS_NOT_ENABLED" } }), /^Engine off/);
  assert.equal(engineNote({ engine: { disabled_reason: null, status: "RUNNING" } }), null);
  assert.equal(notServed(new PracticeError(421, "LOCAL_HOST_REQUIRED", "x")), true);
  assert.equal(notServed(new PracticeError(404, "PRACTICE_SIGNAL_NOT_FOUND", "x")), false);
  const body = { coins: ["BTCUSDT"] };
  assert.equal(chartCoverage(body, { market: "usdm", symbol: "BTCUSDT", timeframe: "1h" }).evaluated, true);
  assert.match(chartCoverage(body, { market: "spot", symbol: "BTCUSDT", timeframe: "1h" }).text, /perpetual futures/);
  assert.match(chartCoverage(body, { market: "usdm", symbol: "PEPEUSDT", timeframe: "1h" }).text, /PEPEUSDT is not evaluated/);
  assert.match(chartCoverage(body, { market: "usdm", symbol: "BTCUSDT", timeframe: "5m" }).text, /5m is not evaluated/);
  assert.equal(outcomeText({ status: "CLOSED", outcome: { r_after_costs: "1.95" } }), "+1.95R after costs");
  assert.equal(outcomeText({ status: "CANCELLED", outcome: { reason: "EXPIRED" } }), "cancelled (EXPIRED)");
  assert.deepEqual(starsView(4), { on: "★★★★", off: "★", text: "4 of 5 stars" });
  assert.equal(starsView(null), null);
  assert.deepEqual([recordRow({ n: 7, needed: 30, judgement: "too few to judge", win_percent: null }).won, recordRow({ n: 7, needed: 30 }).judgement], ["—", "too few to judge: 7 / 30 closed"]);
  const judged = recordRow({ n: 31, needed: 30, judgement: "judgeable", win_percent: "45.2", win_percent_range: ["29.1", "62.3"], average_r_after_costs: "0.12" });
  assert.deepEqual([judged.won, judged.average], ["45.2% (29.1–62.3%)", "+0.12R"]);
});

test("client: sizing inputs go to the API as typed; a decision is the only write; a response without the authority block is refused", async () => {
  const calls = [];
  const fetcher = async (url, init) => { calls.push([url, init?.method ?? "GET", init?.body ?? null]); return { ok: true, json: async () => ({ authority: { execution_authorized: false }, signal: {} }) }; };
  const api = practiceApi(fetcher);
  await api.detail(id(1), "2500", "0.5");
  await api.decide(id(1), "PAPER_ONLY", "SYNTHETIC reason");
  assert.match(calls[0][0], new RegExp(`/api/research/practice-signals/${id(1)}\\?account_size=2500&risk_percent=0\\.5$`));
  assert.deepEqual([calls[1][1], JSON.parse(calls[1][2])], ["POST", { choice: "PAPER_ONLY", reason: "SYNTHETIC reason" }]);
  await assert.rejects(api.decide(id(1), "BUY", ""), /Nothing was recorded/);
  assert.equal(calls.length, 2, "an unknown choice is never sent");
  const loose = practiceApi(async () => ({ ok: true, json: async () => ({ items: [] }) }));
  await assert.rejects(loose.list({}), /not in the expected form/);
});

test("mini-chart context: Binance public candles for the signal's coin and timeframe, ending at its outcome; anything odd gives null", async () => {
  let asked = null;
  const rows = [[Date.UTC(2026, 11, 1), "100", "101", "99", "100.5", "1"], ["bad"], [Date.UTC(2026, 11, 1, 1), "100.5", "x", "99", "100", "1"]];
  const candles = await contextCandles(async (url) => { asked = url; return { ok: true, json: async () => rows }; },
    { coin: "BTCUSDT", timeframe: "1h", outcome: { at: "2026-12-01T05:00:00Z" } }, Date.UTC(2026, 11, 18));
  assert.match(asked, /^https:\/\/fapi\.binance\.com\/fapi\/v1\/klines\?symbol=BTCUSDT&interval=1h&endTime=\d+&limit=200$/);
  assert.equal(Number(asked.match(/endTime=(\d+)/)[1]), Date.parse("2026-12-01T05:00:00Z") + 10 * 3_600_000);
  assert.deepEqual(candles, [{ open_time: "2026-12-01T00:00:00.000Z", open: "100", high: "101", low: "99", close: "100.5" }]);
  assert.equal(await contextCandles(async () => ({ ok: false }), { coin: "BTCUSDT", timeframe: "1h" }), null);
  assert.equal(await contextCandles(async () => { throw new Error("offline"); }, { coin: "BTCUSDT", timeframe: "1h" }), null);
  assert.equal(await contextCandles(async () => assert.fail("not called"), { coin: "BTCUSDT", timeframe: "5m" }), null);
});

test("why a signal ended: each closed and cancel reason in words, its tone, unknown codes as the code (SYNTHETIC)", () => {
  const closed = (reason) => endReason({ status: "CLOSED", outcome: { result: "CLOSED", reason, r_after_costs: "1.00" } });
  const cancelled = (reason) => endReason({ status: "CANCELLED", outcome: { result: "CANCELLED", reason } });
  assert.deepEqual(closed("TARGET"), { text: "target hit ✓", code: "TARGET", tone: "target" });
  assert.deepEqual(closed("STOP"), { text: "stop hit", code: "STOP", tone: "stop" });
  assert.deepEqual(closed("STOP_GAP"), { text: "stop hit (gap)", code: "STOP_GAP", tone: "stop" });
  assert.deepEqual(closed("TIME_EXIT"), { text: "time limit reached", code: "TIME_EXIT", tone: "time" });
  assert.deepEqual(closed("LIQUIDATION"), { text: "liquidated", code: "LIQUIDATION", tone: "stop" });
  assert.deepEqual(closed("SOMETHING_NEW"), { text: "SOMETHING_NEW", code: "SOMETHING_NEW", tone: null });
  assert.deepEqual(cancelled("STOP_TOUCHED_FIRST"), { text: "price hit the stop before reaching the entry", code: "STOP_TOUCHED_FIRST", tone: null });
  assert.deepEqual(cancelled("NOT_ENTERED_IN_TIME"), { text: "entry price not reached in time", code: "NOT_ENTERED_IN_TIME", tone: null });
  assert.deepEqual(cancelled("OPENED_BEYOND_TARGET"), { text: "price opened beyond the target before entry", code: "OPENED_BEYOND_TARGET", tone: null });
  assert.deepEqual(cancelled("EXPIRED"), { text: "EXPIRED", code: "EXPIRED", tone: null });
  assert.equal(endReason({ status: "TRIGGERED", outcome: null }), null, "not ended");
  assert.equal(endReason({ status: "CLOSED", outcome: { reason: null } }), null, "no reason served");
});
