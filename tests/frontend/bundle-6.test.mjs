// #631 UI Bundle 6: pure mapping and placement. Every input below is
// SYNTHETIC (labelled; not market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import { drawFootprint } from "../../apps/web/src/panel-layers.mjs";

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

test("R0.4 footprint labels: 'partial' sits above its candle (clear of Δ/V); 'before connect' is shown once, at the boundary", () => {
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
  assert.equal(Number(reason("before-connect")[0].attributes.x), g.xOf(1), "at the boundary: the last candle before connect");
  const [partial] = reason("partial");
  assert.ok(partial, "the straddling candle is labelled partial");
  assert.ok(Number(partial.attributes.y) < priceY(106), "above the candle's high");
  const deltaV = texts.filter((node) => /footprint-(delta|volume)/.test(node.attributes.class) && Math.abs(Number(node.attributes.x) - Number(partial.attributes.x)) < 40);
  assert.ok(deltaV.length >= 2 && deltaV.every((node) => Number(node.attributes.y) > Number(partial.attributes.y) + 10), "clear of the Δ / V line under the candle");
});
