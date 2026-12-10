// Layers for the 3-panel desk, drawn into the same chart component as the
// main chart (geometry from renderChart). Live view only: never evidence.
//   heatmap     resting book since connect, on a canvas behind the candles
//   footprint   wick + body strip and bid × ask cells per candle since connect
//   liquidation the MODEL ESTIMATE map (Futures) and observed forced orders
import { bucketSize, liquidationModel, liquidationRows } from "./panel-models.mjs";
import { footprintCandle, footprintCoverage, footprintLayout } from "./chart-series.mjs";

const SHORT_REASON = Object.freeze({ "before-connect": "before connect", partial: "partial", "outside-buffer": "outside buffer" });

const SVG_NS = "http://www.w3.org/2000/svg";

function svg(document, tag, attributes = {}, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
  if (text !== undefined) node.textContent = text;
  return node;
}

const short = (value) => {
  if (value === 0) return "0";
  const number = Math.abs(value);
  return number >= 1000 ? `${(value / 1000).toFixed(1)}k` : number >= 10 ? value.toFixed(0) : number >= 1 ? value.toFixed(1) : value.toFixed(3);
};
const utc = (ms) => new Date(ms).toISOString().slice(11, 19);
// The forming candle spans half a candle past the last centre (the plot edge).
const rightEdge = (g) => g.left + g.plotWidth + g.spacing / 2;

// The "since connect" line: nothing is drawn before it.
function connectLine(document, g, state) {
  if (!state?.connectedAt) return;
  const x = g.timeX(state.connectedAt);
  if (!(x >= g.left && x <= rightEdge(g))) return;
  const group = svg(document, "g", { class: "since-connect" });
  group.append(
    svg(document, "line", { x1: x, x2: x, y1: g.priceTop, y2: g.priceTop + g.priceHeight, class: "since-connect-line" }),
    svg(document, "text", { x: x - 4, y: g.priceTop + g.priceHeight - 6, class: "since-connect-label", "text-anchor": "end" }, `since connect ${utc(state.connectedAt)} UTC`),
  );
  g.svg.append(group);
}


// CE4 ATAS-style footprint: per live candle since connect, bid × ask at each
// price row (tick step selectable), 3:1 imbalances, the POC box, and the
// candle's delta and volume under it. Earlier candles stay plain.
export function footprintStep(choice, g) {
  if (choice && choice !== "auto" && Number(choice) > 0) return Number(choice);
  // Auto: rows of at least 14 px on the visible price range.
  return bucketSize(Math.max(1e-9, g.priceMax - g.priceMin), Math.max(6, Math.floor(g.priceHeight / 14)));
}

// #613 F5: each candle with trades since connect is a thin wick and a narrow
// body strip at the left edge of its slot; the bid × ask cells fill the rest.
// Rows follow the tick step (never shorter than a readable minimum; numbers
// hide on short rows, colours stay). Candles without trades are not drawn as
// bodies: they are marked "no trades since connect".
export function drawFootprint(document, g, state, { step: choice = "auto" } = {}) {
  connectLine(document, g, state);
  const footprint = state?.footprint ?? new Map();
  const step = footprintStep(choice, g);
  const pxPerPrice = g.priceHeight / Math.max(1e-12, g.priceMax - g.priceMin);
  const layout = footprintLayout({ slot: Math.max(4, g.spacing * 0.92), pxPerPrice, step });
  const group = svg(document, "g", { class: "footprint-layer", "data-bucket": layout.rowStep, "data-numbers": layout.numbers });
  const traded = [...footprint.values()];
  const largest = Math.max(1e-12, ...traded.map((cells) => Math.max(0, ...[...cells.values()].map((cell) => cell.bid + cell.ask))));
  // #614 B5: each candle's coverage; candles without cells are dimmed normal
  // candles (footprintBars) with their reason beneath (or once per reason
  // when the slots are too narrow for a label each).
  const quiet = new Map();
  const context = { connectedAt: state?.connectedAt ?? null, keptFrom: state?.minuteCells?.keys?.().next?.().value ?? null };
  const wide = g.spacing >= 44;
  const beneath = (candle, center, coverage) => {
    const low = g.priceY(candle.values.low.numeric);
    if (low === null) return;
    const label = svg(document, "text", { x: center, y: Math.min(g.priceTop + g.priceHeight - 4, low + 13), class: `footprint-quiet ${coverage.kind}`, "data-reason": coverage.kind, "text-anchor": "middle" }, SHORT_REASON[coverage.kind]);
    label.prepend(svg(document, "title", {}, coverage.label));
    group.append(label);
  };
  g.candles.forEach((candle, index) => {
    const center = g.xOf(index);
    if (!Number.isFinite(center)) return;
    const cells = footprint.get(Date.parse(candle.source.open_time));
    const coverage = footprintCoverage({ openTime: Date.parse(candle.source.open_time), closeTime: Date.parse(candle.source.close_time) }, context);
    if (!cells?.size) {
      if (coverage.label && wide) beneath(candle, center, coverage);
      else if (coverage.label) quiet.set(coverage.kind, { center, label: coverage.label });
      return;
    }
    // A candle that started before connect: its cells only cover the time since.
    if (coverage.kind === "partial") {
      if (wide) beneath(candle, center, coverage);
      else quiet.set(coverage.kind, { center, label: coverage.label });
    }
    const left = center - g.spacing * 0.46;
    const { values } = candle;
    const up = values.close.numeric >= values.open.numeric;
    // Wick and body strip at the left edge.
    const wickTop = g.priceY(values.high.numeric);
    const wickBottom = g.priceY(values.low.numeric);
    const bodyTop = g.priceY(Math.max(values.open.numeric, values.close.numeric));
    const bodyBottom = g.priceY(Math.min(values.open.numeric, values.close.numeric));
    if (wickTop !== null && wickBottom !== null) {
      group.append(svg(document, "line", { x1: left + layout.wickX, x2: left + layout.wickX, y1: wickTop, y2: wickBottom, class: `footprint-wick ${up ? "up" : "down"}` }));
    }
    if (bodyTop !== null && bodyBottom !== null) {
      group.append(svg(document, "rect", { x: left, y: bodyTop, width: layout.strip, height: Math.max(1, bodyBottom - bodyTop), class: `footprint-body ${up ? "up" : "down"}` }));
    }
    const x = left + layout.cellsX;
    const { rows, delta, volume } = footprintCandle(cells, layout.rowStep);
    for (const row of rows) {
      const top = g.priceY(row.high);
      const bottom = g.priceY(row.low);
      if (top === null || bottom === null) continue;
      const h = Math.max(1, bottom - top - (layout.rowHeight >= 6 ? 1 : 0));
      const shade = (0.14 + 0.55 * Math.sqrt((row.bid + row.ask) / largest)).toFixed(3);
      group.append(svg(document, "rect", {
        x, y: top, width: layout.cellsWidth, height: h, style: `fill: rgba(59,130,246,${shade})`,
        class: `footprint-cell${row.imbalance ? ` imbalance-${row.imbalance}` : ""}${row.poc ? " footprint-poc" : ""}`,
        "data-bid": row.bid, "data-ask": row.ask, "data-low": row.low,
      }));
      if (layout.numbers) {
        group.append(svg(document, "text", { x: x + layout.cellsWidth / 2, y: top + h / 2 + 3.5, class: "footprint-text", "text-anchor": "middle" }, `${short(row.bid)} × ${short(row.ask)}`));
      }
    }
    // Delta and volume under the lowest row (or the candle low).
    const lowest = Math.max(...rows.map((row) => g.priceY(row.low) ?? -Infinity), wickBottom ?? -Infinity);
    if (Number.isFinite(lowest) && layout.cellsWidth >= 24) {
      const y = Math.min(g.priceTop + g.priceHeight - 16, lowest + 12);
      const middle = x + layout.cellsWidth / 2;
      group.append(
        svg(document, "text", { x: middle, y, class: `footprint-delta delta-${delta >= 0 ? "up" : "down"}`, "text-anchor": "middle" }, `Δ ${delta >= 0 ? "+" : "−"}${short(Math.abs(delta))}`),
        svg(document, "text", { x: middle, y: y + 12, class: "footprint-volume", "text-anchor": "middle" }, `V ${short(volume)}`),
      );
    }
  });
  // Narrow slots: one label per reason, at the last such candle.
  [...quiet].forEach(([kind, { center, label }], row) => {
    // Ends at its candle when the text fits to the left; otherwise starts at the plot edge.
    const room = center - g.left > label.length * 6 + 14;
    const x = room ? Math.min(center, g.left + g.plotWidth - 4) : g.left + 4;
    group.append(svg(document, "text", { x, y: g.priceTop + 18 + row * 14, class: `footprint-quiet ${kind}`, "data-reason": kind, "text-anchor": room ? "end" : "start" }, room ? `${label} ←` : `← ${label}`));
  });
  g.svg.append(group);
}

export function drawLiquidation(document, g, state) {
  const inputs = g.allCandles.map(({ values }) => ({ high: values.high.numeric, low: values.low.numeric, close: values.close.numeric, volume: values.volume.numeric }));
  const rows = liquidationRows(liquidationModel(inputs), bucketSize(g.priceMax - g.priceMin, 70));
  const group = svg(document, "g", { class: "liquidation-model" });
  for (const row of rows) {
    const top = g.priceY(row.high);
    const bottom = g.priceY(row.low);
    if (top === null || bottom === null || row.weight < 0.04) continue;
    const from = Math.max(g.left, g.xOf(row.from - g.view.start));
    group.append(svg(document, "rect", { x: from, y: top, width: Math.max(1, g.left + g.plotWidth - from), height: Math.max(1, bottom - top), class: `liq-band liq-${row.side}`, opacity: (0.12 + row.weight * 0.6).toFixed(3) }));
  }
  g.svg.insertBefore(group, g.svg.querySelector(".candle-wick, .close-price-line") ?? null);
  for (const item of state?.liquidations ?? []) {
    const x = g.timeX(item.time);
    const y = g.priceY(Number(item.price));
    if (y === null || !(x >= g.left && x <= rightEdge(g))) continue;
    g.svg.append(svg(document, "circle", { cx: x, cy: y, r: 4, class: `forced-order forced-${item.side === "SELL" ? "long" : "short"}` }));
  }
  connectLine(document, g, state);
}
