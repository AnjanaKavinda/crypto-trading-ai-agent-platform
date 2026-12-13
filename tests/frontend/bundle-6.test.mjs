// #631 UI Bundle 6: pure mapping and placement. Every input below is
// SYNTHETIC (labelled; not market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import { drawFootprint } from "../../apps/web/src/panel-layers.mjs";
import { ladderFitsRange } from "../../apps/web/src/dom-ladder.mjs";
import { dateText, filterVerdicts, forwardCard, shortSha, unavailable, verdictRows, verdictWord } from "../../apps/web/src/research-results-state.mjs";

// A minimal SVG-ish document: enough for drawFootprint's nodes.
function fakeDocument() {
  const make = (tag) => {
    const node = { tag, attributes: {}, children: [], textContent: "",
      setAttribute(key, value) { this.attributes[key] = value; },
      append(...items) { this.children.push(...items); },
      prepend(...items) { this.children.unshift(...items); },
      get dataset() { return this.attributes; },
    };
    return node;
  };
  return { createElementNS: (_, tag) => make(tag), make };
}
const all = (node) => [node, ...node.children.flatMap(all)];

test("R0.4 footprint labels: 'partial' sits above its candle (clear of Δ/V); 'before connect' is shown once, at the boundary (Bundle 13: never estimated)", () => {
  const document = fakeDocument();
  const svg = document.make("svg");
  const MIN = 60_000;
  const T0 = Date.UTC(2026, 11, 10, 6, 0);
  const candle = (index, low, high) => ({ source: { open_time: new Date(T0 + index * MIN).toISOString(), close_time: new Date(T0 + (index + 1) * MIN - 1).toISOString(), live: true },
    values: { open: { numeric: low + 1 }, close: { numeric: high - 1 }, high: { numeric: high }, low: { numeric: low } } });
  const candles = [candle(0, 100, 104), candle(1, 101, 105), candle(2, 102, 106), candle(3, 103, 107)];
  const priceY = (price) => (110 - price) * 20; // 1 USDT = 20 px
  const g = { svg, candles, allCandles: candles, spacing: 80, left: 0, plotWidth: 400, priceTop: 0, priceHeight: 400, priceMin: 90, priceMax: 110,
    xOf: (index) => 40 + index * 80, priceY, timeX: (ms) => 40 + ((ms - T0) / MIN) * 80 };
  // Connected 06:02:30: candles 0 and 1 closed before; candle 2 straddles; candle 3 is full.
  const cells = (price) => new Map([[String(price), { bid: 1, ask: 2 }]]);
  const state = { connectedAt: T0 + 2.5 * MIN, minuteCells: new Map([[T0 + 2 * MIN, cells(104)]]), footprint: new Map([[T0 + 2 * MIN, cells(104)], [T0 + 3 * MIN, cells(105)]]) };
  drawFootprint(document, g, state, { step: 1 });
  const texts = all(svg).filter((node) => node.tag === "text");
  const reason = (kind) => texts.filter((node) => node.attributes["data-reason"] === kind);
  assert.equal(reason("before-connect").length, 1, "shown once");
  // Bundle 13: one two-line label; it ends at the boundary candle's right edge when it fits, else starts at the plot edge (here: 160 px of room).
  const [before] = reason("before-connect");
  assert.deepEqual([Number(before.attributes.x), before.attributes["text-anchor"]], [g.left + 4, "start"]);
  assert.match(all(before).map((node) => node.textContent ?? "").join(" "), /before connect — no trades recorded,.*so no footprint \(never estimated\)/);
  const [partial] = reason("partial");
  assert.ok(partial, "the straddling candle is labelled partial");
  assert.ok(Number(partial.attributes.y) < priceY(106), "above the candle's high");
  const deltaV = texts.filter((node) => /footprint-(delta|volume)/.test(node.attributes.class) && Math.abs(Number(node.attributes.x) - Number(partial.attributes.x)) < 40);
  assert.ok(deltaV.length >= 2 && deltaV.every((node) => Number(node.attributes.y) > Number(partial.attributes.y) + 10), "clear of the Δ / V line under the candle");
});

// SYNTHETIC verdict records shaped like GET /api/research/forward/verdicts.
const SHA = (digit) => digit.repeat(64);
const studyPage = {
  items: [{
    verdict_id: "v1", protocol_id: "spot-walk-forward-prospective", protocol_version: "2", strategy_id: "trend-daily-regime", strategy_version: "1",
    profile: "PERSONAL_SPOT_RESEARCH", datasets: [{ symbol: "BTCUSDT", timeframe: "1d" }, { symbol: "ETHUSDT", timeframe: "1d" }],
    verdict_status: "FAIL", verdict_reasons: ["SYMBOL_DRAWDOWN_LIMIT_EXCEEDED: BNBUSDT 41.26%"], development_max_drawdown: "0.2968527",
    report_sha256: SHA("a"), recorded_at: "2026-11-27T08:59:54Z",
  }],
  protocolVerdicts: [{
    verdict_id: "g1", protocol_id: "gold-study", protocol_version: "1", profile: "PERSONAL_SPOT_RESEARCH", files: [{ symbol: "PAXGUSDT", dataset: "spot_4h" }],
    timeframe: "4h", instruments: ["PAXGUSDT"], instruments_by_set: { "GU+GD": ["PAXGUSDT"] },
    report_sha256: SHA("b"), recorded_at: "2026-12-10T05:01:51Z",
    candidates: [
      { candidate_id: "G2", strategy_id: "donchian-4h-120-60", strategy_version: "1", status: "INCONCLUSIVE", reasons: ["INSUFFICIENT_SAMPLE: 5 GU trades < 20"] },
      { candidate_id: "G9", strategy_id: "odd", strategy_version: "1", status: "SOMETHING_ELSE", reasons: [] },
      { candidate_id: "G0", strategy_id: "missing", strategy_version: "1", reasons: [] },
    ],
  }],
};

test("R1 verdict mapping: both verdict kinds, newest first, verdicts as served (#642: unknown shown verbatim, missing → UNAVAILABLE), hurdles as reported", () => {
  const rows = verdictRows(studyPage);
  assert.deepEqual(rows.map((row) => [row.study, row.candidate, row.verdict]), [
    ["gold-study v1", "G2 · donchian-4h-120-60 v1", "INCONCLUSIVE"],
    ["gold-study v1", "G9 · odd v1", "SOMETHING_ELSE"],
    ["gold-study v1", "G0 · missing v1", "UNAVAILABLE"],
    ["spot-walk-forward-prospective v2", "trend-daily-regime v1", "FAIL"],
  ]);
  assert.deepEqual([rows[0].market, rows[0].instruments, rows[0].timeframe], ["Spot", "PAXGUSDT", "4h"]);
  assert.deepEqual([rows[3].market, rows[3].instruments, rows[3].timeframe], ["Spot", "BTCUSDT, ETHUSDT", "1d"]);
  assert.deepEqual(rows[3].hurdles, ["SYMBOL_DRAWDOWN_LIMIT_EXCEEDED: BNBUSDT 41.26%", "Development max drawdown 29.69%"]);
  assert.equal(verdictWord("HISTORICAL_PASS"), "PASS");
  assert.equal(shortSha(SHA("a")), "aaaaaaaaaaaa…");
  assert.equal(shortSha(null), "Unavailable");
  assert.equal(dateText("2026-11-27T08:59:54Z"), "2026-11-27 08:59 UTC");
  assert.deepEqual(filterVerdicts(rows, { verdict: "FAIL" }).map((row) => row.candidate), ["trend-daily-regime v1"]);
  assert.equal(filterVerdicts(rows, { market: "Futures" }).length, 0);
});

test("R2 forward card: served fields only; the rest says 'Unavailable: needs <API>'; failures shown plainly", () => {
  const candidate = { strategy: "trend-daily-regime", version: "1", timeframe: "1d" };
  const record = {
    stage: "FAIL", reason: "HISTORICAL_FAIL", signals: { BTCUSDT: [], ETHUSDT: [] },
    protocol: { prospective_start: "2026-11-25T00:00:00Z" },
    forward: { closed_trades: 3, expectancy: "-0.0123", max_drawdown: "0.084", review_point: { trades: 20, date: "2027-05-25T00:00:00Z", reached: false } },
  };
  const card = forwardCard({ candidate, record });
  assert.equal(card.trades, "3 of 20 required");
  assert.equal(card.expectancy, "-1.23% per closed trade, after modelled costs");
  assert.equal(card.drawdown, "8.40%");
  assert.equal(card.window, "2026-11-25 00:00 UTC → review 2027-05-25 00:00 UTC");
  assert.equal(card.net, unavailable("the forward net result after costs in GET /api/research/forward/trend-daily-regime"));
  for (const key of ["months", "lastClose", "estimate"]) assert.match(card[key], /^Unavailable: needs .+ in GET \/api\/research\/forward\/trend-daily-regime$/);
  const failed = forwardCard({ candidate, error: "The API could not build this forward record from the stored snapshots. [FORWARD_SNAPSHOT_NOT_VALID]" });
  assert.match(failed.failed, /FORWARD_SNAPSHOT_NOT_VALID/);
});

test("R0.2 ladder fit: only the book within ±2% of the mid counts; far-away diff levels don't make a thin book 'fit'", () => {
  // SYNTHETIC BTC-like book: dense around 47,900 plus two far levels the diff stream touched.
  const levels = { bids: [[47895.2, 1], [47890, 2], [44000, 5]], asks: [[47895.3, 1], [47905, 2], [52000, 5]] };
  assert.equal(ladderFitsRange({ top: 70000, bottom: 38000 }, levels), false, "1h chart: hidden");
  assert.equal(ladderFitsRange({ top: 47960, bottom: 47840 }, levels), true, "1m chart zoomed in: shown");
  assert.equal(ladderFitsRange({ top: 70000, bottom: 38000 }, { bids: [], asks: [] }), true, "no book yet: nothing to decide");
});

test("R1 review: a gold pass reads PASS and a carry verdict reads Futures (synthetic)", () => {
  assert.equal(verdictWord("GOLD_HIST_PASS"), "PASS");
  const rows = verdictRows({ protocolVerdicts: [{
    verdict_id: "synthetic-carry", report_kind: "FUTURES_CARRY", profile: "PERSONAL_SPOT_RESEARCH",
    protocol_id: "futures-carry-holdout", protocol_version: "1", recorded_at: "2026-11-27T08:59:54Z",
    files: [{ symbol: "BTCUSDT", dataset: "funding" }, { symbol: "BTCUSDT", dataset: "spot" }],
    candidates: [{ candidate_id: "K1", strategy_id: "funding-carry-8h", strategy_version: "1", status: "PASS", reasons: [] }],
  }] });
  assert.equal(rows[0].market, "Futures");
  assert.equal(filterVerdicts(rows, { market: "Futures" }).length, 1);
});
