// #644 Bookmap view maths (pure; no DOM). Display geometry only: zoom, pan,
// price scale and projection. Nothing here changes or stores market data.

export const MIN_WINDOW_MS = 10_000;
export const MAX_WINDOW_MS = 60 * 60_000; // the column buffer keeps 60 minutes
export const SCALE_MODES = Object.freeze(["linear", "log", "percent"]);

// K1 time zoom: factor < 1 zooms in (a shorter window), > 1 zooms out.
export function zoomTime(windowMs, factor) {
  if (!Number.isFinite(windowMs) || !Number.isFinite(factor) || factor <= 0) return windowMs;
  return Math.max(MIN_WINDOW_MS, Math.min(MAX_WINDOW_MS, windowMs * factor));
}

// K1 pan: the right edge moves by a fraction of the window (negative = earlier).
// Returns { follow, rightTime }: reaching "now" follows live again.
export function panTime({ rightTime, now, windowMs, fraction }) {
  const next = Math.min(now, (rightTime ?? now) + windowMs * fraction);
  return next >= now ? { follow: true, rightTime: null } : { follow: false, rightTime: next };
}

// Price projection for the heatmap rows, bubbles, ladder and axis. "linear"
// and "percent" are linear in price (percent only relabels the axis from a
// base price); "log" is linear in ln(price) and falls back to linear when
// the range is not above zero.
export function priceProjection({ center, span, height, mode = "linear" }) {
  const top = center + span / 2;
  const bottom = center - span / 2;
  const log = mode === "log" && bottom > 0;
  if (log) {
    const high = Math.log(top);
    const low = Math.log(bottom);
    const perPx = (high - low) / height;
    return {
      mode, effective: "log", top, bottom,
      priceToY: (price) => (price > 0 ? (high - Math.log(price)) / perPx : Number.NaN),
      yToPrice: (y) => Math.exp(high - y * perPx),
    };
  }
  const perPx = span / height;
  return {
    mode, effective: mode === "percent" ? "percent" : "linear", top, bottom,
    priceToY: (price) => (top - price) / perPx,
    yToPrice: (y) => top - y * perPx,
  };
}

// Axis label: the price, or its change from the base price in percent.
export function axisLabel(price, { mode, base, decimals }) {
  if (mode === "percent" && Number.isFinite(base) && base > 0) {
    const change = (price / base - 1) * 100;
    return `${change >= 0 ? "+" : ""}${change.toFixed(2)}%`;
  }
  return price.toFixed(decimals);
}

// K2 wheel: time zoom by default; Shift+wheel or Ctrl+wheel zooms price.
// (Shift+wheel arrives as deltaX in some browsers.) Down/away = zoom out.
export function wheelZoom({ deltaY = 0, deltaX = 0, shiftKey = false, ctrlKey = false }) {
  const delta = deltaY || deltaX;
  if (!delta) return null;
  return { target: shiftKey || ctrlKey ? "price" : "time", factor: delta > 0 ? 1.15 : 1 / 1.15 };
}

// K2 price-axis drag scales the price range about its centre (like the
// Footprint / chart axes): dragging down widens it, up narrows it.
export function scaleSpanByDrag(span, dy, height) {
  if (!Number.isFinite(span) || !Number.isFinite(dy) || !(height > 0)) return span;
  return span * Math.exp((dy * 2) / height);
}

// K3 Auto price range: fit the visible trades, the last price and the best
// bid / ask, plus a margin each side of at least 0.15% of the last price or
// 10 grouped rows (whichever is larger; 10% of the fitted range if wider).
// Edges snap to the grouping step. Returns { center, span, low, high } or null.
export const AUTO_MIN_FRACTION = 0.0015;
export const AUTO_MIN_ROWS = 10;
export function autoPriceRange({ prices = [], last, step }) {
  let low = Infinity;
  let high = -Infinity;
  for (const value of [...prices, last]) {
    if (!(Number.isFinite(value) && value > 0)) continue;
    if (value < low) low = value;
    if (value > high) high = value;
  }
  if (low === Infinity || !(step > 0)) return null;
  const reference = Number.isFinite(last) && last > 0 ? last : (low + high) / 2;
  const margin = Math.max((high - low) * 0.1, reference * AUTO_MIN_FRACTION, AUTO_MIN_ROWS * step);
  const data = { low, high };
  low = Math.floor((low - margin) / step) * step;
  high = Math.ceil((high + margin) / step) * step;
  return { low, high, center: (low + high) / 2, span: high - low, data, margin };
}

// Refit only when the data come within half a margin of an edge or the
// current range is much wider than the fit (hysteresis: the heatmap is not
// repainted on every trade).
export function needsRefit(current, fitted) {
  if (!fitted) return false;
  if (!current || !Number.isFinite(current.low) || !Number.isFinite(current.high)) return true;
  const inner = fitted.margin / 2;
  return fitted.data.low < current.low + inner || fitted.data.high > current.high - inner
    || current.high - current.low > fitted.span * 1.5;
}

// K4 bubbles: the size is the quantity's percentile within the visible
// window (6–28 px across, times the size-scale slider, never below 6 px), so
// a quiet minute still shows readable bubbles. Colour and opacity unchanged.
// #663 K10: 8–40 px across. The percentile within the window is a floor
// (8–20 px); the size itself follows the trade's value (square root of its
// notional against a stable, slowly smoothed reference).
export const BUBBLE_MIN_PX = 8;
export const BUBBLE_FLOOR_MAX_PX = 20;
export const BUBBLE_MAX_PX = 40;
export const BUBBLE_MIN_NOTIONALS = Object.freeze([0, 1_000, 5_000, 10_000, 50_000, 100_000]);
export const LABEL_PERCENTILE = 0.9;

// Percentile rank of each value in [0, 1]; equal values share their mean rank.
export function percentileRanks(values) {
  const n = values.length;
  if (n === 0) return [];
  if (n === 1) return [1];
  const order = values.map((value, index) => [value, index]).sort((a, b) => a[0] - b[0]);
  const ranks = new Array(n);
  for (let start = 0; start < n;) {
    let end = start;
    while (end + 1 < n && order[end + 1][0] === order[start][0]) end += 1;
    const rank = (start + end) / 2 / (n - 1);
    for (let k = start; k <= end; k += 1) ranks[order[k][1]] = rank;
    start = end + 1;
  }
  return ranks;
}

export function bubbleDiameter(percentile, scale = 1, max = BUBBLE_MAX_PX) {
  const p = Math.max(0, Math.min(1, Number.isFinite(percentile) ? percentile : 0));
  const factor = Number.isFinite(scale) && scale > 0 ? scale : 1;
  const top = Math.max(BUBBLE_MIN_PX, Math.min(BUBBLE_FLOOR_MAX_PX, max));
  return Math.min(Math.max(BUBBLE_MIN_PX, max), Math.max(BUBBLE_MIN_PX, (BUBBLE_MIN_PX + p * (top - BUBBLE_MIN_PX)) * factor));
}
// #663 K10: by value: sqrt(notional / reference) of the 8–40 px range,
// never below the percentile floor, times the size slider, at least 8 px.
// #667 M2: never above `max` (bubbleMaxPx: 5% of the plot height, ≤ 40 px).
export function bubbleSize({ notional, reference, percentile, scale = 1, max = BUBBLE_MAX_PX }) {
  const factor = Number.isFinite(scale) && scale > 0 ? scale : 1;
  const limit = Math.max(BUBBLE_MIN_PX, Math.min(BUBBLE_MAX_PX, max));
  const share = reference > 0 && notional > 0 ? Math.min(1, Math.sqrt(notional / reference)) : 0;
  const byValue = BUBBLE_MIN_PX + share * (limit - BUBBLE_MIN_PX);
  return Math.min(limit, Math.max(BUBBLE_MIN_PX, Math.max(byValue * factor, bubbleDiameter(percentile, scale, limit))));
}
export const BUBBLE_MAX_FRACTION = 0.05;
export function bubbleMaxPx(plotHeight) {
  return Math.max(BUBBLE_MIN_PX, Math.min(BUBBLE_MAX_PX, (Number(plotHeight) || 0) * BUBBLE_MAX_FRACTION));
}
// #667 M2: bubbles (in time order) whose circles would overlap by more than
// half of the smaller one, same side, next to each other in time, become one
// bubble with the summed size and value at their value-weighted place.
// `at(bubble)` gives { x, y, d } (centre and diameter in px).
export const BUBBLE_MERGE_OVERLAP = 0.5;
export function mergeOverlappingBubbles(bubbles, at) {
  const kept = [];
  const lastBySide = new Map();
  for (const bubble of bubbles) {
    const index = lastBySide.get(bubble.side);
    const previous = index === undefined ? null : kept[index];
    if (previous) {
      const a = at(previous);
      const b = at(bubble);
      const overlap = (a.d / 2 + b.d / 2 - Math.hypot(a.x - b.x, a.y - b.y)) / Math.min(a.d, b.d);
      if (overlap > BUBBLE_MERGE_OVERLAP) {
        const notional = previous.notional + bubble.notional;
        const merged = { ...previous, quantity: previous.quantity + bubble.quantity, notional,
          x: (previous.x * previous.notional + bubble.x * bubble.notional) / (notional || 1), merged: (previous.merged ?? 1) + 1 };
        kept[index] = merged;
        continue;
      }
    }
    lastBySide.set(bubble.side, kept.length);
    kept.push(bubble);
  }
  return kept;
}
// The stable reference: the 95th percentile of the window's bubble values,
// moved only 10% of the way per frame (one large print does not resize all).
export function nextBubbleReference(previous, notionals) {
  if (!notionals.length) return previous ?? null;
  const sorted = [...notionals].sort((a, b) => a - b);
  const p95 = sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))];
  return previous > 0 ? previous * 0.9 + p95 * 0.1 : p95;
}

// "Min size" filter: bubbles (in time order) below the notional are carried
// into the next bubble on the same side, at that bubble's place; prints still
// waiting at the end are not drawn until a later print joins them.
export function mergeSmallBubbles(bubbles, minNotional = 0) {
  if (!(minNotional > 0)) return bubbles;
  const carry = new Map();
  const kept = [];
  for (const bubble of bubbles) {
    const held = carry.get(bubble.side);
    const merged = held ? { ...bubble, quantity: bubble.quantity + held.quantity, notional: bubble.notional + held.notional } : bubble;
    if (merged.notional >= minNotional) { kept.push(merged); carry.delete(bubble.side); } else carry.set(bubble.side, merged);
  }
  return kept;
}
