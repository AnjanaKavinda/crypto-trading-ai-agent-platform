// Layers for the 3-panel desk, drawn into the same chart component as the
// main chart (geometry from renderChart). Live view only: never evidence.
//   heatmap     resting book since connect, on a canvas behind the candles
//   footprint   bid × ask cells per price for candles since connect
//   liquidation the MODEL ESTIMATE map (Futures) and observed forced orders
import { bucketSize, liquidationModel, liquidationRows } from "./panel-models.mjs";
import { footprintCandle } from "./chart-series.mjs";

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

export function drawFootprint(document, g, state, { step: choice = "auto" } = {}) {
  connectLine(document, g, state);
  const footprint = state?.footprint;
  if (!footprint?.size) return;
  const step = footprintStep(choice, g);
  const width = Math.max(6, g.spacing * 0.86);
  const group = svg(document, "g", { class: "footprint-layer", "data-bucket": step });
  const largest = Math.max(1e-12, ...[...footprint.values()].map((cells) => Math.max(0, ...[...cells.values()].map((cell) => cell.bid + cell.ask))));
  g.candles.forEach((candle, index) => {
    if (!candle.source.live) return;
    const cells = footprint.get(Date.parse(candle.source.open_time));
    if (!cells?.size) return;
    const center = g.xOf(index);
    if (!Number.isFinite(center)) return;
    const x = center - width / 2;
    const { rows, delta, volume } = footprintCandle(cells, step);
    for (const row of rows) {
      const top = g.priceY(row.high);
      const bottom = g.priceY(row.low);
      if (top === null || bottom === null) continue;
      const h = Math.max(1, bottom - top - 0.5);
      const shade = (0.12 + 0.55 * Math.sqrt((row.bid + row.ask) / largest)).toFixed(3);
      const cell = svg(document, "rect", {
        x, y: top, width, height: h, style: `fill: rgba(59,130,246,${shade})`,
        class: `footprint-cell${row.imbalance ? ` imbalance-${row.imbalance}` : ""}${row.poc ? " footprint-poc" : ""}`,
        "data-bid": row.bid, "data-ask": row.ask, "data-low": row.low,
      });
      group.append(cell);
      if (width >= 56 && h >= 10) {
        group.append(svg(document, "text", { x: x + width / 2, y: top + h / 2 + 3.5, class: "footprint-text", "text-anchor": "middle" }, `${short(row.bid)} × ${short(row.ask)}`));
      }
    }
    // Delta and volume go under the lowest row (or the candle low).
    const lowest = Math.max(...rows.map((row) => g.priceY(row.low) ?? -Infinity), g.priceY(candle.values.low.numeric) ?? -Infinity);
    if (Number.isFinite(lowest)) {
      const y = Math.min(g.priceTop + g.priceHeight - 16, lowest + 12);
      group.append(
        svg(document, "text", { x: center, y, class: `footprint-delta delta-${delta >= 0 ? "up" : "down"}`, "text-anchor": "middle" }, `Δ ${delta >= 0 ? "+" : "−"}${short(Math.abs(delta))}`),
        svg(document, "text", { x: center, y: y + 12, class: "footprint-volume", "text-anchor": "middle" }, `V ${short(volume)}`),
      );
    }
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
