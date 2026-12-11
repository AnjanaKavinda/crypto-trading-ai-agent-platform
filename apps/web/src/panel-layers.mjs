// Layers for the 3-panel desk, drawn into the same chart component as the
// main chart (geometry from renderChart). Live view only: never evidence.
//   heatmap     resting book since connect, on a canvas behind the candles
//   footprint   wick + body strip and bid × ask cells per candle since connect
//   liquidation the MODEL ESTIMATE map (Futures) and observed forced orders
import { bucketSize, liquidationModel, liquidationRows } from "./panel-models.mjs";
import { footprintCandle, footprintCoverage, footprintLayout } from "./chart-series.mjs";
import { roundHalfAway } from "./chart-readability.mjs";

const SHORT_REASON = Object.freeze({ "before-connect": "before connect", partial: "partial", "outside-buffer": "outside buffer" });

const SVG_NS = "http://www.w3.org/2000/svg";

function svg(document, tag, attributes = {}, text) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
  if (text !== undefined) node.textContent = text;
  return node;
}

// #635 C7: footprint numbers round half away from zero to the shown
// precision (toFixed alone mis-rounds binary halves such as 5.85 → "5.8").
export const footprintShort = (value) => {
  if (value === 0) return "0";
  const number = Math.abs(value);
  return number >= 1000 ? `${roundHalfAway(value / 1000, 1)}k` : number >= 10 ? roundHalfAway(value, 0) : number >= 1 ? roundHalfAway(value, 1) : roundHalfAway(value, 3);
};
const short = footprintShort;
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
// #667 M8 (fixes #660 B5, which aimed at 20–40 rows per candle with no pixel
// check: about 30 rows of 2–4 px, too thin for numbers): "Auto" is the finest
// 1-2-2.5-5 step whose row is at least FOOTPRINT_MIN_ROW_PX tall at the
// current price zoom (zoom in: finer rows; zoom out: coarser), never more
// than FOOTPRINT_MAX_ROWS rows on the widest candle with trades on screen
// (an upper bound, not a target).
export const FOOTPRINT_MIN_ROW_PX = 14;
export const FOOTPRINT_MAX_ROWS = 40;
const niceUp = (value) => {
  const power = 10 ** Math.floor(Math.log10(value));
  return [1, 2, 2.5, 5, 10].map((unit) => unit * power).find((step) => step >= value * (1 - 1e-9));
};
export function footprintAutoStep(ranges, fallbackRange, pxPerPrice = 0) {
  const widest = Math.max(0, ...ranges.filter((value) => Number.isFinite(value) && value > 0));
  const byPixels = pxPerPrice > 0 ? FOOTPRINT_MIN_ROW_PX / pxPerPrice : bucketSize(Math.max(1e-9, fallbackRange), 24);
  return niceUp(Math.max(byPixels, widest / FOOTPRINT_MAX_ROWS, 1e-9));
}
export function footprintStep(choice, g, footprint = null) {
  if (choice && choice !== "auto" && Number(choice) > 0) return Number(choice);
  const traded = footprint ? g.candles.filter(({ source }) => footprint.get(Date.parse(source.open_time))?.size) : [];
  const range = g.priceMax - g.priceMin;
  return footprintAutoStep(traded.map(({ values }) => values.high.numeric - values.low.numeric), range, range > 0 ? g.priceHeight / range : 0);
}

// #613 F5: each candle with trades since connect is a thin wick and a narrow
// body strip at the left edge of its slot; the bid × ask cells fill the rest.
// Rows follow the tick step (never shorter than a readable minimum; numbers
// hide on short rows, colours stay). Candles without trades are not drawn as
// bodies: they are marked "no trades since connect".
export function drawFootprint(document, g, state, { step: choice = "auto" } = {}) {
  connectLine(document, g, state);
  const footprint = state?.footprint ?? new Map();
  const step = footprintStep(choice, g, footprint);
  const pxPerPrice = g.priceHeight / Math.max(1e-12, g.priceMax - g.priceMin);
  const layout = footprintLayout({ slot: Math.max(4, g.spacing * 0.92), pxPerPrice, step });
  const group = svg(document, "g", { class: "footprint-layer", "data-bucket": layout.rowStep, "data-numbers": layout.numbers });
  const traded = [...footprint.values()];
  const largest = Math.max(1e-12, ...traded.map((cells) => Math.max(0, ...[...cells.values()].map((cell) => cell.bid + cell.ask))));
  // #614 B5 / #631 R0.4: candles without cells are dimmed normal candles
  // (footprintBars); their reason ("before connect", "outside buffer") is
  // shown once, at the boundary candle (the last one of that reason). The
  // straddling candle's "partial" sits above it, clear of its Δ / V line.
  const quiet = new Map();
  const boundary = new Map();
  const context = { connectedAt: state?.connectedAt ?? null, keptFrom: state?.minuteCells?.keys?.().next?.().value ?? null };
  const wide = g.spacing >= 44;
  const reasonLabel = (coverage, x, y, anchor = "middle") => {
    const label = svg(document, "text", { x, y, class: `footprint-quiet ${coverage.kind}`, "data-reason": coverage.kind, "text-anchor": anchor }, SHORT_REASON[coverage.kind]);
    label.prepend(svg(document, "title", {}, coverage.label));
    group.append(label);
  };
  g.candles.forEach((candle, index) => {
    const center = g.xOf(index);
    if (!Number.isFinite(center)) return;
    const cells = footprint.get(Date.parse(candle.source.open_time));
    const coverage = footprintCoverage({ openTime: Date.parse(candle.source.open_time), closeTime: Date.parse(candle.source.close_time) }, context);
    if (!cells?.size) {
      if (coverage.label) (wide ? boundary : quiet).set(coverage.kind, wide ? { candle, center, coverage } : { center, label: coverage.label });
      return;
    }
    // A candle that started before connect: its cells only cover the time since.
    if (coverage.kind === "partial") {
      const high = g.priceY(candle.values.high.numeric);
      if (wide && high !== null) reasonLabel(coverage, center, Math.max(g.priceTop + 11, high - 6));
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
  // Wide slots: each reason once, beneath its boundary (last) candle.
  for (const { candle, center, coverage } of boundary.values()) {
    const low = g.priceY(candle.values.low.numeric);
    if (low !== null) reasonLabel(coverage, center, Math.min(g.priceTop + g.priceHeight - 4, low + 13));
  }
  // Narrow slots: one label per reason, at the last such candle.
  [...quiet].forEach(([kind, { center, label }], row) => {
    // Ends at its candle when the text fits to the left; otherwise starts at the plot edge.
    const room = center - g.left > label.length * 6 + 14;
    const x = room ? Math.min(center, g.left + g.plotWidth - 4) : g.left + 4;
    group.append(svg(document, "text", { x, y: g.priceTop + 18 + row * 14, class: `footprint-quiet ${kind}`, "data-reason": kind, "text-anchor": room ? "end" : "start" }, room ? `${label} ←` : `← ${label}`));
  });
  g.svg.append(group);
}

// #652 L1/L2: the bands are clipped to the price plot and drawn UNDER the
// candles (their own SVG in the chart's under layer; the chart background is
// transparent there), at most LIQ_MAX_OPACITY, so candles stay readable.
export const LIQ_MAX_OPACITY = 0.35;
export const liqOpacity = (weight) => Math.min(LIQ_MAX_OPACITY, 0.06 + Math.max(0, Math.min(1, weight)) * (LIQ_MAX_OPACITY - 0.06));
let clipCount = 0;
export function drawLiquidation(document, g, state) {
  const inputs = g.allCandles.map(({ values }) => ({ high: values.high.numeric, low: values.low.numeric, close: values.close.numeric, volume: values.volume.numeric }));
  const rows = liquidationRows(liquidationModel(inputs), bucketSize(g.priceMax - g.priceMin, 70));
  const host = g.stage ?? null;
  const layer = host ? svg(document, "svg", { class: "liquidation-under", width: g.width, height: g.height, viewBox: `0 0 ${g.width} ${g.height}` }) : g.svg;
  clipCount += 1;
  const clipId = `liq-plot-clip-${clipCount}`;
  const clip = svg(document, "clipPath", { id: clipId });
  clip.append(svg(document, "rect", { x: g.left, y: g.priceTop, width: g.plotWidth, height: g.priceHeight }));
  const group = svg(document, "g", { class: "liquidation-model", "clip-path": `url(#${clipId})`, "data-plot": `${g.left},${g.priceTop},${g.plotWidth},${g.priceHeight}` });
  for (const row of rows) {
    const top = g.priceY(row.high);
    const bottom = g.priceY(row.low);
    if (top === null || bottom === null || row.weight < 0.04) continue;
    const from = Math.max(g.left, g.xOf(row.from - g.view.start));
    group.append(svg(document, "rect", { x: from, y: top, width: Math.max(1, g.left + g.plotWidth - from), height: Math.max(1, bottom - top), class: `liq-band liq-${row.side}`, opacity: liqOpacity(row.weight).toFixed(3) }));
  }
  if (host) {
    layer.append(clip, group);
    host.append(layer);
  } else {
    g.svg.append(clip);
    g.svg.insertBefore(group, g.svg.querySelector(".candle-wick, .close-price-line") ?? null);
  }
  for (const item of state?.liquidations ?? []) {
    const x = g.timeX(item.time);
    const y = g.priceY(Number(item.price));
    // #667 M4: inside the price plot on all four sides.
    if (y === null || !(x >= g.left && x <= rightEdge(g)) || !(y >= g.priceTop && y <= g.priceTop + g.priceHeight)) continue;
    g.svg.append(svg(document, "circle", { cx: x, cy: y, r: 4, class: `forced-order forced-${item.side === "SELL" ? "long" : "short"}` }));
  }
  connectLine(document, g, state);
}
