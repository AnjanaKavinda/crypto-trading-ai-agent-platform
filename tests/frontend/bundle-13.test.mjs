// UI Bundle 13: order-flow readability (footprint, DOM at price, VP since
// connect). Pure models and SVG placement. Every input below is SYNTHETIC
// (labelled; not market data or real results).
import assert from "node:assert/strict";
import test from "node:test";
import { FOOTPRINT_BEFORE_CONNECT, footprintCandle, footprintProfile, valueAreaRows } from "../../apps/web/src/chart-series.mjs";
import { drawFootprint, footprintCellText, footprintTextFits, FOOTPRINT_FONT_PX } from "../../apps/web/src/panel-layers.mjs";

function fakeDocument() {
  const make = (tag) => ({ tag, attributes: {}, children: [], textContent: "",
    setAttribute(key, value) { this.attributes[key] = value; },
    append(...items) { this.children.push(...items); },
    prepend(...items) { this.children.unshift(...items); },
  });
  return { createElementNS: (_, tag) => make(tag), make };
}
const all = (node) => [node, ...node.children.flatMap(all)];
const cls = (node) => String(node.attributes.class ?? "");

test("value area: 70% grown from the POC toward the larger neighbour (synthetic rows)", () => {
  const rows = [10, 20, 40, 100, 30, 5].map((volume, index) => ({ low: index, high: index + 1, volume }));
  // total 205; 70% = 143.5: POC 100 (row 3) + 40 (row 2) = 140 < 143.5, then +30 (row 4) = 170.
  assert.deepEqual(valueAreaRows(rows), { low: 2, high: 5, pocLow: 3, pocHigh: 4 });
  assert.equal(valueAreaRows([]), null, "no rows, no value area");
});

test("footprint candle: the POC row and the 70% value area from bid + ask (synthetic cells)", () => {
  const cells = new Map([["100.1", { bid: 1, ask: 1 }], ["101.2", { bid: 4, ask: 6 }], ["102.3", { bid: 2, ask: 1 }], ["103.4", { bid: 0, ask: 0.5 }]]);
  const candle = footprintCandle(cells, 1);
  assert.equal(candle.rows.find((row) => row.poc).low, 101);
  assert.deepEqual([candle.vaLow, candle.vaHigh], [101, 103], "10 + 3 = 13 of 15.5 (≥ 70%)");
});

test("VP since connect: real bid + ask per row summed over the candles; no cells → no profile (never estimated)", () => {
  const a = new Map([["100.4", { bid: 1, ask: 2 }], ["101.6", { bid: 3, ask: 3 }]]);
  const b = new Map([["100.9", { bid: 2, ask: 0 }], ["102.1", { bid: 0.5, ask: 0.5 }]]);
  const vp = footprintProfile([a, b], 1);
  assert.deepEqual(vp.rows.map((row) => [row.low, row.volume]), [[102, 1], [101, 6], [100, 5]]);
  assert.equal(vp.rows.reduce((sum, row) => sum + row.volume, 0), 12, "exactly the traded volume, nothing added");
  assert.deepEqual([vp.pocLow, vp.val, vp.vah], [101, 100, 102]);
  assert.equal(footprintProfile([], 1), null);
  assert.equal(footprintProfile([new Map()], 1), null);
});

test("cell numbers: compact text at 10 px, shown only where it fits", () => {
  assert.equal(FOOTPRINT_FONT_PX, 10);
  assert.equal(footprintCellText(12.4, 3.25), "12×3.3");
  assert.equal(footprintCellText(0.363, 1234), ".363×1.2k");
  assert.equal(footprintTextFits("12×3.3", 44, 14), true);
  assert.equal(footprintTextFits("12×3.3", 30, 14), false, "too narrow");
  assert.equal(footprintTextFits("12×3.3", 44, 9), false, "row shorter than the 10 px font");
});

// SYNTHETIC: four 1-minute candles; connected 06:02:30 (candles 0–1 before connect).
function scene({ profile = null } = {}) {
  const document = fakeDocument();
  const svg = document.make("svg");
  const MIN = 60_000;
  const T0 = Date.UTC(2026, 11, 10, 6, 0);
  const candle = (index, open, close, low, high) => ({ source: { open_time: new Date(T0 + index * MIN).toISOString(), close_time: new Date(T0 + (index + 1) * MIN - 1).toISOString(), live: true },
    values: { open: { numeric: open }, close: { numeric: close }, high: { numeric: high }, low: { numeric: low } } });
  const candles = [candle(0, 101, 103, 100, 104), candle(1, 102, 104, 101, 105), candle(2, 105, 103, 102, 106), candle(3, 103, 106, 102, 107)];
  const priceY = (price) => (110 - price) * 20; // 1 USDT = 20 px
  const g = { svg, candles, allCandles: candles, spacing: 100, left: 0, plotWidth: 500, priceTop: 0, priceHeight: 400, priceMin: 90, priceMax: 110,
    xOf: (index) => 50 + index * 100, priceY, timeX: (ms) => 50 + ((ms - T0) / MIN - 0.5) * 100 };
  const fp = (entries) => new Map(entries.map(([price, bid, ask]) => [String(price), { bid, ask }]));
  const state = { connectedAt: T0 + 2.5 * MIN, minuteCells: new Map([[T0 + 2 * MIN, fp([[104.5, 1, 1]])]]),
    footprint: new Map([[T0 + 2 * MIN, fp([[105.5, 2, 1], [104.5, 6, 9], [103.5, 1, 2]])], [T0 + 3 * MIN, fp([[106.5, 1, 4], [105.5, 3, 3]])]]) };
  const result = drawFootprint(document, g, state, { step: 1, profile });
  return { svg, g, state, result, nodes: all(svg) };
}

test("footprint marks: POC boxed, value area outlined, border by close vs open, numbers, connected line (synthetic)", () => {
  const { nodes, result } = scene();
  const cells = nodes.filter((node) => cls(node).startsWith("footprint-cell"));
  assert.equal(cells.length, 5, "cells only for the two candles with trades since connect");
  assert.equal(cells.filter((node) => cls(node).includes("footprint-poc")).length, 2, "one POC per candle");
  assert.equal(nodes.filter((node) => cls(node) === "footprint-va").length, 2, "a value-area outline per candle");
  const borders = nodes.filter((node) => cls(node).startsWith("footprint-border")).map(cls);
  assert.deepEqual(borders, ["footprint-border down", "footprint-border up"], "candle 2 closed below its open, candle 3 above");
  const texts = nodes.filter((node) => cls(node).startsWith("footprint-text")).map((node) => node.textContent);
  assert.ok(texts.includes("6.0×9.0"), `bid × ask printed: ${texts}`);
  const connected = nodes.find((node) => cls(node) === "since-connect-label");
  assert.equal(connected.textContent, "connected 06:02 UTC");
  assert.equal(nodes.find((node) => cls(node) === "since-connect-line").tag, "line");
  assert.equal(result.rowStep, 1, "the row size the DOM ladder groups to");
});

test("before connect: one label, never estimated cells (synthetic)", () => {
  const { nodes } = scene();
  const labels = nodes.filter((node) => node.attributes["data-reason"] === "before-connect");
  assert.equal(labels.length, 1);
  assert.match(all(labels[0]).map((node) => node.textContent).join(" "), /before connect — no trades recorded,.*so no footprint \(never estimated\)/);
  assert.equal(FOOTPRINT_BEFORE_CONNECT, "before connect — no trades recorded, so no footprint (never estimated)");
  // No cell sits over a before-connect candle (x < 200: candles 0 and 1).
  assert.ok(nodes.filter((node) => cls(node).startsWith("footprint-cell")).every((node) => Number(node.attributes.x) > 200));
});

test("VP since connect in its strip: bars from the drawn cells only, POC / VAH / VAL lines, labelled (synthetic)", () => {
  const { nodes } = scene({ profile: { right: 500, width: 80 } });
  const group = nodes.find((node) => cls(node) === "footprint-profile");
  assert.ok(group);
  const bins = all(group).filter((node) => cls(node).startsWith("footprint-vp-bin"));
  const cells = nodes.filter((node) => cls(node).startsWith("footprint-cell"));
  const traded = cells.reduce((sum, node) => sum + Number(node.attributes["data-bid"]) + Number(node.attributes["data-ask"]), 0);
  assert.equal(bins.reduce((sum, node) => sum + Number(node.attributes["data-volume"]), 0), traded, "exactly the volume of the cells drawn");
  assert.equal(bins.filter((node) => cls(node).includes("vp-poc")).length, 1);
  assert.ok(bins.every((node) => Number(node.attributes.x) >= 420 && Number(node.attributes.x) + Number(node.attributes.width) <= 500.001), "inside the strip");
  assert.deepEqual(all(group).filter((node) => cls(node).startsWith("footprint-vp-tag")).map((node) => node.textContent), ["VAH", "POC", "VAL"], "top to bottom (Bundle 13b)");
  assert.equal(all(group).find((node) => cls(node) === "footprint-vp-label").textContent, "VP since connect");
  // Without the VP toggle: no profile.
  assert.equal(scene().nodes.some((node) => cls(node) === "footprint-profile"), false);
});

// ---------- Bundle 13b ----------
import { drawFootprintProfile, VP_TAG_SPACING } from "../../apps/web/src/panel-layers.mjs";
import { createColumnPower, createLadderNeedsCard, sizeUnit } from "../../apps/web/src/dom-ladder.mjs";

const profileScene = (vp, rowStep, priceHeight = 400) => {
  const document = fakeDocument();
  const svg = document.make("svg");
  const g = { svg, priceTop: 0, priceHeight, priceY: (price) => (110 - price) * 20 };
  drawFootprintProfile(document, g, vp, { right: 500, width: 80, rowStep });
  return all(svg);
};
const tags = (nodes) => nodes.filter((node) => cls(node).startsWith("footprint-vp-tag")).map((node) => ({ text: node.textContent, y: Number(node.attributes.y) }));

test("13b: VAH / POC / VAL tags never overlap: only POC when the value area is one row; else stacked (synthetic)", () => {
  const row = { low: 100, high: 101, volume: 5, bid: 2, ask: 3, poc: true, inValueArea: true };
  // Value area = the POC row alone (VAL 100, VAH 101, row 1): POC only.
  const single = tags(profileScene({ rows: [row], pocLow: 100, pocHigh: 101, poc: 100.5, val: 100, vah: 101 }, 1));
  assert.deepEqual(single.map((tag) => tag.text), ["POC"]);
  // #702 review: the VAH and VAL lines stay (only their text is skipped).
  const singleLines = profileScene({ rows: [row], pocLow: 100, pocHigh: 101, poc: 100.5, val: 100, vah: 101 }, 1).filter((node) => cls(node).startsWith("footprint-vp-line"));
  assert.deepEqual(singleLines.map(cls).sort(), ["footprint-vp-line vp-line-poc", "footprint-vp-line vp-line-va", "footprint-vp-line vp-line-va"]);
  // Two rows of 0.25 USDT (5 px each): the three tags stack at least VP_TAG_SPACING apart.
  const rows = [{ ...row, low: 100.25, high: 100.5 }, { ...row, low: 100, high: 100.25, poc: false }];
  const stacked = tags(profileScene({ rows, pocLow: 100.25, pocHigh: 100.5, poc: 100.375, val: 100, vah: 100.5 }, 0.25));
  assert.deepEqual(stacked.map((tag) => tag.text), ["VAH", "POC", "VAL"]);
  for (let i = 1; i < stacked.length; i += 1) assert.ok(stacked[i].y - stacked[i - 1].y >= VP_TAG_SPACING, JSON.stringify(stacked));
});

test("13b: the 'partial' label sits above the candle's top cell, not on it (synthetic)", () => {
  const document = fakeDocument();
  const svg = document.make("svg");
  const MIN = 60_000;
  const T0 = Date.UTC(2026, 11, 10, 6, 0);
  // One candle straddling the connection; its top cell row (104–105) reaches above its high (104.6).
  const candles = [{ source: { open_time: new Date(T0).toISOString(), close_time: new Date(T0 + MIN - 1).toISOString(), live: true },
    values: { open: { numeric: 103 }, close: { numeric: 104.2 }, high: { numeric: 104.6 }, low: { numeric: 102.5 } } }];
  const priceY = (price) => (110 - price) * 20;
  const g = { svg, candles, allCandles: candles, spacing: 100, left: 0, plotWidth: 300, priceTop: 0, priceHeight: 400, priceMin: 90, priceMax: 110, xOf: () => 50, priceY, timeX: () => 50 };
  const state = { connectedAt: T0 + 30_000, minuteCells: new Map(), footprint: new Map([[T0, new Map([["104.8", { bid: 1, ask: 2 }], ["103.1", { bid: 2, ask: 1 }]])]]) };
  drawFootprint(document, g, state, { step: 1 });
  const nodes = all(svg);
  const top = Math.min(...nodes.filter((node) => cls(node).startsWith("footprint-cell")).map((node) => Number(node.attributes.y)));
  const label = nodes.find((node) => node.attributes["data-reason"] === "partial");
  assert.ok(Number(label.attributes.y) < top, `label at ${label.attributes.y}, top cell at ${top}`);
});

// A minimal HTML-ish document for the column bars.
function htmlDocument() {
  const make = (tag) => ({ tag, className: "", textContent: "", hidden: false, title: "", dataset: {}, style: {}, attributes: {}, children: [], listeners: {},
    setAttribute(key, value) { this.attributes[key] = value; }, append(...items) { this.children.push(...items); },
    addEventListener(type, fn) { this.listeners[type] = fn; } });
  return { createElement: make };
}
const allHtml = (node) => [node, ...(node.children ?? []).flatMap(allHtml)];

test("13b: BOOK / AGGR column bars: labelled, % from the power box, '—' without values, and the size unit (synthetic)", () => {
  const column = createColumnPower({ document: htmlDocument() });
  column.set();
  const texts = () => allHtml(column.root).filter((node) => node.className === "column-power-text").map((node) => node.textContent);
  const names = allHtml(column.root).filter((node) => node.className === "column-power-name").map((node) => node.textContent);
  assert.deepEqual(names, ["BOOK", "AGGR"]);
  assert.deepEqual(texts(), ["—", "—"], "disconnected / no values: —");
  column.set({ near: { bid: 59, ask: 41 }, aggressive: { bid: 52, ask: 48 }, symbol: "ETHUSDT" });
  assert.deepEqual(texts(), ["bid 59% 41% ask", "buy 52% 48% sell"]);
  assert.equal(allHtml(column.root).find((node) => node.className === "column-power-unit").textContent, "sizes in ETH");
  assert.match(column.root.attributes["aria-label"], /Live view — not evidence/);
  assert.equal(sizeUnit("BTCUSDT"), "BTC");
});

test("13b: live view off: the column card says Needs book, BOOK / AGGR '—', and its button turns Live view on (synthetic)", () => {
  let asked = 0;
  const card = createLadderNeedsCard({ document: htmlDocument(), onLive: () => { asked += 1; } });
  const nodes = allHtml(card.root);
  assert.ok(nodes.some((node) => node.textContent === "Needs book"));
  assert.ok(nodes.some((node) => node.textContent === "Turn on Live view to draw the book at price."));
  assert.deepEqual(nodes.filter((node) => node.className === "column-power-text").map((node) => node.textContent), ["—", "—"]);
  nodes.find((node) => node.dataset.control === "column-live").listeners.click();
  assert.equal(asked, 1);
});

test("#702 review: a tag stack near the pane bottom is laid out upward and stays inside the pane (synthetic)", () => {
  // Levels at 90.25–90.5 (y 390–395) in a 400 px pane: stacking downward would pass 400.
  const row = { low: 90.25, high: 90.5, volume: 5, bid: 2, ask: 3, poc: true, inValueArea: true };
  const rows = [row, { ...row, low: 90, high: 90.25, poc: false }];
  const placed = tags(profileScene({ rows, pocLow: 90.25, pocHigh: 90.5, poc: 90.375, val: 90, vah: 90.5 }, 0.25, 400));
  assert.deepEqual(placed.map((tag) => tag.text), ["VAH", "POC", "VAL"]);
  assert.ok(placed.every((tag) => tag.y <= 398 && tag.y >= 9), JSON.stringify(placed));
  for (let i = 1; i < placed.length; i += 1) assert.ok(placed[i].y - placed[i - 1].y >= VP_TAG_SPACING, JSON.stringify(placed));
});
