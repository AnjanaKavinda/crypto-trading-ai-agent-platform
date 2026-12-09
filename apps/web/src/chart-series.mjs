// Pure data transforms for the Lightweight Charts engine (#598). No network or
// DOM. Times are UTC seconds of the candle OPEN (Lightweight Charts' bar time);
// indicator points are bound to candle CLOSE times and mapped to their candle.
import { footprintRows } from "./panel-models.mjs";

export const seconds = (iso) => Math.floor(Date.parse(iso) / 1000);
const TRANSPARENT = "rgba(0,0,0,0)";

// Candles → bars. Live (not validated) bars are drawn translucent.
export function barData(candles, { liveStart = candles.length, style = "candles" } = {}) {
  return candles.map(({ source, values }, index) => {
    const bar = {
      time: seconds(source.open_time),
      open: values.open.numeric, high: values.high.numeric, low: values.low.numeric, close: values.close.numeric,
    };
    if (index >= liveStart) {
      const up = bar.close >= bar.open;
      Object.assign(bar, { color: up ? "rgba(34,197,94,.45)" : "rgba(239,68,68,.45)", wickColor: up ? "rgba(34,197,94,.7)" : "rgba(239,68,68,.7)", borderColor: up ? "#86efac" : "#fca5a5" });
    }
    if (style === "line" || style === "step") return { time: bar.time, value: bar.close };
    return bar;
  });
}

export function volumeData(candles, { liveStart = candles.length } = {}) {
  return candles.map(({ source, values }, index) => ({
    time: seconds(source.open_time),
    value: values.volume.numeric,
    color: `${values.close.numeric >= values.open.numeric ? "rgba(34,197,94," : "rgba(239,68,68,"}${index >= liveStart ? ".3)" : ".55)"}`,
  }));
}

// One entry per candle (aligned), whitespace where there is no value, so a
// line never bridges a gap. Split series also stop at each segment change:
// the last point of a segment is transparent, which hides the joining step.
export function lineData(candles, points, { split = false, field = "value" } = {}) {
  const byClose = new Map(points.map((point) => [Date.parse(point.candleEnd), point]));
  const rows = candles.map(({ source }) => {
    const point = byClose.get(Date.parse(source.close_time));
    const value = point ? Number(point[field] ?? point.value) : NaN;
    return Number.isFinite(value) ? { time: seconds(source.open_time), value, segment: point.segment } : { time: seconds(source.open_time) };
  });
  const first = rows.findIndex((row) => "value" in row);
  if (first < 0) return [];
  let last = rows.length - 1;
  while (last > first && !("value" in rows[last])) last -= 1;
  const out = rows.slice(first, last + 1);
  if (split) {
    out.forEach((row, index) => {
      const next = out[index + 1];
      if ("value" in row && next && "value" in next && next.segment !== row.segment) row.color = TRANSPARENT;
    });
  }
  return out.map(({ segment, ...row }) => row);
}

export function histogramData(candles, points, { up = "#4ade80", down = "#f87171" } = {}) {
  return lineData(candles, points).map((row) => ("value" in row ? { ...row, color: row.value >= 0 ? up : down } : row));
}

// Previous day/week levels (#598 correction "598-levels"): by default only
// the current four levels, from the last candle on screen.
export function currentLevels(levels) {
  const last = (values) => [...values].reverse().find((item) => item?.value !== undefined && item !== null) ?? null;
  return [
    ["PDH", levels.dayHigh, "#4ade80"], ["PDL", levels.dayLow, "#f87171"],
    ["PWH", levels.weekHigh, "#4ade80"], ["PWL", levels.weekLow, "#f87171"],
  ].flatMap(([title, values, color]) => {
    const item = last(values ?? []);
    return item ? [{ title, price: item.value, color }] : [];
  });
}

// ---- CE3 Bookmap-style panel ----

// Resting size by (time bucket, price bucket) from book columns since connect.
// A column side is [{ price, quantity }] or a flat [price, quantity, …] array
// (#613 F4: every level near the price). Optional bounds limit the work to
// the visible seconds [from, to] and prices [low, high].
export function heatmapBuckets(columns, { priceStep, timeStep = 1, from = -Infinity, to = Infinity, low = -Infinity, high = Infinity }) {
  const cells = new Map();
  const sampled = new Map();
  for (const column of columns) {
    if (column.second < from || column.second > to) continue;
    const time = Math.floor(column.second / timeStep) * timeStep;
    sampled.set(time, (sampled.get(time) ?? 0) + 1);
    for (const [side, levels] of [["bid", column.bids], ["ask", column.asks]]) {
      const flat = ArrayBuffer.isView(levels);
      const count = flat ? levels.length / 2 : levels.length;
      for (let index = 0; index < count; index += 1) {
        const levelPrice = flat ? levels[index * 2] : levels[index].price;
        const quantity = flat ? levels[index * 2 + 1] : levels[index].quantity;
        if (levelPrice < low || levelPrice > high) continue;
        const price = Math.floor(levelPrice / priceStep) * priceStep;
        const key = `${time}|${price.toFixed(10)}`;
        const cell = cells.get(key) ?? { time, price, bid: 0, ask: 0 };
        cell[side] += quantity;
        cells.set(key, cell);
      }
    }
  }
  // Average over the seconds sampled in the time bucket (no interpolation).
  return [...cells.values()].map((cell) => ({ ...cell, bid: cell.bid / sampled.get(cell.time), ask: cell.ask / sampled.get(cell.time) }));
}

// Trades → per-second last price (a line) and buy/sell volume (a strip).
export function tradeSeconds(trades) {
  const byTime = new Map();
  for (const trade of trades) {
    const time = Math.floor(trade.time / 1000);
    const row = byTime.get(time) ?? { time, last: trade.price, buy: 0, sell: 0 };
    row.last = trade.price;
    row[trade.side === "buy" ? "buy" : "sell"] += trade.quantity;
    byTime.set(time, row);
  }
  return [...byTime.values()].sort((a, b) => a.time - b.time);
}

// Trade bubbles: one per (second, side), sized by quantity; the largest
// tenth (and at least the top 3) carry a label.
export function tradeBubbles(trades) {
  const byKey = new Map();
  for (const trade of trades) {
    const time = Math.floor(trade.time / 1000);
    const key = `${time}|${trade.side}`;
    const bubble = byKey.get(key) ?? { time, side: trade.side, quantity: 0, notional: 0 };
    bubble.quantity += trade.quantity;
    bubble.notional += trade.quantity * trade.price;
    byKey.set(key, bubble);
  }
  const bubbles = [...byKey.values()].map((bubble) => ({ ...bubble, price: bubble.notional / bubble.quantity }));
  const sorted = [...bubbles].sort((a, b) => b.quantity - a.quantity);
  const cut = sorted[Math.max(2, Math.floor(sorted.length * 0.1))]?.quantity ?? 0;
  const largest = sorted[0]?.quantity ?? 0;
  return bubbles.map((bubble) => ({ ...bubble, size: largest > 0 ? Math.sqrt(bubble.quantity / largest) : 0, label: bubble.quantity > cut || (sorted.length <= 3 && bubble.quantity > 0) }));
}

// ---- CE4 ATAS-style footprint ----

// One candle's footprint at a price step: rows (high → low) with bid × ask,
// 3:1 imbalances, the POC row (largest total), delta and volume.
export function footprintCandle(cells, step) {
  const rows = footprintRows(cells, step);
  let poc = null;
  for (const row of rows) if (!poc || row.bid + row.ask > poc.bid + poc.ask) poc = row;
  const delta = rows.reduce((sum, row) => sum + row.ask - row.bid, 0);
  const volume = rows.reduce((sum, row) => sum + row.ask + row.bid, 0);
  return { rows: rows.map((row) => ({ ...row, poc: row === poc })), delta, volume };
}

export const TICK_STEPS = Object.freeze(["auto", "0.1", "0.5", "1", "5", "10", "25", "50", "100"]);

// ---- #613 F1 volume profile (candle proxy) ----

// Bars right-aligned inside the price pane, at most maxFraction of its width
// and semi-transparent (never a solid block over the latest candles), plus
// the POC, VAH and VAL as labelled price lines on the axis.
export const VP_OPACITY = Object.freeze({ bin: 0.22, valueArea: 0.34, poc: 0.5 });
export function volumeProfileGeometry(profile, { plotWidth, priceY, maxFraction = 0.2 }) {
  const widest = Math.max(0, ...profile.bins.map((bin) => bin.volume));
  const bars = [];
  if (widest > 0 && plotWidth > 0) {
    for (const bin of profile.bins) {
      const top = priceY(bin.upper);
      const bottom = priceY(bin.lower);
      if (top === null || bottom === null || bin.volume <= 0) continue;
      const width = (bin.volume / widest) * plotWidth * maxFraction;
      bars.push({
        x: plotWidth - width, y: Math.min(top, bottom), width, height: Math.max(1, Math.abs(bottom - top) - 1),
        opacity: bin.poc ? VP_OPACITY.poc : bin.inValueArea ? VP_OPACITY.valueArea : VP_OPACITY.bin,
        className: `vp-bin${bin.inValueArea ? " vp-value-area" : ""}${bin.poc ? " vp-poc" : ""}`,
      });
    }
  }
  const lines = [
    { title: "POC", price: Number(profile.pocLine), color: "#f59e0b" },
    { title: "VAH", price: Number(profile.vah), color: "#60a5fa" },
    { title: "VAL", price: Number(profile.val), color: "#60a5fa" },
  ].filter((line) => Number.isFinite(line.price));
  return { bars, lines };
}

// ---- #613 F5 footprint layout ----

// The candle's wick and a narrow body strip sit at the left edge of its slot;
// the rest of the slot holds the bid × ask cells. Rows follow the tick step,
// never shorter than minRow px (a coarser step is used instead), and numbers
// show only where a row is tall and wide enough to read.
export function footprintLayout({ slot, pxPerPrice, step, minRow = 3, textRow = 11, textWidth = 44 }) {
  const strip = Math.max(2, Math.min(8, Math.round(slot * 0.16)));
  const gap = slot >= 24 ? 2 : 1;
  const cellsX = strip + gap;
  const cellsWidth = Math.max(0, slot - cellsX - 1);
  let rowStep = step;
  // Rows shorter than minRow merge into multiples of the step (still aligned to it).
  if (pxPerPrice > 0 && rowStep * pxPerPrice < minRow) rowStep = step * Math.ceil(minRow / (step * pxPerPrice));
  const rowHeight = rowStep * pxPerPrice;
  return { strip, wickX: strip / 2, cellsX, cellsWidth, rowStep, rowHeight, numbers: rowHeight >= textRow && cellsWidth >= textWidth };
}

// F5: the footprint panel's own candles. Bars stay (transparent: they set the
// time slots and the price scale; the overlay draws wick, strip and cells),
// and candles without trades since connect become whitespace so the price
// axis auto-scales to the footprint candles' range. With no trades yet, all
// bars stay transparent (the scale follows the candles, nothing is drawn).
export function footprintBars(bars, candles, footprint) {
  const clear = "rgba(0,0,0,0)";
  const traded = candles.map(({ source }) => Boolean(footprint?.get(Date.parse(source.open_time))?.size));
  const any = traded.some(Boolean);
  return bars.map((bar, index) => (any && !traded[index] ? { time: bar.time } : { ...bar, color: clear, wickColor: clear, borderColor: clear }));
}

// #620 review: why a footprint candle has no cells. Before the connection
// there were no trades to see; after it, a candle older than the oldest
// buffered trade lost its trades to the 30-minute buffer (e.g. after a
// timeframe change rebuilt the footprint). Otherwise null (no label).
export const FOOTPRINT_BEFORE_CONNECT = "no trades since connect";
export const FOOTPRINT_OUTSIDE_BUFFER = "outside the 30-min trade buffer";
export function footprintGapLabel({ openTime, closeTime }, { connectedAt = null, oldestTrade = null } = {}) {
  if (Number.isFinite(connectedAt) && closeTime < connectedAt) return FOOTPRINT_BEFORE_CONNECT;
  if (Number.isFinite(oldestTrade) && openTime < oldestTrade) return FOOTPRINT_OUTSIDE_BUFFER;
  return null;
}
