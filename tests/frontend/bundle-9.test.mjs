// #652 UI Bundle 9: Futures mapping (F1), liquidation map drawing (L1, L2)
// and the kept-range key (L4). Every input below is SYNTHETIC (labelled; not
// market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import { drawLiquidation, LIQ_MAX_OPACITY, liqOpacity } from "../../apps/web/src/panel-layers.mjs";
import { chartRangeKey } from "../../apps/web/src/chart-interaction.mjs";
import { fundingBasis, futuresChip, futuresSource, markPoints, researchAsOf, researchLabel } from "../../apps/web/src/futures-data.mjs";
import { displayCandle } from "../../apps/web/src/workspace-state.mjs";

function fakeDocument() {
  const make = (tag) => ({ tag, attributes: {}, children: [], textContent: "",
    setAttribute(key, value) { this.attributes[key] = value; },
    append(...items) { this.children.push(...items); },
    insertBefore(item) { this.children.unshift(item); },
    querySelector() { return null; },
  });
  return { createElementNS: (_, tag) => make(tag), make };
}
const all = (node) => [node, ...(node.children ?? []).flatMap(all)];

test("L1 + L2: liquidation bands are clipped to the price plot, drawn in the under layer (beneath the candles), opacity at most 0.35", () => {
  const document = fakeDocument();
  const svg = document.make("svg");
  const stage = document.make("div");
  // SYNTHETIC live candles around 100; a plot from y 20 to 320, x 0 to 400.
  const candle = (i) => ({ values: { high: { numeric: 101 + i * 0.1 }, low: { numeric: 99 + i * 0.1 }, close: { numeric: 100 + i * 0.1 }, volume: { numeric: 10 + i } } });
  const candles = Array.from({ length: 30 }, (_, i) => candle(i));
  const g = { svg, stage, width: 480, height: 400, left: 0, plotWidth: 400, priceTop: 20, priceHeight: 300, priceMin: 95, priceMax: 105,
    allCandles: candles, candles, view: { start: 0 }, priceY: (price) => 20 + (105 - price) * 30, xOf: (i) => i * 12, timeX: () => null };
  drawLiquidation(document, g, { liquidations: [] });
  const layer = stage.children.find((node) => node.tag === "svg");
  assert.ok(layer, "bands go to the under layer, not over the candles");
  const clip = all(layer).find((node) => node.tag === "clipPath");
  const [rect] = clip.children;
  assert.deepEqual([rect.attributes.x, rect.attributes.y, rect.attributes.width, rect.attributes.height].map(Number), [0, 20, 400, 300], "clip = the price plot");
  const group = all(layer).find((node) => node.attributes.class === "liquidation-model");
  assert.equal(group.attributes["clip-path"], `url(#${clip.attributes.id})`);
  const bands = all(group).filter((node) => node.tag === "rect");
  assert.ok(bands.length > 0);
  assert.ok(bands.some((band) => Number(band.attributes.y) < 20 || Number(band.attributes.y) + Number(band.attributes.height) > 320), "some bands reach past the plot (so the clip matters)");
  assert.ok(bands.every((band) => Number(band.attributes.opacity) <= LIQ_MAX_OPACITY + 1e-9), "never above 0.35");
  assert.equal(all(svg).filter((node) => node.attributes.class?.startsWith?.("liq-band")).length, 0, "no band over the candles");
  assert.equal(liqOpacity(1), 0.35);
  assert.equal(liqOpacity(0), 0.06);
});

test("L4: a kept visible range is keyed by instrument and venue too, so a market or symbol switch re-fits instead of re-using another bar list's range", () => {
  const spot = { snapshot_id: "live-1h", instrument_id: "BTCUSDT-LIVE", venue_id: "BINANCE-SPOT", timeframe: "1h" };
  const perp = { snapshot_id: "live-1h", instrument_id: "BTCUSDT-PERP", venue_id: "BINANCE-USDM", timeframe: "1h" };
  assert.notEqual(chartRangeKey(spot), chartRangeKey(perp));
  assert.notEqual(chartRangeKey(spot), chartRangeKey({ ...spot, instrument_id: "ETHUSDT-LIVE" }));
  assert.equal(chartRangeKey(spot), chartRangeKey({ ...spot }), "the same bars keep their range");
});

test("F1 mapping: OF2 perpetual candles in the chart's candle shape (exact strings), RESEARCH status, latest fetched_at, funding and basis as served", () => {
  const body = {
    symbol: "ETHUSDT", interval: "1h",
    perp_candles: [{ open_time: "2026-12-01T00:00:00Z", close_time: "2026-12-01T01:00:00Z", open: "3000.10", high: "3010.5", low: "2990", close: "3005.25", volume: "812.402" }],
    premium_index: [{ open_time: "2026-12-01T00:00:00Z", close_time: "2026-12-01T01:00:00Z", open: "0.0001", high: "0.0002", low: "0.0000", close: "0.00011", volume: "0" }],
    funding: [{ funding_time: "2026-11-30T16:00:00Z", funding_rate: "0.00010000" }],
    funding_interval_ms: 28_800_000,
    mark_candles: [{ open_time: "2026-12-01T00:00:00Z", close_time: "2026-12-01T01:00:00Z", open: "1", high: "1", low: "1", close: "3004.9", volume: "0" }],
    mark_unavailable_reason: null,
    provenance: [{ fetched_at: "2026-12-05T10:00:00Z" }, { fetched_at: "2026-12-07T09:30:00Z" }, { fetched_at: "2026-12-06T08:00:00Z" }],
  };
  const source = futuresSource(body);
  assert.equal(source.data_quality.status, "RESEARCH", "never VALID / fresh");
  assert.equal(source.instrument_id, "ETH-USDT-PERP");
  assert.deepEqual(displayCandle(source.candles[0]).close, { exact: "3005.25", numeric: 3005.25, unit: "USDT" });
  assert.equal(displayCandle(source.candles[0]).volume.unit, "ETH");
  assert.equal(researchAsOf(body), "2026-12-07T09:30:00Z");
  assert.equal(researchLabel("2026-12-07T09:30:00Z"), "RESEARCH DATA, as of 2026-12-07T09:30:00Z, not current market data");
  assert.deepEqual(markPoints(body), [{ candleEnd: "2026-12-01T01:00:00Z", value: "3004.9" }]);
  assert.equal(markPoints({ mark_candles: null }), null);
  const facts = fundingBasis(body);
  assert.equal(facts.intervalText, "every 8h (funding_interval_ms 28800000)");
  assert.deepEqual(facts.settlements, [{ time: "2026-11-30T16:00:00Z", rate: "0.00010000" }]);
  assert.deepEqual(facts.basis, { time: "2026-12-01T00:00:00Z", close: "0.00011" });
  // H1: the chip per state; never a Spot status.
  assert.match(futuresChip({ asOf: "2026-12-07T09:30:00Z" }, "ETH", "1h").text, /^Data: RESEARCH · ETH PERP 1h · as of (7 Dec )?15:00$/);
  assert.equal(futuresChip({ error: { status: 404, code: "FUTURES_DATA_NOT_FOUND", reason: "SYNTHETIC" } }, "ETH", "1h").text, "Data: Futures unavailable · FUTURES_DATA_NOT_FOUND");
  assert.equal(futuresChip({ loading: true }, "ETH", "1h").text, "Data: loading Futures 1h…");
});

const { DEPTH_LABEL, depthStatus } = await import("../../apps/web/src/dom-ladder.mjs");
test("D1 (#651) live book depth: drawn only while the live view is on, on this symbol and market, with a synced book; otherwise one line says why", () => {
  // SYNTHETIC live states.
  const state = (status, extra = {}) => ({ market: "spot", symbol: "BTCUSDT", book: { status }, ...extra });
  const base = { on: true, liveEnabled: true, market: "spot", symbol: "BTCUSDT" };
  assert.deepEqual(depthStatus({ ...base, state: state("LIVE") }), { shown: true, text: DEPTH_LABEL });
  assert.equal(DEPTH_LABEL, "Live book depth — live, not evidence");
  assert.match(depthStatus({ ...base, state: state("SYNCING") }).text, /order book is syncing/);
  assert.match(depthStatus({ ...base, state: state("GAP") }).text, /resyncing after a gap/);
  assert.match(depthStatus({ ...base, liveEnabled: false, state: null }).text, /live view is off/);
  assert.match(depthStatus({ ...base, state: state("LIVE", { symbol: "ETHUSDT" }) }).text, /another symbol or market/);
  assert.match(depthStatus({ ...base, market: "futures", state: state("LIVE") }).text, /another symbol or market/);
  assert.equal(depthStatus({ ...base, market: "futures", state: state("LIVE", { market: "futures" }) }).shown, true, "Futures works too");
  assert.match(depthStatus({ ...base, state: state("LIVE"), wide: true }).text, /zoom in/);
  assert.match(depthStatus({ ...base, on: false, state: state("LIVE") }).text, /off \(Order flow menu\)/);
  for (const status of ["SYNCING", "GAP"]) assert.equal(depthStatus({ ...base, state: state(status) }).shown, false);
});
