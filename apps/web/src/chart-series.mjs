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
export function heatmapBuckets(columns, { priceStep, timeStep = 1 }) {
  const cells = new Map();
  for (const column of columns) {
    const time = Math.floor(column.second / timeStep) * timeStep;
    for (const [side, levels] of [["bid", column.bids], ["ask", column.asks]]) {
      for (const level of levels) {
        const price = Math.floor(level.price / priceStep) * priceStep;
        const key = `${time}|${price.toFixed(10)}`;
        const cell = cells.get(key) ?? { time, price, bid: 0, ask: 0, samples: new Set() };
        cell[side] += level.quantity;
        cell.samples.add(column.second);
        cells.set(key, cell);
      }
    }
  }
  // Average over the seconds sampled in the bucket (no interpolation).
  return [...cells.values()].map(({ samples, ...cell }) => ({ ...cell, bid: cell.bid / samples.size, ask: cell.ask / samples.size }));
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
