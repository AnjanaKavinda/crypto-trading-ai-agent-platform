// Layers for the 3-panel desk, drawn into the same chart component as the
// main chart (geometry from renderChart). Live view only: never evidence.
//   heatmap     resting book since connect, on a canvas behind the candles
//   footprint   bid × ask cells per price for candles since connect
//   liquidation the MODEL ESTIMATE map (Futures) and observed forced orders
import { bucketSize, footprintDelta, footprintRows, liquidationModel, liquidationRows } from "./panel-models.mjs";

const SVG_NS = "http://www.w3.org/2000/svg";
const BID = [56, 189, 248];
const ASK = [251, 146, 60];

function svg(document, tag, attributes = {}, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
  if (text !== undefined) node.textContent = text;
  return node;
}

const short = (value) => {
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

export function drawHeatmap(document, g, state) {
  connectLine(document, g, state);
  const columns = state?.heatmap ?? [];
  if (!columns.length) return;
  const canvas = document.createElement("canvas");
  canvas.className = "heatmap-layer";
  canvas.width = g.width;
  canvas.height = g.height;
  canvas.style.width = `${g.width}px`;
  canvas.style.height = `${g.height}px`;
  canvas.setAttribute("aria-hidden", "true");
  const context = canvas.getContext?.("2d");
  if (!context) return;
  const bottom = g.priceTop + g.priceHeight;
  const rowHeight = Math.max(2, g.priceHeight / 140);
  const largest = Math.max(...columns.flatMap((column) => [...column.bids, ...column.asks].map((level) => level.quantity)), 1e-12);
  const scale = Math.log1p(largest);
  context.save();
  context.beginPath();
  context.rect(g.left, g.priceTop, rightEdge(g) - g.left, g.priceHeight);
  context.clip();
  for (const column of columns) {
    const x0 = g.timeX(column.second * 1000);
    const x1 = g.timeX((column.second + 1) * 1000);
    if (x1 < g.left || x0 > rightEdge(g)) continue;
    const w = Math.max(1, x1 - x0);
    for (const [levels, rgb] of [[column.bids, BID], [column.asks, ASK]]) {
      for (const level of levels) {
        const y = g.priceY(level.price);
        if (y === null || y < g.priceTop || y > bottom) continue;
        context.fillStyle = `rgba(${rgb.join(",")},${Math.min(0.9, 0.06 + Math.log1p(level.quantity) / scale).toFixed(3)})`;
        context.fillRect(x0, y - rowHeight / 2, w, rowHeight);
      }
    }
  }
  context.restore();
  g.stage.prepend(canvas);
}

export function drawFootprint(document, g, state) {
  connectLine(document, g, state);
  const footprint = state?.footprint;
  if (!footprint?.size) return;
  const step = bucketSize(g.priceMax - g.priceMin, 36);
  const width = Math.max(4, g.spacing * 0.92);
  const group = svg(document, "g", { class: "footprint-layer", "data-bucket": step });
  g.candles.forEach((candle, index) => {
    if (!candle.source.live) return;
    const cells = footprint.get(Date.parse(candle.source.open_time));
    if (!cells?.size) return;
    const x = g.xOf(index) - width / 2;
    const rows = footprintRows(cells, step);
    for (const row of rows) {
      const top = g.priceY(row.high);
      const bottom = g.priceY(row.low);
      if (top === null || bottom === null) continue;
      const h = Math.max(1, bottom - top - 0.5);
      const cell = svg(document, "rect", { x, y: top, width, height: h, class: `footprint-cell${row.imbalance ? ` imbalance-${row.imbalance}` : ""}`, "data-bid": row.bid, "data-ask": row.ask });
      group.append(cell);
      if (width >= 70 && h >= 10) {
        group.append(svg(document, "text", { x: x + width / 2, y: top + h / 2 + 4, class: "footprint-text", "text-anchor": "middle" }, `${short(row.bid)} × ${short(row.ask)}`));
      }
    }
    const delta = footprintDelta(cells);
    const low = g.priceY(candle.values.low.numeric);
    if (low !== null) {
      group.append(svg(document, "text", { x: g.xOf(index), y: Math.min(g.priceTop + g.priceHeight - 2, low + 14), class: `footprint-delta delta-${delta >= 0 ? "up" : "down"}`, "text-anchor": "middle" }, `Δ ${delta >= 0 ? "+" : "−"}${short(Math.abs(delta))}`));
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
